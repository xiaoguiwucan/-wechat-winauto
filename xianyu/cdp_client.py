"""
轻量级 CDP (Chrome DevTools Protocol) 客户端。
使用 requests + websockets，无需 Playwright 等重型依赖。
"""
import asyncio
import json
from collections.abc import Callable
from typing import Any

import requests
import websockets
from loguru import logger


def get_pages(base_url: str) -> list[dict]:
    """获取所有页签，返回 [{id, url, webSocketDebuggerUrl}, ...]"""
    resp = requests.get(f"{base_url.rstrip('/')}/json/list", timeout=5)
    resp.raise_for_status()
    return resp.json()


def get_browser_ws_url(base_url: str) -> str:
    """获取浏览器级 WebSocket URL（用于 Target.closeTarget 等）"""
    resp = requests.get(f"{base_url.rstrip('/')}/json/version", timeout=5)
    resp.raise_for_status()
    data = resp.json()
    return data["webSocketDebuggerUrl"]


async def create_target_and_get_ws(base_url: str, url: str = "about:blank") -> tuple[str, str]:
    """创建新 target（页签），返回 (target_id, webSocketDebuggerUrl)。"""
    browser_ws_url = get_browser_ws_url(base_url)
    async with websockets.connect(
        browser_ws_url,
        close_timeout=2,
        open_timeout=5,
    ) as ws:
        req_id = 1
        msg = {"id": req_id, "method": "Target.createTarget", "params": {"url": url}}
        await ws.send(json.dumps(msg))
        async for resp in ws:
            data = json.loads(resp) if isinstance(resp, str) else json.loads(resp.decode("utf-8"))
            if data.get("id") == req_id:
                if "error" in data:
                    raise RuntimeError(data["error"].get("message", str(data["error"])))
                target_id = data.get("result", {}).get("targetId", "")
                if not target_id:
                    raise RuntimeError("Target.createTarget 未返回 targetId")
                break
    for _ in range(3):
        pages = get_pages(base_url)
        for p in pages:
            if p.get("id") == target_id:
                ws_url = p.get("webSocketDebuggerUrl")
                if ws_url:
                    return target_id, ws_url
                raise RuntimeError("新页签无 webSocketDebuggerUrl")
        await asyncio.sleep(0.5)
    raise RuntimeError("创建 target 后未在页签列表中找到对应项")


async def create_target_with_url(base_url: str, url: str) -> str:
    """用 CDP 创建新页签并打开指定 URL，返回新 target 的 target_id。"""
    browser_ws_url = get_browser_ws_url(base_url)
    async with websockets.connect(
        browser_ws_url,
        close_timeout=2,
        open_timeout=5,
    ) as ws:
        req_id = 1
        msg = {"id": req_id, "method": "Target.createTarget", "params": {"url": url}}
        await ws.send(json.dumps(msg))
        async for resp in ws:
            data = json.loads(resp) if isinstance(resp, str) else json.loads(resp.decode("utf-8"))
            if data.get("id") == req_id:
                if "error" in data:
                    raise RuntimeError(data["error"].get("message", str(data["error"])))
                target_id = data.get("result", {}).get("targetId", "")
                if not target_id:
                    raise RuntimeError("Target.createTarget 未返回 targetId")
                return target_id
    raise RuntimeError("Target.createTarget 未得到响应")


