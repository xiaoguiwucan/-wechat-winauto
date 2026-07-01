"""
微信会话目录（stats.chat_session_catalog）纯函数：签名、稳定 id、合并与标签继承。

增量同步规则：
- 自顶向下滚动；每屏若每条可见会话的 sig 均与缓存中某条完全一致，则停止（进入旧列表区域）。
- 连续多屏无任何新 sig 加入 head 时视为滚到底部，停止并标记 partial。
- 合并：head（新前缀）+ 停滚屏首条（作边界）+ 缓存中该条之后的后缀；无边界行时用 partial prepend。
- 目录展示顺序：有 time 的条目在前，无 time 的条目稳定置于列表末尾。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

CHAT_SESSION_CATALOG_KEY = "chat_session_catalog"


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm(s: Optional[str]) -> str:
    if s is None:
        return ""
    return " ".join(str(s).split())


def compute_session_sig(
    display_name: str,
    time: Optional[str],
    preview: Optional[str],
    *,
    raw_fallback: Optional[str] = None,
) -> str:
    """与微信列表行一致的签名，用于锚点命中。"""
    if raw_fallback is not None and not _norm(display_name) and not _norm(time) and not _norm(preview):
        payload = _norm(raw_fallback)
    else:
        payload = "|".join((_norm(display_name), _norm(time), _norm(preview)))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _slug_base(name: str) -> str:
    s = _norm(name)[:120]
    s = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", s, flags=re.UNICODE)
    s = s.strip("_") or "session"
    return s[:80]


def sort_sessions_time_last(sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """有时间的行保持相对顺序在前；无时间（空或仅空白）的行保持相对顺序在后。"""
    with_t: List[Dict[str, Any]] = []
    without_t: List[Dict[str, Any]] = []
    for r in sessions:
        if _norm(r.get("time")):
            with_t.append(r)
        else:
            without_t.append(r)
    return with_t + without_t


def page_sigs_all_in_known(
    page: List[Dict[str, Any]], known_sigs: Set[str]
) -> bool:
    """当前屏非空且每条均有 sig，且每个 sig 都在 known_sigs 中（完全一致）。"""
    if not page:
        return False
    for row in page:
        sig = row.get("sig")
        if not sig or str(sig) not in known_sigs:
            return False
    return True


def catalog_old_sig_set(old_sessions: List[Dict[str, Any]]) -> Set[str]:
    """缓存中所有会话行的 sig 集合（增量停滚：整屏 sig 均命中此集合则停止）。"""
    out: Set[str] = set()
    for o in old_sessions:
        s = o.get("sig")
        if s:
            out.add(str(s))
    return out


def resolve_anchor_sig(
    sync_meta: Optional[Dict[str, Any]],
    old_sessions: List[Dict[str, Any]],
) -> Optional[str]:
    """增量停滚锚点：优先 sync_meta.anchor_sig，否则回退到缓存首条 sig（兼容旧数据）。"""
    if isinstance(sync_meta, dict):
        raw = sync_meta.get("anchor_sig")
        if raw:
            return str(raw)
    if old_sessions:
        first = old_sessions[0].get("sig")
        if first:
            return str(first)
    return None


def find_old_session_index_by_sig(
    old_sessions: List[Dict[str, Any]], sig: Optional[str]
) -> Optional[int]:
    if not sig:
        return None
    for i, o in enumerate(old_sessions):
        if o.get("sig") == sig:
            return i
    return None


def assign_stable_ids(sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """为会话列表分配稳定 id（基于 display_name，重名加后缀）。"""
    used: Dict[str, int] = {}
    out: List[Dict[str, Any]] = []
    for row in sessions:
        r = dict(row)
        base = _slug_base(str(r.get("display_name") or ""))
        n = used.get(base, 0) + 1
        used[base] = n
        r["id"] = base if n == 1 else f"{base}__{n}"
        out.append(r)
    return out


def _norm_name(name: Optional[str]) -> str:
    return _norm(name or "")


def _tags_index(old_sessions: List[Dict[str, Any]]) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], Dict[str, List[str]]]:
    by_sig: Dict[str, List[str]] = {}
    by_id: Dict[str, List[str]] = {}
    by_display: Dict[str, List[str]] = {}
    for o in old_sessions:
        tags = o.get("tags") or []
        if not isinstance(tags, list):
            tags = []
        sig = o.get("sig")
        if sig:
            by_sig[str(sig)] = list(tags)
        oid = o.get("id")
        if oid:
            by_id[str(oid)] = list(tags)
        dn = _norm_name(o.get("display_name"))
        if dn and dn not in by_display:
            by_display[dn] = list(tags)
    return by_sig, by_id, by_display


def inherit_tags(entries: List[Dict[str, Any]], old_sessions: List[Dict[str, Any]]) -> None:
    """就地填充：按 sig 优先、其次 id、再按 display_name 继承旧标签（全量同步后预览常变）。"""
    by_sig, by_id, by_display = _tags_index(old_sessions)
    for e in entries:
        sig = e.get("sig")
        tid = e.get("id")
        dn = _norm_name(e.get("display_name"))
        if sig and str(sig) in by_sig:
            e["tags"] = list(by_sig[str(sig)])
        elif tid and str(tid) in by_id:
            e["tags"] = list(by_id[str(tid)])
        elif dn and dn in by_display:
            e["tags"] = list(by_display[dn])
        else:
            e.setdefault("tags", [])


def merge_incremental(
    head: List[Dict[str, Any]],
    matched: Optional[Dict[str, Any]],
    old_sessions: List[Dict[str, Any]],
    *,
    matched_old_index: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """命中缓存中任一行：head（新前缀）+ 当前 UI 命中行 + 缓存中该行之后的后缀。"""
    if matched is None:
        raise ValueError("merge_incremental requires matched when using anchor hit path")
    inherit_tags(head, old_sessions)
    m = dict(matched)
    inherit_tags([m], old_sessions)
    idx = (
        matched_old_index
        if matched_old_index is not None
        else find_old_session_index_by_sig(old_sessions, m.get("sig"))
    )
    if idx is None:
        return merge_partial_prepend(head + [m], old_sessions)
    tail = [dict(o) for o in old_sessions[idx + 1 :]]
    inherit_tags(tail, old_sessions)
    merged = head + [m] + tail
    return assign_stable_ids(sort_sessions_time_last(merged))


def merge_partial_prepend(
    head: List[Dict[str, Any]],
    old_sessions: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """未命中锚点：将 head 去重后前置到旧列表前（按 sig 跳过已在 head 出现的旧项）。"""
    inherit_tags(head, old_sessions)
    head_sigs = {h.get("sig") for h in head if h.get("sig")}
    tail = []
    for o in old_sessions:
        if o.get("sig") in head_sigs:
            continue
        tail.append(dict(o))
    inherit_tags(tail, old_sessions)
    return assign_stable_ids(sort_sessions_time_last(head + tail))


def merge_full_replace(
    new_sessions: List[Dict[str, Any]],
    old_sessions: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """全量：新列表顺序为准，继承标签。"""
    fresh = [dict(s) for s in new_sessions]
    inherit_tags(fresh, old_sessions)
    return assign_stable_ids(sort_sessions_time_last(fresh))


def merge_contacts_append(
    old_sessions: List[Dict[str, Any]],
    contact_names: List[str],
    *,
    source: str = "wxauto3",
) -> Tuple[List[Dict[str, Any]], int]:
    """
    将通讯录采集的 display_name 追加到目录末尾；已存在（规范化 display_name）则跳过。
    保持原 sessions 顺序，不重排。返回 (merged_sessions, appended_count)。
    """
    existing = {_norm_name(s.get("display_name")) for s in old_sessions}
    merged = [dict(s) for s in old_sessions]
    appended = 0
    for raw_name in contact_names:
        name = str(raw_name or "").strip()
        if not name:
            continue
        key = _norm_name(name)
        if not key or key in existing:
            continue
        existing.add(key)
        merged.append(
            {
                "display_name": name,
                "time": None,
                "preview": None,
                "ismute": False,
                "isnew": False,
                "new_count": 0,
                "tags": [],
                "raw": {"from_contacts_sync": True},
                "source": source,
                "sig": compute_session_sig(name, None, None),
            }
        )
        appended += 1
    return assign_stable_ids(merged), appended


def empty_catalog_dict() -> Dict[str, Any]:
    return {
        "version": 1,
        "updated_at": None,
        "sessions": [],
        "tag_registry": [],
        "sync_meta": {
            "last_full_sync_at": None,
            "last_incremental_at": None,
            "last_contacts_sync_at": None,
            "anchor_sig": None,
        },
    }


def parse_catalog_from_stats(stats: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = (stats or {}).get(CHAT_SESSION_CATALOG_KEY)
    if not isinstance(raw, dict):
        return empty_catalog_dict()
    base = empty_catalog_dict()
    base.update(
        {k: v for k, v in raw.items() if k in ("version", "updated_at", "sessions", "sync_meta", "tag_registry")}
    )
    if not isinstance(base.get("sessions"), list):
        base["sessions"] = []
    tr = base.get("tag_registry")
    if not isinstance(tr, list):
        base["tag_registry"] = []
    sm = base.get("sync_meta")
    if not isinstance(sm, dict):
        base["sync_meta"] = empty_catalog_dict()["sync_meta"]
    else:
        meta = empty_catalog_dict()["sync_meta"]
        meta.update(sm)
        base["sync_meta"] = meta
    return base


def catalog_sessions_as_dicts(catalog_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
    sessions = catalog_dict.get("sessions") or []
    if not isinstance(sessions, list):
        return []
    return [s for s in sessions if isinstance(s, dict)]


def remove_sessions_by_ids(
    sessions: List[Dict[str, Any]],
    ids_to_delete: Set[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """从目录中移除指定 id 的会话行，返回 (保留列表, 删除条数)。"""
    if not ids_to_delete:
        return list(sessions), 0
    kept: List[Dict[str, Any]] = []
    deleted = 0
    for s in sessions:
        sid = s.get("id")
        if sid is not None and str(sid) in ids_to_delete:
            deleted += 1
        else:
            kept.append(s)
    return kept, deleted


def merge_session_tags(
    existing: Optional[List[str]],
    add_tag: Optional[str],
    remove_tags: Optional[List[str]],
) -> List[str]:
    """从现有 tags 去掉 remove_tags，再追加 add_tag（若尚未存在）。"""
    tags = list(existing or [])
    for rt in remove_tags or []:
        t = str(rt).strip()
        if t and t in tags:
            tags.remove(t)
    if add_tag:
        t = str(add_tag).strip()
        if t and t not in tags:
            tags.append(t)
    return tags


def find_sessions_by_display_name(
    sessions: List[Dict[str, Any]], display_name: str
) -> List[Dict[str, Any]]:
    """按规范化 display_name 查找会话（可有多条同名）。"""
    target = _norm_name(display_name)
    if not target:
        return []
    return [s for s in sessions if _norm_name(s.get("display_name")) == target]


def upsert_friend_tags_in_catalog(
    cat_dict: Dict[str, Any],
    display_name: str,
    add_tag: Optional[str],
    remove_tags: Optional[List[str]],
    *,
    source: str = "wxauto3",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    在目录中按 display_name 更新或新建好友会话 tags，并合并 tag_registry。
    返回 (updated_catalog_dict, meta)；meta 含 matched、created、tags。
    """
    name = str(display_name or "").strip()
    if not name:
        raise ValueError("display_name 不能为空")

    out = dict(cat_dict)
    sessions = [dict(s) for s in catalog_sessions_as_dicts(out)]
    matches = find_sessions_by_display_name(sessions, name)
    created = False
    merged_tags: List[str]

    if matches:
        merged_tags = merge_session_tags(
            matches[0].get("tags"), add_tag, remove_tags
        )
        for s in sessions:
            if _norm_name(s.get("display_name")) == _norm_name(name):
                s["tags"] = list(merged_tags)
    else:
        merged_tags = merge_session_tags([], add_tag, remove_tags)
        sessions.append(
            {
                "display_name": name,
                "time": None,
                "preview": None,
                "ismute": False,
                "isnew": False,
                "new_count": 0,
                "tags": merged_tags,
                "raw": {},
                "source": source,
                "sig": compute_session_sig(name, None, None),
            }
        )
        created = True

    out["sessions"] = assign_stable_ids(sort_sessions_time_last(sessions))
    registry = list(out.get("tag_registry") or [])
    if not isinstance(registry, list):
        registry = []
    seen = {str(t).strip() for t in registry if str(t).strip()}
    for t in merged_tags:
        ts = str(t).strip()
        if ts and ts not in seen:
            registry.append(ts)
            seen.add(ts)
    out["tag_registry"] = registry
    out["updated_at"] = utc_iso_now()

    meta = {
        "matched": len(matches),
        "created": created,
        "tags": list(merged_tags),
    }
    return out, meta


def build_catalog_dict(
    sessions: List[Dict[str, Any]],
    *,
    sync_meta: Optional[Dict[str, Any]] = None,
    version: int = 1,
) -> Dict[str, Any]:
    meta = empty_catalog_dict()["sync_meta"]
    if isinstance(sync_meta, dict):
        meta.update(sync_meta)
    return {
        "version": version,
        "updated_at": utc_iso_now(),
        "sessions": sessions,
        "sync_meta": meta,
    }
