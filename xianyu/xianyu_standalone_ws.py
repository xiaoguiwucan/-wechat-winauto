"""
独立 WebSocket 客户端：使用从消息页捕获的 cookies 与 token 连接闲鱼消息服务，
完全模拟消息页环境进行收发。
"""
import asyncio
import json
import os
import queue
import threading
import time
from collections import deque
from typing import Any, Callable

# 与 mtop 保活中 ws.close 的 reason 一致，用于外层 ConnectionClosed 时排除「非异常断连补发」
WS_CLOSE_REASON_MTOP_KEEPALIVE = "mtop keepalive refreshed im token"

import websockets
from websockets.exceptions import ConnectionClosed

from config.logging import get_logger

logger = get_logger("wxservice.xianyu.ws")

from .utils.xianyu_utils import (
    generate_mid,
    generate_device_id,
    trans_cookies,
    decrypt,
    session_cookies_to_header_str,
)
from .xianyu_apis import XianyuApis, CookieExpiredError
from .xianyu_browser_client import (
    build_lwp_message,
    build_lwp_image_message,
    _log_send,
    _log_send_image,
    _is_sync_package,
    _is_chat_message,
    _is_typing_status,
)
from .image_uploader import ImageUploader

WS_BASE_URL = "wss://wss-goofish.dingtalk.com/"
DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
DEFAULT_WV = "im:3,au:3,sy:6"
APP_KEY = "444e9908a51d1cb236a27862abc769c9"


def _default_headers(cookies_str: str) -> dict:
    return {
        "Cookie": cookies_str,
        "Host": "wss-goofish.dingtalk.com",
        "Connection": "Upgrade",
        "Pragma": "no-cache",
        "Cache-Control": "no-cache",
        "User-Agent": DEFAULT_UA,
        "Origin": "https://www.goofish.com",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }


def get_token_from_cookies(cookies_str: str, api: XianyuApis | None = None) -> dict:
    """
    使用 cookie 字符串调用闲鱼 Token 接口，获取 accessToken，构造 ws_env。
    若传入 api，则在该实例上请求（与 WebSocket / 保活共用同一 Session）。
    """
    if api is None:
        api = XianyuApis()
        api.set_cookies_from_str(cookies_str)
    cookies = trans_cookies(cookies_str)
    myid = cookies.get("unb")
    if not myid:
        raise RuntimeError("Cookie 中无 unb，无法获取 token")
    device_id = generate_device_id(myid)
    logger.info("[Token] 正在通过 Cookie 调用 mtop.taobao.idlemessage.pc.login.token 获取 token...")
    res = api.get_token(device_id)
    data = res.get("data") if isinstance(res, dict) else None
    if not data or not isinstance(data, dict):
        raise RuntimeError("Token 接口返回无 data，请检查 Cookie 或稍后重试")
    access_token = data.get("accessToken")
    if not access_token:
        raise RuntimeError("Token 接口返回无 accessToken，请检查 Cookie 或稍后重试")
    logger.info(f"[Token] 已通过 Cookie 获取 token，长度={len(access_token)}")
    return {
        "token": access_token,
        "ua": None,
        "wv": None,
        "did": device_id,
    }


async def send_reg(ws, ws_env: dict, myid: str) -> None:
    """发送 /reg"""
    token = ws_env.get("token")
    if not token:
        raise RuntimeError("WsEnv 中无 token，无法发送 /reg")
    ua = ws_env.get("ua") or DEFAULT_UA
    wv = ws_env.get("wv") or DEFAULT_WV
    did = ws_env.get("did") or generate_device_id(myid)
    msg = {
        "lwp": "/reg",
        "headers": {
            "cache-header": "app-key token ua wv",
            "app-key": APP_KEY,
            "token": token,
            "ua": ua,
            "dt": "j",
            "wv": wv,
            "sync": "0,0;0;0;",
            "did": did,
            "mid": generate_mid(),
        },
    }
    payload = json.dumps(msg)
    logger.info(f"[WS] 发送 /reg | token 长度={len(token)}, did={bool(did)}")
    await ws.send(payload)
    logger.debug(f"[WS] /reg 已发送，长度={len(payload)}")


