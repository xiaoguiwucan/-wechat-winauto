"""群发配置：按目标群组/私聊名子串过滤。

SQLite 中 JSON 列在 SQL 里多为含 \\uXXXX 转义序列的文本，对 UTF-8 子串的 LIKE/INSTR
往往匹配不到。改为在 ORM 反序列化后的 list[str] 上做子串比较（不依赖库内 JSON 转义）。"""

from __future__ import annotations

from typing import Any


def broadcast_config_matches_group_name(needle: str, group_names: Any) -> bool:
    """
    若 group_names 中任一名称（大小写不敏感，适用于拉丁字母）包含 needle 子串则 True。
    needle 经 strip 后为空则视为不限制（由调用方决定是否调用本函数）。
    """
    n = (needle or "").strip()
    if not n:
        return True
    n_fold = n.casefold()
    if not group_names:
        return False
    if isinstance(group_names, (list, tuple)):
        for x in group_names:
            s = str(x) if x is not None else ""
            if n_fold in s.casefold():
                return True
        return False
    return n_fold in str(group_names).casefold()
