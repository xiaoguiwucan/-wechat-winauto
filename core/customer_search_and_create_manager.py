"""
客户查重服务管理器
管理全局CustomerSearchAndCreateService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.customer_search_and_create_service import CustomerSearchAndCreateService
from database.base import SessionLocal
from config.logging import app_logger

# 全局CustomerSearchAndCreateService实例
_customer_search_and_create_service: Optional[CustomerSearchAndCreateService] = None


def get_customer_search_and_create_service() -> CustomerSearchAndCreateService:
    """获取全局CustomerSearchAndCreateService实例，第一次调用时自动初始化"""
    global _customer_search_and_create_service
    if _customer_search_and_create_service is None:
        # 第一次调用时自动初始化
        app_logger.info("CustomerSearchAndCreateService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _customer_search_and_create_service = CustomerSearchAndCreateService(db)
            app_logger.info("CustomerSearchAndCreateService自动初始化成功")
        except Exception as e:
            app_logger.error(f"CustomerSearchAndCreateService自动初始化失败: {e}")
            db.close()
            raise RuntimeError(f"CustomerSearchAndCreateService初始化失败: {e}")
    return _customer_search_and_create_service


def initialize_customer_search_and_create_service(db: Session) -> bool:
    """
    初始化全局CustomerSearchAndCreateService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _customer_search_and_create_service
    try:
        app_logger.info("初始化CustomerSearchAndCreateService...")
        
        # 创建服务实例
        _customer_search_and_create_service = CustomerSearchAndCreateService(db)
        
        app_logger.info("CustomerSearchAndCreateService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"CustomerSearchAndCreateService初始化失败: {e}")
        _customer_search_and_create_service = None
        return False


def cleanup_customer_search_and_create_service():
    """清理全局CustomerSearchAndCreateService实例"""
    global _customer_search_and_create_service
    if _customer_search_and_create_service is not None:
        try:
            app_logger.info("清理CustomerSearchAndCreateService资源...")
            # 关闭数据库会话
            if hasattr(_customer_search_and_create_service, 'db') and _customer_search_and_create_service.db:
                _customer_search_and_create_service.db.close()
            _customer_search_and_create_service = None
            app_logger.info("CustomerSearchAndCreateService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理CustomerSearchAndCreateService资源失败: {e}")


def is_customer_search_and_create_service_initialized() -> bool:
    """检查CustomerSearchAndCreateService是否已初始化"""
    return _customer_search_and_create_service is not None

