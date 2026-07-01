"""
充电服务管理器
管理全局EChargeService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.echarge_service import EChargeService
from database.base import SessionLocal
from config.logging import app_logger

# 全局EChargeService实例
_echarge_service: Optional[EChargeService] = None


def get_echarge_service() -> EChargeService:
    """获取全局EChargeService实例，第一次调用时自动初始化"""
    global _echarge_service
    if _echarge_service is None:
        # 第一次调用时自动初始化
        app_logger.info("EChargeService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _echarge_service = EChargeService(db)
            app_logger.info("EChargeService自动初始化成功")
        except Exception as e:
            app_logger.error(f"EChargeService自动初始化失败: {e}")
            db.close()
            raise RuntimeError(f"EChargeService初始化失败: {e}")
    return _echarge_service


def initialize_echarge_service(db: Session) -> bool:
    """
    初始化全局EChargeService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _echarge_service
    try:
        app_logger.info("初始化EChargeService...")
        
        # 创建服务实例
        _echarge_service = EChargeService(db)
        
        app_logger.info("EChargeService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"EChargeService初始化失败: {e}")
        _echarge_service = None
        return False


def cleanup_echarge_service():
    """清理全局EChargeService实例"""
    global _echarge_service
    if _echarge_service is not None:
        try:
            app_logger.info("清理EChargeService资源...")
            # 关闭数据库会话
            if hasattr(_echarge_service, 'db') and _echarge_service.db:
                _echarge_service.db.close()
            _echarge_service = None
            app_logger.info("EChargeService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理EChargeService资源失败: {e}")


def is_echarge_service_initialized() -> bool:
    """检查EChargeService是否已初始化"""
    return _echarge_service is not None