async def send_ack_diff(ws) -> None:
    """发送 ackDiff。"""
    msg = {
        "lwp": "/r/SyncStatus/ackDiff",
        "headers": {"mid": generate_mid()},
        "body": [
            {
                "pipeline": "sync",
                "tooLong2Tag": "PNM,1",
                "channel": "sync",
                "topic": "sync",
                "highPts": 0,
                "pts": int(time.time() * 1000) * 1000,
                "seq": 0,
                "timestamp": int(time.time() * 1000),
            }
        ],
    }
    payload = json.dumps(msg)
    logger.info("[WS] 发送 ackDiff")
    await ws.send(payload)


async def send_heartbeat(ws) -> str:
    """发送心跳，返回 mid。"""
    mid = generate_mid()
    msg = {"lwp": "/!", "headers": {"mid": mid}}
    await ws.send(json.dumps(msg))
    logger.info(f"[WS] 心跳已发送 mid={mid[:20]}...")
    return mid


def _is_heartbeat_response(data: dict) -> bool:
    try:
        return (
            isinstance(data, dict)
            and data.get("code") == 200
            and "headers" in data
            and "mid" in data["headers"]
        )
    except Exception:
        return False


def _parse_sync_frame_to_callback_payload(
    raw_message: str,
    message_expire_time: int,
    myid: str | None = None,
) -> tuple[str, dict] | None:
    """
    解析一帧 WebSocket 下行消息：若为系统/订单消息返回 ("system", payload)，
    若为聊天消息返回 ("chat", payload)；否则返回 None。
    myid: 当前登录用户 id（cookie 中的 unb），用于标记己方消息 is_self。
    """
    import base64

    try:
        data = json.loads(raw_message)
    except json.JSONDecodeError:
        return None
    if not _is_sync_package(data):
        return None
    sync_data = data["body"]["syncPushPackage"]["data"][0]
    if "data" not in sync_data:
        return None
    raw_data = sync_data["data"]
    try:
        decoded = base64.b64decode(raw_data).decode("utf-8")
        message = json.loads(decoded)
    except Exception:
        try:
            decrypted = decrypt(raw_data)
            message = json.loads(decrypted)
        except Exception:
            return None
    m3 = message.get("3") if isinstance(message.get("3"), dict) else {}
    red_reminder = m3.get("redReminder")
    if red_reminder:
        user_id = ""
        m1 = message.get("1")
        if isinstance(m1, str):
            user_id = m1.split("@")[0]
        chat_id = ""
        m2 = message.get("2")
        if isinstance(m2, str):
            chat_id = m2.split("@")[0]
        return ("system", {"red_reminder": red_reminder, "user_id": user_id, "chat_id": chat_id})
    if _is_typing_status(message):
        return None
    if not _is_chat_message(message):
        return None
    m1 = message["1"]
    m10 = m1["10"]
    create_time = int(m1.get("5", 0))
    if create_time and (time.time() * 1000 - create_time) > message_expire_time:
        return None
    url_info = m10.get("reminderUrl", "")
    item_id = url_info.split("itemId=")[1].split("&")[0] if "itemId=" in url_info else ""
    chat_id = m1.get("2", "").split("@")[0]
    sender_user_id = m10.get("senderUserId", "")
    is_self = bool(myid and sender_user_id == myid)
    return (
        "chat",
        {
            "user_name": m10.get("reminderTitle", ""),
            "user_id": sender_user_id,
            "chat_id": chat_id,
            "item_id": item_id,
            "content": m10.get("reminderContent", ""),
            "create_time": create_time,
            "is_self": is_self,
        },
    )


def _requeue_front(send_queue: queue.Queue, item: dict) -> None:
    """将消息回队到队首，避免失败重试导致乱序。"""
    with send_queue.mutex:
        send_queue.queue.appendleft(item)
        send_queue.unfinished_tasks += 1
        send_queue.not_empty.notify()


def _resend_recent_outbound_on_connection_closed(
    exc: ConnectionClosed,
    send_queue: queue.Queue,
    recent_sent: deque,
    resend_window_sec: float,
    notify_send: Callable[[], None],
) -> None:
    """
    外层 ConnectionClosed 时，将 resend_window_sec 内成功发出过的消息回队，便于重连后补发。
    保活触发的 code=1000 正常关连不补发，仅清空记录。
    """
    reason = exc.reason or ""
    if exc.code == 1000 and WS_CLOSE_REASON_MTOP_KEEPALIVE in reason:
        recent_sent.clear()
        return
    now = time.monotonic()
    to_resend = [(t, it) for t, it in recent_sent if now - t <= resend_window_sec]
    recent_sent.clear()
    if not to_resend:
        return
    for _t, it in reversed(to_resend):
        _requeue_front(send_queue, it)
    try:
        notify_send()
    except Exception as e:
        logger.warning("[WS] 断连补发后通知发送协程失败: %s", e)
    logger.warning(
        "[WS] 断连补发: %d 条 (近 %.1fs 内已发), err=%s",
        len(to_resend),
        resend_window_sec,
        exc,
    )