class CDPSession:
    """CDP WebSocket 会话，用于向页签发送 JSON-RPC 命令，支持 CDP 事件监听。"""

    def __init__(self, ws_url: str):
        self._ws_url = ws_url
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._req_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._event_handlers: dict[str, list[Callable]] = {}

    async def __aenter__(self) -> "CDPSession":
        self._ws = await websockets.connect(
            self._ws_url,
            close_timeout=2,
            open_timeout=10,
        )
        asyncio.create_task(self._recv_loop())
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._ws:
            await self._ws.close()
            self._ws = None

    def on(self, event_name: str, callback: Callable) -> None:
        """注册 CDP 事件回调，如 'Network.responseReceived'"""
        self._event_handlers.setdefault(event_name, []).append(callback)

    def off(self, event_name: str, callback: Callable | None = None) -> None:
        """移除 CDP 事件回调；callback=None 时移除该事件的全部回调"""
        if event_name not in self._event_handlers:
            return
        if callback is None:
            del self._event_handlers[event_name]
        else:
            self._event_handlers[event_name] = [
                cb for cb in self._event_handlers[event_name] if cb is not callback
            ]

    async def _recv_loop(self) -> None:
        """接收 CDP 响应/事件并分发"""
        try:
            async for msg in self._ws:
                data = json.loads(msg) if isinstance(msg, str) else json.loads(msg.decode("utf-8"))
                req_id = data.get("id")
                if req_id is not None and req_id in self._pending:
                    fut = self._pending.pop(req_id)
                    if not fut.done():
                        if "error" in data:
                            fut.set_exception(RuntimeError(data["error"].get("message", str(data["error"]))))
                        else:
                            fut.set_result(data.get("result", {}))
                elif "method" in data:
                    event_name = data["method"]
                    params = data.get("params", {})
                    for cb in self._event_handlers.get(event_name, []):
                        try:
                            cb(params)
                        except Exception as e:
                            logger.warning(f"CDP event handler error for {event_name}: {e}")
        except Exception:
            for fut in self._pending.values():
                if not fut.done():
                    fut.cancel()
            self._pending.clear()

    async def send(self, method: str, params: dict | None = None) -> dict:
        """发送 CDP 命令并等待响应"""
        self._req_id += 1
        req_id = self._req_id
        msg = {"id": req_id, "method": method, "params": params or {}}
        fut: asyncio.Future[dict] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        await self._ws.send(json.dumps(msg))
        return await asyncio.wait_for(fut, timeout=30)

    async def navigate(self, url: str, timeout_ms: int = 30000) -> None:
        """导航到指定 URL，等待加载完成"""
        await self.send("Page.enable")
        result = await self.send("Page.navigate", {"url": url})
        if result.get("errorText") == "net::ERR_ABORTED":
            logger.debug("Page.navigate 返回 net::ERR_ABORTED（可能为重定向），等待后继续")
            await asyncio.sleep(2)
            return
        if result.get("errorText"):
            raise RuntimeError(f"Navigation failed: {result['errorText']}")
        await asyncio.sleep(2)

    async def get_cookies(self, urls: list[str]) -> list[dict]:
        """获取指定 URL 的 Cookie"""
        await self.send("Network.enable")
        result = await self.send("Network.getCookies", {"urls": urls})
        return result.get("cookies", [])

    async def evaluate(self, expression: str) -> dict:
        """在页面中执行 JavaScript"""
        await self.send("Runtime.enable")
        result = await self.send("Runtime.evaluate", {"expression": expression})
        return result.get("result", {})

    async def wait_for_network_response(
        self, url_pattern: str, timeout: float = 30.0
    ) -> dict:
        """
        等待匹配 url_pattern 的网络响应，返回解析后的 JSON body。
        需先调用 Network.enable。
        """
        loop = asyncio.get_running_loop()
        result_future: asyncio.Future[dict] = loop.create_future()

        async def _fetch_body(request_id: str) -> None:
            try:
                body_result = await self.send(
                    "Network.getResponseBody", {"requestId": request_id}
                )
                body_str = body_result.get("body", "")
                parsed = json.loads(body_str) if body_str else {}
                if not result_future.done():
                    result_future.set_result(parsed)
            except Exception as e:
                if not result_future.done():
                    result_future.set_exception(e)

        def _on_loading_finished(params: dict) -> None:
            pass

        matched_request_ids: dict[str, bool] = {}

        def _on_response(params: dict) -> None:
            response = params.get("response", {})
            resp_url = response.get("url", "")
            if url_pattern in resp_url:
                request_id = params.get("requestId", "")
                if request_id:
                    matched_request_ids[request_id] = True

        def _on_data_received(params: dict) -> None:
            pass

        def _on_finished(params: dict) -> None:
            request_id = params.get("requestId", "")
            if request_id in matched_request_ids and not result_future.done():
                asyncio.ensure_future(_fetch_body(request_id))

        self.on("Network.responseReceived", _on_response)
        self.on("Network.loadingFinished", _on_finished)

        try:
            return await asyncio.wait_for(result_future, timeout=timeout)
        finally:
            self.off("Network.responseReceived", _on_response)
            self.off("Network.loadingFinished", _on_finished)


async def close_target(browser_ws_url: str, target_id: str) -> None:
    """通过浏览器级连接关闭指定 target"""
    async with websockets.connect(
        browser_ws_url,
        close_timeout=2,
        open_timeout=5,
    ) as ws:
        req_id = 1
        msg = {"id": req_id, "method": "Target.closeTarget", "params": {"targetId": target_id}}
        await ws.send(json.dumps(msg))
        async for resp in ws:
            data = json.loads(resp) if isinstance(resp, str) else json.loads(resp.decode("utf-8"))
            if data.get("id") == req_id:
                if "error" in data:
                    raise RuntimeError(data["error"].get("message", str(data["error"])))
                return


async def close_all_targets(base_url: str) -> None:
    """关闭当前浏览器实例下的所有 target（页签）。"""
    browser_ws_url = get_browser_ws_url(base_url)
    pages = get_pages(base_url)
    for p in pages:
        target_id = p.get("id")
        if not target_id:
            continue
        try:
            await close_target(browser_ws_url, target_id)
        except Exception as e:
            logger.warning(f"关闭 target {target_id} 失败: {e}")
