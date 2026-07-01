"""
工具调用 reply_content 归一化：支持字符串、字符串数组、组合消息对象数组。
"""
import json
from typing import Any, Dict, List, Optional, Tuple

MAX_COMBINED_SEGMENTS = 5


def _segment_from_item(item: Any) -> Optional[Dict[str, str]]:
    """将列表元素转为 {type, content}，无效或空白段返回 None。"""
    if isinstance(item, str):
        text = item.strip()
        if not text:
            return None
        return {"type": "text", "content": text}
    if isinstance(item, dict):
        content = item.get("content")
        if content is None:
            return None
        text = str(content).strip()
        if not text:
            return None
        msg_type = item.get("type") or "text"
        if isinstance(msg_type, str):
            msg_type = msg_type.strip().lower() or "text"
        else:
            msg_type = "text"
        return {"type": msg_type, "content": text}
    return None


def normalize_tool_reply_content(
    raw: Any,
    reply_type: Optional[str] = None,
) -> Tuple[str, str]:
    """
    归一化工具调用 JSON 中的 reply_content。

    Returns:
        (content, reply_type): content 为发送层字符串；combined 时为 JSON 数组字符串。
    """
    explicit_type = (reply_type or "").strip().lower() if reply_type else ""

    if isinstance(raw, list):
        segments: List[Dict[str, str]] = []
        for item in raw[:MAX_COMBINED_SEGMENTS]:
            seg = _segment_from_item(item)
            if seg:
                segments.append(seg)
        if not segments:
            return "", explicit_type or "text"
        if len(segments) == 1:
            return segments[0]["content"], explicit_type or "text"
        return (
            json.dumps(segments, ensure_ascii=False),
            explicit_type or "combined",
        )

    if isinstance(raw, str):
        text = raw.strip()
        if explicit_type == "combined":
            return raw, "combined"
        return text, explicit_type or "text"

    if raw is None:
        return "", explicit_type or "text"

    text = str(raw).strip()
    return text, explicit_type or "text"


def iter_combined_messages(content: str) -> List[Dict[str, Any]]:
    """解析 combined 类型的 content JSON 字符串为消息列表。"""
    if not content or not str(content).strip():
        return []
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [m for m in parsed if isinstance(m, dict)]
