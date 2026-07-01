"""
闲鱼会话 API：封装浏览器启动、登录、WebSocket 监听、发送消息与商品信息查询。
支持多实例：start() 串行（全局锁），每个实例独立 WebSocket。
"""
import asyncio
import os
import re
import threading
from collections.abc import Callable
from queue import Queue

from config.logging import get_logger

logger = get_logger("wxservice.xianyu.session")

from .browser_controller import (
    CDP_ENDPOINT,
    launch_edge_with_debugging,
    connect_and_wait_for_login,
    fetch_items_from_personal_page,
)
from .cdp_client import get_browser_ws_url, close_target, close_all_targets, get_pages
from .xianyu_apis import XianyuApis, CookieExpiredError
from .xianyu_standalone_ws import get_token_from_cookies, run_standalone_ws_with_callback

_start_lock = threading.Lock()


class XianyuSession:
    """
    闲鱼会话：初始化时传入 id（仅字母数字）和回调函数；
    启动时用 xianyu_data/{id} 作为浏览器数据目录，串行登录后独立监听 WebSocket；
    提供发送消息和带缓存的商品信息查询。
    """

    def __init__(
        self,
        id_string: str,
        callback: Callable[[str, dict, "XianyuSession"], None],
        on_ready: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        if not re.match(r"^[A-Za-z0-9_]+$", id_string):
            raise ValueError("id_string 仅允许字母、数字和下划线")
        self._id_string = id_string
        self._callback = callback
        self._on_ready = on_ready
        self._on_error = on_error
        self._user_data_dir = os.path.join(os.getcwd(), "xianyu_data", id_string)
        self._cookies_str: str | None = None
        self._ws_env: dict | None = None
        self._api: XianyuApis | None = None
        self._send_queue: Queue = Queue()
        self._send_notifier: Callable[[], None] | None = None
        self._item_cache: dict[str, dict] = {}
        self._item_list_cache: list[dict] = []
        self._ready_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """不阻塞主线程：在后台线程中串行执行浏览器+登录，然后进入 WebSocket 循环。"""
        def _run() -> None:
            try:
                with _start_lock:
                    logger.info(f"[Session {self._id_string}] 启动浏览器，用户数据目录: {self._user_data_dir}")
                    process = launch_edge_with_debugging(port=9222, user_data_dir=self._user_data_dir)
                    logger.info(f"[Session {self._id_string}] 连接 CDP 并等待登录...")
                    cookies_str, message_target_id, home_page_id = asyncio.run(
                        connect_and_wait_for_login(CDP_ENDPOINT)
                    )
                    logger.info(f"[Session {self._id_string}] 登录成功，获取 token...")
                    try:
                        api = XianyuApis()
                        api.set_cookies_from_str(cookies_str)
                        ws_env = get_token_from_cookies(cookies_str, api=api)
                    except CookieExpiredError as e:
                        logger.error(f"[Session {self._id_string}] {e}")
                        if self._on_error is not None:
                            self._on_error(str(e))
                        return
                    except Exception as e:
                        logger.exception(f"[Session {self._id_string}] 获取 token 失败: {e}")
                        if self._on_error is not None:
                            self._on_error(str(e))
                        return
                    # 在关闭浏览器页签之前，打开个人页获取宝贝列表
                    logger.info(f"[Session {self._id_string}] 获取宝贝列表...")
                    im_url_for_spm = ""
                    try:
                        all_pages = get_pages(CDP_ENDPOINT)
                        for p in all_pages:
                            page_url = p.get("url", "") or ""
                            if "/im" in page_url:
                                im_url_for_spm = page_url
                                break
                    except Exception:
                        pass
                    try:
                        fetched_items = asyncio.run(
                            fetch_items_from_personal_page(
                                base_url=CDP_ENDPOINT,
                                im_url=im_url_for_spm,
                                timeout=30.0,
                            )
                        )
                        self._item_list_cache = fetched_items
                        for item in fetched_items:
                            iid = item.get("item_id", "")
                            if iid:
                                self._item_cache[iid] = item
                        logger.info(f"[Session {self._id_string}] 已缓存 {len(fetched_items)} 个宝贝")
                    except Exception as e:
                        logger.warning(f"[Session {self._id_string}] 获取宝贝列表失败（不影响启动）: {e}")

                    logger.info(f"[Session {self._id_string}] 关闭消息页与闲鱼首页...")
                    try:
                        if process is not None:
                            asyncio.run(close_all_targets(CDP_ENDPOINT))
                        else:
                            browser_ws = get_browser_ws_url(CDP_ENDPOINT)
                            asyncio.run(close_target(browser_ws, message_target_id))
                            if home_page_id is not None and home_page_id != message_target_id:
                                asyncio.run(close_target(browser_ws, home_page_id))
                    except Exception as e:
                        logger.warning(f"[Session {self._id_string}] 关闭页签异常: {e}")
                    if process is not None:
                        try:
                            process.terminate()
                        except Exception as e:
                            logger.warning(f"[Session {self._id_string}] 终止浏览器进程异常: {e}")
                self._cookies_str = cookies_str
                self._ws_env = ws_env
                self._api = api
                self._ready_event.set()
                if self._on_ready is not None:
                    try:
                        self._on_ready()
                    except Exception as e:
                        logger.exception(f"[Session {self._id_string}] on_ready 异常: {e}")
                logger.info(f"[Session {self._id_string}] 进入 WebSocket 循环...")
                asyncio.run(
                    run_standalone_ws_with_callback(
                        cookies_str,
                        ws_env,
                        lambda msg_type, payload: self._callback(msg_type, payload, self),
                        self._send_queue,
                        stop_event=self._stop_event,
                        xianyu_api=self._api,
                        on_cookie_str_updated=lambda s: setattr(self, "_cookies_str", s),
                        on_fatal_error=self._on_error,
                        on_send_notifier_ready=lambda fn: setattr(self, "_send_notifier", fn),
                    )
                )
            except Exception as e:
                logger.exception(f"[Session {self._id_string}] 运行异常: {e}")
                if self._on_error is not None:
                    self._on_error(str(e))

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """请求停止会话：置位停止信号，后台 WebSocket 循环将退出并不再重连。"""
        self._stop_event.set()

    def wait_ready(self, timeout: float | None = None) -> bool:
        """阻塞直到会话就绪，或超时。"""
        return self._ready_event.wait(timeout=timeout)

    def send_message(self, chat_id: str, to_id: str, text: str) -> None:
        """将一条文本聊天消息放入发送队列（兼容 3 元组格式，由 WS 端解析）。"""
        from core.license_guard import require_send_capability
        if not require_send_capability("xianyu.send_message"):
            return
        self._send_queue.put((chat_id, to_id, text))
        if self._send_notifier is not None:
            self._send_notifier()

    def send_image(
        self,
        chat_id: str,
        to_id: str,
        image_path_or_url: str,
        width: int = 800,
        height: int = 600,
    ) -> None:
        """将一条图片消息放入发送队列。image_path_or_url 为本地路径或已有 CDN URL。"""
        from core.license_guard import require_send_capability
        if not require_send_capability("xianyu.send_image"):
            return
        self._send_queue.put(
            {
                "type": "image",
                "chat_id": chat_id,
                "to_id": to_id,
                "image_url_or_path": image_path_or_url,
                "width": width,
                "height": height,
            }
        )
        if self._send_notifier is not None:
            self._send_notifier()

    def get_item_info(self, item_id: str, force_refresh: bool = False) -> dict:
        """根据商品 id 获取商品信息（带缓存）。"""
        if not self._ready_event.is_set():
            raise RuntimeError("会话尚未就绪，请先 wait_ready() 或等待 on_ready 回调")
        if self._api is None:
            raise RuntimeError("会话 API 未初始化")
        if not force_refresh and item_id in self._item_cache:
            return self._item_cache[item_id]
        res = self._api.get_item_info(item_id)
        if isinstance(res, dict) and "error" not in res:
            self._item_cache[item_id] = res
        return res

    def get_all_items(self) -> list[dict]:
        """返回启动时从个人页获取到的全部宝贝列表（内存缓存）。"""
        return list(self._item_list_cache)
