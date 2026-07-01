"""与服务器响应一致的类型定义，便于调用方使用。"""

from typing import Any, List, Optional, TypedDict


class LicenseSummary(TypedDict, total=False):
    """激活响应中的 license 摘要。"""

    user_id: int
    features: int
    expires_at: Optional[str]
    max_devices: int
    current_devices: int


class ActivateResult(TypedDict):
    """activate() 返回的解析结果。"""

    status: str
    session_token: str
    license: LicenseSummary
    heartbeat_interval: int
    grace_period: int


class HeartbeatResult(TypedDict):
    """heartbeat() 返回的解析结果。"""

    status: str
    next_heartbeat: int
    server_time: str
    license_expires_at: Optional[str]
    force_update: Optional[bool]
    min_app_version: Optional[str]


class DeactivateResult(TypedDict):
    """deactivate() 返回的解析结果。"""

    status: str
    remaining_devices: int


class DeviceItem(TypedDict, total=False):
    """设备列表中的单条。"""

    machine_name: Optional[str]
    os_info: Optional[str]
    activated_at: Optional[str]
    last_heartbeat: Optional[str]
    is_online: bool


class DevicesResult(TypedDict):
    """list_devices() 返回的解析结果。"""

    devices: List[DeviceItem]


# 兼容：方法也可直接返回 dict
def as_activate_result(data: dict) -> ActivateResult:
    return data  # type: ignore[return-value]


def as_heartbeat_result(data: dict) -> HeartbeatResult:
    return data  # type: ignore[return-value]


def as_deactivate_result(data: dict) -> DeactivateResult:
    return data  # type: ignore[return-value]


def as_devices_result(data: dict) -> DevicesResult:
    return data  # type: ignore[return-value]
