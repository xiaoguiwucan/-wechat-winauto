"""
企业微信位置消息：解析 msgData、格式化 content、供 UI/LLM 展示。
"""
from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

LOCATION_PREFIX = "[位置] "
_BASE64_TEXT_RE = re.compile(r"^[A-Za-z0-9+/=]+$")


def decode_wecom_base64_text(value: Any) -> str:
    """尝试 base64 解码企微文本字段；失败则返回原字符串。"""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    text = value.strip()
    if not text:
        return ""
    if not _BASE64_TEXT_RE.match(text) or len(text) < 4:
        return text
    try:
        decoded = base64.b64decode(text).decode("utf-8", errors="strict").strip()
        if decoded:
            return decoded
    except Exception:
        pass
    return text


def extract_location_from_msg_data(msg_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    从 msgData 提取位置字段。
    兼容顶层 flat 与 nested location 对象；title 回退 name。
    """
    if not msg_data or not isinstance(msg_data, dict):
        return {}

    nested = msg_data.get("location")
    if isinstance(nested, dict) and nested:
        source = nested
    else:
        source = msg_data

    title = source.get("title")
    if title is None or (isinstance(title, str) and not title.strip()):
        title = source.get("name") or ""
    if title is None:
        title = ""

    address_raw = source.get("address") or ""
    address = decode_wecom_base64_text(address_raw)

    latitude = source.get("latitude")
    longitude = source.get("longitude")
    zoom = source.get("zoom")
    if zoom is None:
        zoom = source.get("scale")

    result: Dict[str, Any] = {
        "latitude": latitude,
        "longitude": longitude,
        "title": str(title).strip() if title is not None else "",
        "address": address,
    }
    if zoom is not None:
        try:
            result["zoom"] = int(zoom)
        except (TypeError, ValueError):
            result["zoom"] = zoom
    return result


def format_wecom_location_content(
    *,
    latitude: Any,
    longitude: Any,
    title: str = "",
    address: str = "",
    zoom: Any = None,
) -> str:
    """生成单行 content: [位置] {json}"""
    payload: Dict[str, Any] = {
        "latitude": latitude,
        "longitude": longitude,
        "title": title or "",
        "address": address or "",
    }
    if zoom is not None:
        payload["zoom"] = zoom
    return f"{LOCATION_PREFIX}{json.dumps(payload, ensure_ascii=False)}"


def format_wecom_location_content_from_msg_data(
    msg_data: Optional[Dict[str, Any]],
) -> str:
    """从 msgData 提取并格式化为单行 content。"""
    loc = extract_location_from_msg_data(msg_data)
    if not loc:
        return "[位置]"
    return format_wecom_location_content(
        latitude=loc.get("latitude"),
        longitude=loc.get("longitude"),
        title=loc.get("title", ""),
        address=loc.get("address", ""),
        zoom=loc.get("zoom"),
    )


def parse_wecom_location_content(content: str) -> Optional[Dict[str, Any]]:
    """从 `[位置] {json}` 反解析位置字段。"""
    if not content or not isinstance(content, str):
        return None
    s = content.strip()
    if not s.startswith(LOCATION_PREFIX):
        return None
    json_part = s[len(LOCATION_PREFIX) :].strip()
    if not json_part:
        return None
    try:
        data = json.loads(json_part)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def format_wecom_location_for_llm(content: str) -> str:
    """
    生成 LLM 可读摘要（不含 [位置] 前缀重复）。
    例: 标题 - 地址 (24.09,97.94) zoom=8
    """
    data = parse_wecom_location_content(content)
    if not data:
        text = (content or "").strip()
        return text if text else "[位置]"

    title = (data.get("title") or "").strip()
    address = (data.get("address") or "").strip()
    lat = data.get("latitude")
    lng = data.get("longitude")
    zoom = data.get("zoom")

    parts = []
    if title and address:
        parts.append(f"{title} - {address}")
    elif title:
        parts.append(title)
    elif address:
        parts.append(address)

    if lat is not None and lng is not None:
        try:
            parts.append(f"({float(lat):.5g},{float(lng):.5g})")
        except (TypeError, ValueError):
            parts.append(f"({lat},{lng})")

    if zoom is not None:
        parts.append(f"zoom={zoom}")

    if parts:
        return " ".join(parts)
    return "[位置]"


def format_wecom_location_for_display(content: str) -> str:
    """供管理后台展示的可读文本。"""
    data = parse_wecom_location_content(content)
    if not data:
        return (content or "").strip() or "[位置]"

    title = (data.get("title") or "").strip()
    address = (data.get("address") or "").strip()
    lat = data.get("latitude")
    lng = data.get("longitude")
    zoom = data.get("zoom")

    label_parts = []
    if title and address:
        label_parts.append(f"{title} - {address}")
    elif title:
        label_parts.append(title)
    elif address:
        label_parts.append(address)
    else:
        label_parts.append("位置")

    detail_parts = []
    if lat is not None and lng is not None:
        detail_parts.append(f"{lat}, {lng}")
    if zoom is not None:
        detail_parts.append(f"zoom: {zoom}")

    if detail_parts:
        return f"{' '.join(label_parts)} | {' '.join(detail_parts)}"
    return " ".join(label_parts)
