"""
打卡签到服务管理器
管理全局CheckInService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.checkin_service import CheckInService
from database.base import SessionLocal
from config.logging import app_logger

# 全局CheckInService实例
_checkin_service: Optional[CheckInService] = None


def get_checkin_service() -> CheckInService:
    """获取全局CheckInService实例，第一次调用时自动初始化"""
    global _checkin_service
    if _checkin_service is None:
        # 第一次调用时自动初始化
        app_logger.info("CheckInService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _checkin_service = CheckInService(db)
            app_logger.info("CheckInService自动初始化成功")
        except Exception as e:
            import traceback
            error_traceback = traceback.format_exc()
            app_logger.error(f"CheckInService自动初始化失败: {e}")
            app_logger.error(f"CheckInService初始化异常堆栈:\n{error_traceback}")
            db.close()
            raise RuntimeError(f"CheckInService初始化失败: {e}") from e
    return _checkin_service


def initialize_checkin_service(db: Session) -> bool:
    """
    初始化全局CheckInService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _checkin_service
    try:
        app_logger.info("初始化CheckInService...")
        
        # 创建服务实例
        _checkin_service = CheckInService(db)
        
        app_logger.info("CheckInService初始化成功")
        return True
        
    except Exception as e:
        import traceback
        error_traceback = traceback.format_exc()
        app_logger.error(f"CheckInService初始化失败: {e}")
        app_logger.error(f"CheckInService初始化异常堆栈:\n{error_traceback}")
        _checkin_service = None
        return False


def cleanup_checkin_service():
    """清理全局CheckInService实例"""
    global _checkin_service
    if _checkin_service is not None:
        try:
            app_logger.info("清理CheckInService资源...")
            # 关闭数据库会话
            if hasattr(_checkin_service, 'db') and _checkin_service.db:
                _checkin_service.db.close()
            _checkin_service = None
            app_logger.info("CheckInService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理CheckInService资源失败: {e}")


def is_checkin_service_initialized() -> bool:
    """检查CheckInService是否已初始化"""
    return _checkin_service is not None