async def _drain_send_queue(
    send_queue: queue.Queue,
    ws,
    myid: str,
    cookie_lock: threading.Lock,
    cookie_holder: list[str],
    recent_sent: deque | None = None,
) -> None:
    """清空发送队列并逐条通过 WebSocket 发出（文本/图片）。"""
    while True:
        try:
            item = send_queue.get_nowait()
        except queue.Empty:
            break
        try:
            if isinstance(item, (list, tuple)) and len(item) == 3:
                item = {
                    "type": "text",
                    "chat_id": item[0],
                    "to_id": item[1],
                    "text": item[2],
                }
            if not isinstance(item, dict):
                logger.warning("[WS] 发送队列项格式无效，已跳过")
                continue
            msg_type = item.get("type", "text")
            chat_id = item.get("chat_id", "")
            to_id = item.get("to_id", "")
            if msg_type == "image":
                image_url_or_path = item.get("image_url_or_path", "")
                width = int(item.get("width", 800))
                height = int(item.get("height", 600))
                if not image_url_or_path or not chat_id or not to_id:
                    logger.warning("[WS] 图片消息缺少 chat_id/to_id/image_url_or_path，已跳过")
                    continue
                is_http = image_url_or_path.startswith("http://") or image_url_or_path.startswith("https://")
                if is_http:
                    image_url = image_url_or_path
                else:
                    with cookie_lock:
                        cookie_for_upload = cookie_holder[0]
                    uploader = ImageUploader(cookie_for_upload)
                    image_url = await uploader.upload_image(image_url_or_path)
                    if not image_url:
                        logger.error("[WS] 图片上传失败，已跳过发送: %s", image_url_or_path[:80])
                        continue
                msg = build_lwp_image_message(chat_id, to_id, myid, image_url, width, height)
                await ws.send(json.dumps(msg, ensure_ascii=False))
                _log_send_image(to_id, image_url)
                if recent_sent is not None:
                    recent_sent.append(
                        (
                            time.monotonic(),
                            {
                                "type": "image",
                                "chat_id": chat_id,
                                "to_id": to_id,
                                "image_url_or_path": image_url,
                                "width": width,
                                "height": height,
                            },
                        )
                    )
            else:
                text = item.get("text", "")
                if not chat_id or not to_id:
                    logger.warning("[WS] 文本消息缺少 chat_id/to_id，已跳过")
                    continue
                msg = build_lwp_message(chat_id, to_id, myid, text)
                await ws.send(json.dumps(msg, ensure_ascii=False))
                _log_send(to_id, text)
                if recent_sent is not None:
                    recent_sent.append(
                        (
                            time.monotonic(),
                            {
                                "type": "text",
                                "chat_id": chat_id,
                                "to_id": to_id,
                                "text": text,
                            },
                        )
                    )
        except ConnectionClosed as e:
            _requeue_front(send_queue, item)
            logger.warning(
                "[WS] 发送失败(连接关闭)，消息已回队等待重连补发: type=%s chat_id=%s to_id=%s err=%s",
                item.get("type", "text"),
                item.get("chat_id", ""),
                item.get("to_id", ""),
                e,
            )
            break
        except Exception as e:
            _requeue_front(send_queue, item)
            logger.exception(
                "[WS] 发送队列消息异常，消息已回队等待重连补发: type=%s chat_id=%s to_id=%s err=%s",
                item.get("type", "text"),
                item.get("chat_id", ""),
                item.get("to_id", ""),
                e,
            )
            break


