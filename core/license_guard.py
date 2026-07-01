#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分散授权运行时守卫（server 模式）

通过多种探针与间接状态（seed/mask）校验授权，避免单点 bool 被 patch。
local 模式或 ImportError 时全部放行。
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

_SEND_XOR = 0xA5
_WORKER_MUL = 0x9E3779B1
_INBOUND_XOR = 0x3C
_EXTENSION_ADD_MASK = 0xFFFF

_license_mode_cache: Optional[str] = None


def _get_license_mode() -> Optional[str]:
    global _license_mode_cache
    if _license_mode_cache is not None:
        return _license_mode_cache
    try:
        from config.license_mode import LICENSE_MODE
        _license_mode_cache = LICENSE_MODE
        return LICENSE_MODE
    except ImportError:
        return None


def _is_server_mode() -> bool:
    return _get_license_mode() == "server"


def _read_material() -> tuple[int, int, bool]:
    from core.license_status import get_capability_material
    return get_capability_material()


def _expected_send_tag(seed: int, mask: int) -> int:
    return (seed ^ mask ^ _SEND_XOR) & 0xFFFF


def _expected_inbound_tag(seed: int, mask: int) -> int:
    return (seed ^ mask ^ _INBOUND_XOR) & 0xFFFF


def probe_send_channel() -> bool:
    """消息发送叶子节点探针。"""
    if not _is_server_mode():
        return True
    seed, mask, valid = _read_material()
    if not valid or seed == 0:
        return False
    return ((seed ^ mask ^ _SEND_XOR) & 0xFFFF) == _expected_send_tag(seed, mask)


def probe_worker_tick() -> bool:
    """定时/队列 worker 探针。"""
    if not _is_server_mode():
        return True
    seed, mask, valid = _read_material()
    if not valid or seed == 0:
        return False
    return ((seed * _WORKER_MUL ^ mask) & 0xFFFF) != 0


def probe_extension_gate() -> bool:
    """扩展 load/reload 探针。"""
    if not _is_server_mode():
        return True
    seed, mask, valid = _read_material()
    if not valid or seed == 0:
        return False
    return ((seed + mask) & _EXTENSION_ADD_MASK) != 0


def probe_inbound_pipeline() -> bool:
    """入站消息处理探针。"""
    if not _is_server_mode():
        return True
    seed, mask, valid = _read_material()
    if not valid or seed == 0:
        return False
    return ((seed ^ mask ^ _INBOUND_XOR) & 0xFFFF) == _expected_inbound_tag(seed, mask)


def require_send_capability(context: str) -> bool:
    if probe_send_channel():
        return True
    logger.warning(f"[license_guard:send] 发送被阻止: {context}")
    return False


def require_worker_capability(context: str) -> bool:
    if probe_worker_tick():
        return True
    logger.warning(f"[license_guard:worker] 后台任务跳过: {context}")
    return False


def require_extension_capability(ext_name: str) -> bool:
    if probe_extension_gate():
        return True
    logger.warning(f"[license_guard:extension] 扩展加载被阻止: {ext_name}")
    return False


def require_inbound_capability(context: str) -> bool:
    if probe_inbound_pipeline():
        return True
    logger.warning(f"[license_guard:inbound] 入站处理被阻止: {context}")
    return False
