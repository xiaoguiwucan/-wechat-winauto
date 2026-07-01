"""
车子商品信息查询服务管理器
管理全局 VehicleProductService 实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.vehicle_product_service import VehicleProductService
from database.base import SessionLocal
from config.logging import app_logger

# 全局 VehicleProductService 实例
_vehicle_product_service: Optional[VehicleProductService] = None


def get_vehicle_product_service() -> VehicleProductService:
    """获取全局 VehicleProductService 实例，第一次调用时自动初始化"""
    global _vehicle_product_service
    if _vehicle_product_service is None:
        app_logger.info(
            "VehicleProductService 未初始化，正在自动初始化..."
        )
        db = SessionLocal()
        try:
            _vehicle_product_service = VehicleProductService(db)
            app_logger.info("VehicleProductService 自动初始化成功")
        except Exception as e:
            import traceback

            error_traceback = traceback.format_exc()
            app_logger.error(f"VehicleProductService 自动初始化失败: {e}")
            app_logger.error(
                f"VehicleProductService 初始化异常堆栈:\n{error_traceback}"
            )
            db.close()
            raise RuntimeError(
                f"VehicleProductService 初始化失败: {e}"
            ) from e
    return _vehicle_product_service


def initialize_vehicle_product_service(db: Session) -> bool:
    """
    初始化全局 VehicleProductService 实例

    Args:
        db: 数据库会话

    Returns:
        是否初始化成功
    """
    global _vehicle_product_service
    try:
        app_logger.info("初始化 VehicleProductService...")
        _vehicle_product_service = VehicleProductService(db)
        app_logger.info("VehicleProductService 初始化成功")
        return True
    except Exception as e:
        import traceback

        error_traceback = traceback.format_exc()
        app_logger.error(f"VehicleProductService 初始化失败: {e}")
        app_logger.error(
            f"VehicleProductService 初始化异常堆栈:\n{error_traceback}"
        )
        _vehicle_product_service = None
        return False


def cleanup_vehicle_product_service():
    """清理全局 VehicleProductService 实例"""
    global _vehicle_product_service
    if _vehicle_product_service is not None:
        try:
            app_logger.info("清理 VehicleProductService 资源...")
            if hasattr(_vehicle_product_service, "db") and _vehicle_product_service.db:
                _vehicle_product_service.db.close()
            _vehicle_product_service = None
            app_logger.info("VehicleProductService 资源清理完成")
        except Exception as e:
            app_logger.error(f"清理 VehicleProductService 资源失败: {e}")


def is_vehicle_product_service_initialized() -> bool:
    """检查 VehicleProductService 是否已初始化"""
    return _vehicle_product_service is not None