async def run_standalone_ws_with_callback(
    cookies_str: str,
    ws_env: dict,
    callback: Callable[[str, dict], None],
    send_queue: queue.Queue,
    message_expire_time: int | None = None,
    heartbeat_interval: int = 15,
    heartbeat_timeout: int = 5,
    stop_event: threading.Event | None = None,
    xianyu_api: XianyuApis | None = None,
    on_cookie_str_updated: Callable[[str], None] | None = None,
    on_fatal_error: Callable[[str], None] | None = None,
    on_send_notifier_ready: Callable[[Callable[[], None]], None] | None = None,
) -> None:
    """
    带回调和发送队列的独立 WebSocket：收到聊天/系统消息时调用 callback(message_type, payload)；
    从 send_queue 中取 (chat_id, to_id, text) 并发送。
    定时调用 loginuser.get 刷新 mtop Cookie；每次连接前重新 get_token 更新 IM accessToken。
    on_fatal_error：连接前刷新 token 连续失败达到上限时调用，便于上层同步连接状态。
    """
    if not ws_env.get("token"):
        raise RuntimeError("WsEnv 中无 token")
    api = xianyu_api if xianyu_api is not None else XianyuApis()
    if xianyu_api is None:
        api.set_cookies_from_str(cookies_str)
    cookies = trans_cookies(cookies_str)
    myid = cookies.get("unb")
    if not myid:
        raise RuntimeError("Cookie 中无 unb，无法发送消息")
    expire = message_expire_time or int(os.getenv("MESSAGE_EXPIRE_TIME", "300000"))
    cookie_holder: list[str] = [session_cookies_to_header_str(api.session)]
    cookie_lock = threading.Lock()
    refresh_interval = int(os.getenv("XIANYU_MTOP_REFRESH_INTERVAL_SEC", "600"))
    device_id_fixed = ws_env.get("did") or generate_device_id(myid)
    ws_ref: dict[str, Any] = {"ws": None}
    loop = asyncio.get_running_loop()
    skip_preconnect_get_token_after_keepalive = threading.Event()
    mtop_refresh_stop_event = threading.Event()
    send_signal = asyncio.Event()

    def notify_send() -> None:
        """跨线程通知发送协程：队列有新消息，立即尝试发送。"""
        try:
            loop.call_soon_threadsafe(send_signal.set)
        except Exception as e:
            logger.warning("[WS] 通知发送协程失败: %s", e)

    if on_send_notifier_ready is not None:
        try:
            on_send_notifier_ready(notify_send)
        except Exception:
            logger.exception("[WS] on_send_notifier_ready 回调异常")

    async def _async_close_ws_for_keepalive() -> None:
        w = ws_ref.get("ws")
        if w is None:
            return
        try:
            await w.close(code=1000, reason=WS_CLOSE_REASON_MTOP_KEEPALIVE)
            logger.info("[WS] mtop 保活闭环: 已请求关闭 WebSocket 以使用新 IM token 重连")
        except Exception as e:
            logger.warning("[WS] mtop 保活闭环关闭 WebSocket 异常: %s", e)

    def _mtop_refresh_loop() -> None:
        while True:
            deadline = time.monotonic() + refresh_interval
            while time.monotonic() < deadline:
                if mtop_refresh_stop_event.is_set():
                    logger.info("[WS] mtop 保活线程退出（WebSocket 主循环已结束，不再请求 loginuser.get）")
                    return
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                time.sleep(min(1.0, rem))
            if mtop_refresh_stop_event.is_set():
                logger.info("[WS] mtop 保活线程退出（WebSocket 主循环已结束，不再请求 loginuser.get）")
                return
            try:
                body: dict[str, Any] = {}
                had_set_cookie = False
                latest: str = ""
                should_close_ws = False
                with cookie_lock:
                    body, had_set_cookie = api.refresh_loginuser_session()
                    if not isinstance(body, dict):
                        body = {}
                    cookie_holder[0] = session_cookies_to_header_str(api.session)
                    latest = cookie_holder[0]
                    if had_set_cookie:
                        try:
                            res = api.get_token(device_id_fixed)
                            data = res.get("data") if isinstance(res, dict) else None
                            tok = None
                            if isinstance(data, dict):
                                tok = data.get("accessToken")
                            if tok:
                                ws_env["token"] = tok
                                cookie_holder[0] = session_cookies_to_header_str(api.session)
                                latest = cookie_holder[0]
                                should_close_ws = True
                                skip_preconnect_get_token_after_keepalive.set()
                                logger.info(
                                    "[WS] mtop 保活闭环: loginuser 含 Set-Cookie，已刷新 IM accessToken，长度=%s",
                                    len(tok),
                                )
                            else:
                                logger.warning(
                                    "[WS] mtop 保活闭环: Set-Cookie 后 get_token 未返回 accessToken，不触发重连 | ret=%s",
                                    res.get("ret") if isinstance(res, dict) else res,
                                )
                        except CookieExpiredError as e:
                            logger.error("[WS] mtop 保活闭环: get_token 失败 %s", e)
                        except Exception as e:
                            logger.exception("[WS] mtop 保活闭环: get_token 异常: %s", e)
                if on_cookie_str_updated is not None and latest:
                    on_cookie_str_updated(latest)
                logger.info(
                    "[WS] mtop loginuser.get 保活已执行 | ret=%s | set_cookie=%s | im_reconnect=%s",
                    body.get("ret"),
                    had_set_cookie,
                    should_close_ws,
                )
                if should_close_ws:
                    fut = asyncio.run_coroutine_threadsafe(_async_close_ws_for_keepalive(), loop)
                    try:
                        fut.result(timeout=20)
                    except Exception as e:
                        logger.warning("[WS] mtop 保活闭环等待关闭 WebSocket: %s", e)
            except Exception as e:
                logger.warning(f"[WS] mtop 保活 refresh_loginuser_session 异常: {e}")

    refresh_thread = threading.Thread(target=_mtop_refresh_loop, daemon=True, name="xianyu-mtop-refresh")
    refresh_thread.start()

    try:
        logger.info(f"[WS] 开始连接（带回调） {WS_BASE_URL} | myid={myid[:8]}...")
        last_heartbeat = time.time()
        last_heartbeat_response = time.time()
        heartbeat_task: asyncio.Task | None
        # 首轮连接沿用 get_token_from_cookies 拿到的 accessToken，避免短时间内再次请求 login.token 触发 RGV587
        use_startup_token_once = True
        token_refresh_retry_count = 0
        token_refresh_max_retries = int(os.getenv("XIANYU_TOKEN_REFRESH_MAX_RETRIES", "3"))
        resend_window_sec = float(os.getenv("XIANYU_WS_RESEND_ON_CLOSE_SEC", "1.0"))
        recent_max = int(os.getenv("XIANYU_WS_RESENT_RECENT_MAX", "64"))
        recent_sent: deque = deque(maxlen=recent_max)
    
        while True:
            if stop_event is not None and stop_event.is_set():
                logger.info("[WS] 用户请求停止，退出连接循环")
                break
            heartbeat_task = None
            try:
                try:
                    with cookie_lock:
                        if skip_preconnect_get_token_after_keepalive.is_set():
                            skip_preconnect_get_token_after_keepalive.clear()
                            logger.info("[WS] 保活刚刷新 IM token，跳过本次连接前 get_token")
                            cookie_holder[0] = session_cookies_to_header_str(api.session)
                            headers = _default_headers(cookie_holder[0])
                            latest_cookie = cookie_holder[0]
                        elif use_startup_token_once and ws_env.get("token"):
                            logger.info("[WS] 首次连接沿用启动时的 accessToken，跳过连接前 get_token")
                            use_startup_token_once = False
                            cookie_holder[0] = session_cookies_to_header_str(api.session)
                            headers = _default_headers(cookie_holder[0])
                            latest_cookie = cookie_holder[0]
                        else:
                            use_startup_token_once = False
                            device_id = ws_env.get("did") or generate_device_id(myid)
                            res = api.get_token(device_id)
                            data = res.get("data") if isinstance(res, dict) else None
                            if isinstance(data, dict) and data.get("accessToken"):
                                ws_env["token"] = data["accessToken"]
                            else:
                                logger.warning("[WS] 连接前 get_token 未返回 accessToken，沿用已有 ws_env.token")
                            cookie_holder[0] = session_cookies_to_header_str(api.session)
                            headers = _default_headers(cookie_holder[0])
                            latest_cookie = cookie_holder[0]
                    if on_cookie_str_updated is not None:
                        on_cookie_str_updated(latest_cookie)
                except CookieExpiredError as e:
                    token_refresh_retry_count += 1
                    logger.error(
                        "[WS] 连接前刷新 token 失败(%s/%s): %s",
                        token_refresh_retry_count,
                        token_refresh_max_retries,
                        e,
                    )
                    use_startup_token_once = False
                    if token_refresh_retry_count >= token_refresh_max_retries:
                        logger.error(
                            "[WS] 连接前刷新 token 连续失败达到上限(%s)，停止重连循环，请在闲鱼网页版完成风控验证后重启程序",
                            token_refresh_max_retries,
                        )
                        if on_fatal_error is not None:
                            try:
                                on_fatal_error(str(e))
                            except Exception:
                                logger.exception("[WS] on_fatal_error 回调异常")
                        break
                    await asyncio.sleep(5)
                    continue
                logger.info("[WS] 正在建立 WebSocket 连接...")
                async with websockets.connect(WS_BASE_URL, additional_headers=headers) as ws:
                    ws_ref["ws"] = ws
                    try:
                        logger.info("[WS] 连接已建立")
                        await send_reg(ws, ws_env, myid)
                        await asyncio.sleep(1)
                        await send_ack_diff(ws)
                        logger.info("[WS] 连接注册完成")
                        if token_refresh_retry_count > 0:
                            logger.info("[WS] 连接恢复成功，重置 token 刷新失败计数")
                        token_refresh_retry_count = 0
                        last_heartbeat = time.time()
                        last_heartbeat_response = time.time()
    
                        async def heartbeat_loop() -> None:
                            nonlocal last_heartbeat, last_heartbeat_response
                            while True:
                                if stop_event is not None and stop_event.is_set():
                                    await ws.close()
                                    return
                                now = time.time()
                                if now - last_heartbeat >= heartbeat_interval:
                                    try:
                                        await send_heartbeat(ws)
                                        last_heartbeat = now
                                    except Exception as e:
                                        logger.warning(f"[WS] 心跳发送失败: {e}")
                                        break
                                if (now - last_heartbeat_response) > (heartbeat_interval + heartbeat_timeout):
                                    logger.warning("[WS] 心跳响应超时，可能连接已断开")
                                    break
                                await asyncio.sleep(1)
    
                        heartbeat_task = asyncio.create_task(heartbeat_loop())
    
                        async def drain_send_queue() -> None:
                            await _drain_send_queue(
                                send_queue, ws, myid, cookie_lock, cookie_holder, recent_sent
                            )
    
                        async def send_queue_loop() -> None:
                            while True:
                                await send_signal.wait()
                                send_signal.clear()
                                await drain_send_queue()
    
                        sender_task = asyncio.create_task(send_queue_loop())
                        async for message in ws:
                            try:
                                raw_preview = (message[:120] + "…") if len(message) > 120 else message
                                logger.debug(f"[WS] 收到帧 长度={len(message)} 预览: {raw_preview}")
                                message_data = json.loads(message)
                                if _is_heartbeat_response(message_data):
                                    last_heartbeat_response = time.time()
                                    logger.info("[WS] 收到心跳响应")
                                    await drain_send_queue()
                                    continue
                                if "headers" in message_data and "mid" in message_data["headers"]:
                                    ack = {
                                        "code": 200,
                                        "headers": {
                                            "mid": message_data["headers"]["mid"],
                                            "sid": message_data["headers"].get("sid", ""),
                                        },
                                    }
                                    for key in ("app-key", "ua", "dt"):
                                        if key in message_data["headers"]:
                                            ack["headers"][key] = message_data["headers"][key]
                                    await ws.send(json.dumps(ack))
                                    logger.debug("[WS] 已发送 ACK")
                                parsed = _parse_sync_frame_to_callback_payload(message, expire, myid)
                                if parsed is not None:
                                    msg_type, payload = parsed
                                    try:
                                        callback(msg_type, payload)
                                    except Exception as e:
                                        logger.exception(f"[WS] 回调异常: {e}")
                                await drain_send_queue()
                            except json.JSONDecodeError as e:
                                logger.warning(f"[WS] 消息 JSON 解析失败: {e} | 原始: {message[:100]}...")
                            except Exception as e:
                                logger.exception(f"[WS] 处理消息异常: {e}")
                        if sender_task and not sender_task.done():
                            sender_task.cancel()
                            try:
                                await sender_task
                            except asyncio.CancelledError:
                                pass
                    finally:
                        ws_ref["ws"] = None
    
            except ConnectionClosed as e:
                logger.warning(f"[WS] 连接已关闭: {e}")
                _resend_recent_outbound_on_connection_closed(
                    e, send_queue, recent_sent, resend_window_sec, notify_send
                )
            except Exception as e:
                logger.exception(f"[WS] 连接异常: {e}")
            finally:
                if heartbeat_task and not heartbeat_task.done():
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass
            if stop_event is not None and stop_event.is_set():
                logger.info("[WS] 用户请求停止，退出连接循环")
                break
            logger.info("[WS] 5 秒后重连...")
            await asyncio.sleep(5)
    finally:
        mtop_refresh_stop_event.set()
        logger.info(
            "[WS] WebSocket 主循环已结束，已停止 mtop 定时保活（含用户停止、风控致命退出等，不再静默请求 loginuser.get）"
        )
