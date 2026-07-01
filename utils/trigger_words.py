"""触发词配置解析与消息门控（供智能回复等模块使用，避免测试拖入全量服务依赖）。"""
from __future__ import annotations

from typing import Any, List, Tuple


def parse_trigger_words(raw: Any) -> List[str]:
    """多行触发词：每行一条；strip、去空行、按出现顺序去重。"""
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        w = line.strip()
        if w and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def trigger_gating(message: str, raw_config: Any) -> Tuple[bool, str]:
    """
    若配置中无有效触发词则放行；否则仅当 message 包含至少一个词时放行。
    对命中的词按长度从长到短 replace 后 strip 得到处理后正文。
    """
    words = parse_trigger_words(raw_config)
    if not words:
        return True, message
    matched = [w for w in words if w in message]
    if not matched:
        return False, message
    matched.sort(key=len, reverse=True)
    processed = message
    for w in matched:
        processed = processed.replace(w, "")
    return True, processed.strip()
