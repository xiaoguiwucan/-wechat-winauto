"""
调度管理器 - 全局调度服务管理
"""
import logging
from typing import Optional
from services.schedule_manage_service import ScheduleManageService

logger = logging.getLogger(__name__)

# 全局调度管理服务实例
_schedule_manage_service: Optional[ScheduleManageService] = None


def set_schedule_manager(service: ScheduleManageService):
    """设置全局调度管理服务实例"""
    global _schedule_manage_service
    _schedule_manage_service = service
    logger.info("全局调度管理服务实例已设置")


def get_schedule_manager() -> Optional[ScheduleManageService]:
    """获取全局调度管理服务实例"""
    return _schedule_manage_service


def is_schedule_manager_initialized() -> bool:
    """检查调度管理服务是否已初始化"""
    return _schedule_manage_service is not None and _schedule_manage_service._initialized
