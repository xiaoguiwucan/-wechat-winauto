"""
Edge 浏览器启动、CDP 连接、Cookie 提取、宝贝列表采集
"""
import asyncio
import os
import subprocess
import time
from typing import Tuple
from urllib.parse import urlparse, parse_qs

import requests
from loguru import logger

from .cdp_client import (
    CDPSession,
    create_target_and_get_ws,
    create_target_with_url,
    get_browser_ws_url,
    get_pages,
    close_target,
)


EDGE_PATHS = [
    os.environ.get("EDGE_PATH"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

XIANYU_URL = "https://www.goofish.com/"
XIANYU_IM_URL = "https://www.goofish.com/im"
CDP_ENDPOINT = "http://localhost:9222"
CDP_JSON_VERSION = "http://localhost:9222/json/version"


def _debug_user_data_dir() -> str:
    d = os.path.join(os.environ.get("TEMP", os.path.expandvars("%TEMP%")), "xianyu-edge-cdp")
    os.makedirs(d, exist_ok=True)
    return d


def _find_edge_path() -> str:
    """查找 Edge 可执行文件路径"""
    for path in EDGE_PATHS:
        if path and os.path.isfile(path):
            return path
    raise FileNotFoundError(
        "未找到 Edge 浏览器。请设置环境变量 EDGE_PATH 指定 msedge.exe 路径。"
    )


def _is_cdp_ready() -> bool:
    """检查 CDP 端口是否就绪"""
    try:
        resp = requests.get(CDP_JSON_VERSION, timeout=2)
        ok = resp.status_code == 200
        if ok:
            logger.debug(f"CDP 就绪: {CDP_JSON_VERSION} -> {resp.status_code}")
        return ok
    except Exception as e:
        logger.debug(f"CDP 未就绪: {e}")
        return False


def launch_edge_with_debugging(
    port: int = 9222,
    user_data_dir: str | None = None,
) -> subprocess.Popen | None:
    """
    使用 --remote-debugging-port 启动 Edge 浏览器。
    若端口已被占用则直接返回 None。
    """
    logger.info("检查 CDP 端口是否已被占用...")
    if _is_cdp_ready():
        logger.info(f"CDP 端口 {port} 已就绪，将连接已有浏览器实例（不启动新 Edge）")
        return None

    logger.info("正在查找 Edge 可执行文件...")
    edge_path = _find_edge_path()
    logger.info(f"已找到 Edge: {edge_path}")
    if user_data_dir is not None:
        os.makedirs(user_data_dir, exist_ok=True)
    else:
        user_data_dir = _debug_user_data_dir()
    logger.info(f"使用独立用户数据目录: {user_data_dir}")
    cmd = [
        edge_path,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={user_data_dir}",
    ]
    logger.info(f"启动 Edge: {' '.join(cmd)}")
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    logger.info(f"Edge 子进程已启动, pid={process.pid}，等待 CDP 端口就绪...")

    for i in range(30):
        time.sleep(0.5)
        if _is_cdp_ready():
            logger.info(f"Edge 已启动，CDP 连接就绪（约 {(i + 1) * 0.5}s 后）")
            return process
        if (i + 1) % 6 == 0:
            logger.info(f"仍在等待 CDP... 已等待 {(i + 1) * 0.5}s")
    raise RuntimeError("Edge 启动超时，CDP 端口未就绪")


def _cookies_to_str(cookies: list) -> str:
    """将 CDP cookies 转为 name=value; ... 字符串，同名取后者"""
    seen = {}
    for c in cookies:
        seen[c["name"]] = c["value"]
    return "; ".join(f"{k}={v}" for k, v in seen.items())


_SIDEBAR_RENDER_WAIT = 5.0

_GET_IM_LINK_HREF_JS = """(function() {
    function queryAllDeep(root, selector) {
        var list = root.querySelectorAll(selector);
        var result = Array.prototype.slice.call(list);
        var all = root.querySelectorAll('*');
        for (var i = 0; i < all.length; i++) {
            if (all[i].shadowRoot) {
                result = result.concat(queryAllDeep(all[i].shadowRoot, selector));
            }
        }
        return result;
    }
    var links = queryAllDeep(document, 'a[href*="/im"]');
    for (var i = 0; i < links.length; i++) {
        if (links[i].textContent && links[i].textContent.trim().indexOf('消息') !== -1) {
            return links[i].href || '';
        }
    }
    return '';
})();"""


async def connect_and_wait_for_login(
    base_url: str = CDP_ENDPOINT,
    poll_interval: float = 2.0,
    poll_timeout: float = 300.0,
    im_wait_timeout: float = 120.0,
) -> Tuple[str, str, str]:
    """
    通过 CDP 连接浏览器，打开闲鱼页，轮询等待用户登录；
    返回 (cookies_str, message_target_id, home_page_id)。
    """
    logger.info("connect_and_wait_for_login: 开始")
    home_page_id, ws_url = await create_target_and_get_ws(base_url)
    logger.info("已创建新页签 (about:blank)，用于打开闲鱼")

    async with CDPSession(ws_url) as session:
        logger.info(f"即将导航到闲鱼: {XIANYU_URL}")
        await session.navigate(XIANYU_URL, timeout_ms=30000)
        logger.info(f"已打开 {XIANYU_URL}，请在浏览器中完成登录")

        start = time.time()
        poll_count = 0
        logger.info(f"开始轮询登录状态，间隔 {poll_interval}s，超时 {poll_timeout}s")

        while (time.time() - start) < poll_timeout:
            poll_count += 1
            cookies = await session.get_cookies([XIANYU_URL, "https://h5api.m.goofish.com"])
            cookie_dict = {c["name"]: c["value"] for c in cookies}
            if "unb" in cookie_dict:
                logger.info(
                    "检测到登录成功 (unb cookie)，等待页面渲染侧边栏（约 %.0f 秒）...",
                    _SIDEBAR_RENDER_WAIT,
                )
                await asyncio.sleep(_SIDEBAR_RENDER_WAIT)
                logger.info("查找「消息」链接并获取 URL...")
                eval_result = await session.evaluate(_GET_IM_LINK_HREF_JS)
                im_url = (eval_result.get("value") or "").strip()
                if not im_url:
                    await asyncio.sleep(1)
                    eval_result = await session.evaluate(_GET_IM_LINK_HREF_JS)
                    im_url = (eval_result.get("value") or "").strip()
                if im_url:
                    logger.info("已获取消息页 URL，用 CDP 新建页签打开: %s", im_url[:60])
                    try:
                        await create_target_with_url(base_url, im_url)
                    except Exception as e:
                        logger.warning("CDP 创建消息页签失败: %s，改为当前页导航", e)
                        im_url = ""
                if not im_url:
                    logger.warning("未在页面上找到「消息」链接，改为在当前页签直接打开消息页")
                    await session.navigate(XIANYU_IM_URL, timeout_ms=30000)
                    await asyncio.sleep(2)
                    cookies = await session.get_cookies(
                        [XIANYU_URL, "https://h5api.m.goofish.com", "https://www.goofish.com/im"]
                    )
                    cookies_str = _cookies_to_str(cookies)
                    logger.info("已在当前页签打开消息页并获取 cookies")
                    return cookies_str, home_page_id, home_page_id
                im_start = time.time()
                navigate_fallback_after = 25.0
                while (time.time() - im_start) < im_wait_timeout:
                    all_pages = get_pages(base_url)
                    for p in all_pages:
                        url = p.get("url", "") or ""
                        if "/im" in url:
                            logger.info("已检测到消息页，正在获取 cookies...")
                            cookies = await session.get_cookies(
                                [XIANYU_URL, "https://h5api.m.goofish.com", "https://www.goofish.com/im"]
                            )
                            cookies_str = _cookies_to_str(cookies)
                            logger.info(f"已找到消息页: {url[:60]}...")
                            return cookies_str, p.get("id", ""), home_page_id
                    elapsed_im = time.time() - im_start
                    if elapsed_im >= navigate_fallback_after:
                        logger.info(
                            "未检测到消息页新页签，改为在当前页签直接打开消息页（%.0fs 兜底）",
                            navigate_fallback_after,
                        )
                        await session.navigate(XIANYU_IM_URL, timeout_ms=30000)
                        await asyncio.sleep(2)
                        cookies = await session.get_cookies(
                            [XIANYU_URL, "https://h5api.m.goofish.com", "https://www.goofish.com/im"]
                        )
                        cookies_str = _cookies_to_str(cookies)
                        logger.info("已在当前页签打开消息页并获取 cookies")
                        return cookies_str, home_page_id, home_page_id
                    await asyncio.sleep(poll_interval)
                logger.error("等待消息页超时")
                raise TimeoutError("未能打开消息页，请手动点击右侧「消息」后重新运行")

            elapsed = time.time() - start
            if poll_count <= 3 or poll_count % 10 == 0:
                logger.info(
                    f"轮询 #{poll_count} 未检测到登录 (unb)，已等待 {elapsed:.1f}s，cookie 数量={len(cookies)}"
                )
            await asyncio.sleep(poll_interval)

    logger.error(f"轮询 {poll_count} 次后登录超时")
    raise TimeoutError("登录超时，请确保在浏览器中完成闲鱼登录")


def _extract_spm_from_url(url: str) -> str:
    """从 URL 中提取 spm 参数值"""
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    spm_values = qs.get("spm") or qs.get("spm_cnt") or qs.get("spm_pre")
    if spm_values:
        return spm_values[0]
    if parsed.fragment:
        frag_qs = parse_qs(parsed.fragment.split("?", 1)[-1]) if "?" in parsed.fragment else {}
        spm_values = frag_qs.get("spm")
        if spm_values:
            return spm_values[0]
    return ""


def _parse_item_list_response(data: dict) -> list[dict]:
    """从 mtop.idle.web.xyh.item.list 的响应中提取宝贝信息列表"""
    items = []
    card_list = data.get("data", {}).get("cardList", [])
    for card in card_list:
        card_data = card.get("cardData", {})
        if not card_data:
            continue
        item_id = card_data.get("id", "")
        if not item_id:
            continue
        detail = card_data.get("detailParams", {})
        price_info = card_data.get("priceInfo", {})
        pic_info = card_data.get("picInfo", {})
        items.append({
            "item_id": item_id,
            "title": card_data.get("title", ""),
            "price": price_info.get("price", detail.get("soldPrice", "")),
            "pic_url": pic_info.get("picUrl", detail.get("picUrl", "")),
            "category_id": card_data.get("categoryId", ""),
            "item_status": card_data.get("itemStatus", 0),
            "has_video": pic_info.get("hasVideo", False),
            "auction_type": card_data.get("auctionType", ""),
        })
    return items


async def fetch_items_from_personal_page(
    base_url: str = CDP_ENDPOINT,
    im_url: str = "",
    timeout: float = 30.0,
) -> list[dict]:
    """
    打开闲鱼个人页，截获宝贝列表 API 响应，返回解析后的宝贝列表。
    如果获取失败则返回空列表（不阻断启动流程）。
    """
    spm = _extract_spm_from_url(im_url) if im_url else ""
    personal_url = f"https://www.goofish.com/personal?spm={spm}" if spm else "https://www.goofish.com/personal"
    logger.info(f"fetch_items_from_personal_page: 打开个人页 {personal_url}")

    personal_target_id = None
    try:
        personal_target_id, ws_url = await create_target_and_get_ws(base_url)
        async with CDPSession(ws_url) as session:
            await session.send("Network.enable")

            nav_task = asyncio.ensure_future(session.navigate(personal_url, timeout_ms=30000))
            try:
                raw_json = await session.wait_for_network_response(
                    "mtop.idle.web.xyh.item.list", timeout=timeout
                )
            except asyncio.TimeoutError:
                logger.warning("fetch_items_from_personal_page: 等待宝贝列表 API 超时")
                return []

            await asyncio.sleep(0.5)

            all_items = _parse_item_list_response(raw_json)
            logger.info(f"fetch_items_from_personal_page: 获取到 {len(all_items)} 个宝贝")

            has_next = raw_json.get("data", {}).get("nextPage", False)
            if has_next:
                logger.info("fetch_items_from_personal_page: 检测到有下一页，通过滚动加载更多...")
                for page_num in range(2, 20):
                    await session.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await asyncio.sleep(1.5)
                    try:
                        next_json = await session.wait_for_network_response(
                            "mtop.idle.web.xyh.item.list", timeout=8.0
                        )
                        next_items = _parse_item_list_response(next_json)
                        if not next_items:
                            break
                        all_items.extend(next_items)
                        logger.info(f"fetch_items_from_personal_page: 第{page_num}页获取 {len(next_items)} 个宝贝，累计 {len(all_items)}")
                        if not next_json.get("data", {}).get("nextPage", False):
                            break
                    except asyncio.TimeoutError:
                        logger.debug("fetch_items_from_personal_page: 翻页等待超时，停止加载")
                        break

            return all_items

    except Exception as e:
        logger.warning(f"fetch_items_from_personal_page: 获取宝贝列表失败: {e}")
        return []
    finally:
        if personal_target_id:
            try:
                browser_ws = get_browser_ws_url(base_url)
                await close_target(browser_ws, personal_target_id)
                logger.info("fetch_items_from_personal_page: 已关闭个人页页签")
            except Exception as e:
                logger.warning(f"fetch_items_from_personal_page: 关闭个人页页签失败: {e}")
