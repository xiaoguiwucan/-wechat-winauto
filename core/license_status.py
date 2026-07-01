#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
授权状态管理模块
提供线程安全的全局授权状态管理
"""

import hashlib
import threading
import logging
from typing import Optional, Callable, Tuple

logger = logging.getLogger(__name__)

# 全局授权状态
_server_license_valid: bool = True  # 默认为True，避免启动时阻止服务
_server_license_expires_at_iso: Optional[str] = None  # 新 SDK 返回的到期时间（ISO，与其它字段一致）
_cap_seed: int = 0
_cap_mask: int = 0
_lock = threading.Lock()  # 线程锁
_status_change_callbacks: list[Callable[[bool], None]] = []  # 状态变更回调列表

_CAPABILITY_SALT = "wxservice-cap-v1"


def _derive_capability_seeds(iso_timestamp: Optional[str]) -> Tuple[int, int]:
    """由到期时间（或默认盐）派生间接授权状态，保证 seed/mask 非零。"""
    material = (iso_timestamp or _CAPABILITY_SALT).strip() or _CAPABILITY_SALT
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    seed = int(digest[:8], 16) | 0x10000
    mask = int(digest[8:16], 16) | 0x10000
    return seed, mask


def _refresh_capability_seeds() -> None:
    """在授权有效时刷新间接状态；无效时清零。"""
    global _cap_seed, _cap_mask
    if _server_license_valid:
        _cap_seed, _cap_mask = _derive_capability_seeds(_server_license_expires_at_iso)
    else:
        _cap_seed = 0
        _cap_mask = 0


def get_capability_material() -> Tuple[int, int, bool]:
    """
    供 license_guard 读取间接授权材料（线程安全）。

    Returns:
        (seed, mask, server_license_valid)
    """
    with _lock:
        return _cap_seed, _cap_mask, _server_license_valid


def set_server_license_valid(valid: bool, reason: Optional[str] = None) -> None:
    """
    设置服务器授权状态
    
    Args:
        valid: 授权是否有效
        reason: 状态变更原因（用于日志）
    """
    global _server_license_valid, _server_license_expires_at_iso

    with _lock:
        old_value = _server_license_valid
        _server_license_valid = valid
        if not valid:
            _server_license_expires_at_iso = None
        _refresh_capability_seeds()

        if old_value != valid:
            status_text = "有效" if valid else "无效"
            if reason:
                logger.warning(f"[授权状态] 服务器授权状态变更为: {status_text}, 原因: {reason}")
            else:
                logger.warning(f"[授权状态] 服务器授权状态变更为: {status_text}")
            
            # 触发回调
            for callback in _status_change_callbacks:
                try:
                    callback(valid)
                except Exception as e:
                    logger.error(f"[授权状态] 状态变更回调执行失败: {e}")


def set_server_license_expiry(iso_timestamp: Optional[str]) -> None:
    """
    设置服务器授权返回的到期时间（通常为新 SDK 的 ISO 8601 字符串）。

    Args:
        iso_timestamp: 服务器/SDK 返回的 expires_at / license_expires_at，无效授权时可传 None 清空
    """
    global _server_license_expires_at_iso
    with _lock:
        _server_license_expires_at_iso = (iso_timestamp.strip() if iso_timestamp and iso_timestamp.strip() else None)
        if _server_license_valid:
            _refresh_capability_seeds()


def get_server_license_expiry() -> Optional[str]:
    """获取缓存的服务器授权到期时间（ISO 字符串），旧授权通道可能一直为 None。"""
    with _lock:
        return _server_license_expires_at_iso


def get_server_license_valid() -> bool:
    """
    获取服务器授权状态
    
    Returns:
        授权是否有效
    """
    with _lock:
        return _server_license_valid


def register_status_change_callback(callback: Callable[[bool], None]) -> None:
    """
    注册状态变更回调
    
    Args:
        callback: 回调函数，接收一个bool参数（新的授权状态）
    """
    with _lock:
        if callback not in _status_change_callbacks:
            _status_change_callbacks.append(callback)
            logger.debug(f"[授权状态] 注册状态变更回调: {callback.__name__ if hasattr(callback, '__name__') else 'anonymous'}")


def unregister_status_change_callback(callback: Callable[[bool], None]) -> None:
    """
    取消注册状态变更回调
    
    Args:
        callback: 要取消的回调函数
    """
    with _lock:
        if callback in _status_change_callbacks:
            _status_change_callbacks.remove(callback)
            logger.debug(f"[授权状态] 取消注册状态变更回调: {callback.__name__ if hasattr(callback, '__name__') else 'anonymous'}")


# 默认 valid=True 时初始化间接状态，避免探针在首次 set 之前全部失败
_refresh_capability_seeds()
