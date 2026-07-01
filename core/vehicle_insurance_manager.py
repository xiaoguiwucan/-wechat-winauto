"""
车辆保险信息收集服务管理器
管理全局 VehicleInsuranceService 实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.vehicle_insurance_service import VehicleInsuranceService
from database.base import SessionLocal
from config.logging import app_logger

_vehicle_insurance_service: Optional[VehicleInsuranceService] = None


def get_vehicle_insurance_service() -> VehicleInsuranceService:
    """获取全局 VehicleInsuranceService 实例，第一次调用时自动初始化"""
    global _vehicle_insurance_service
    if _vehicle_insurance_service is None:
        app_logger.info("VehicleInsuranceService 未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _vehicle_insurance_service = VehicleInsuranceService(db)
            app_logger.info("VehicleInsuranceService 自动初始化成功")
        except Exception as e:
            import traceback
            app_logger.error(f"VehicleInsuranceService 自动初始化失败: {e}")
            app_logger.error(f"VehicleInsuranceService 初始化异常堆栈:\n{traceback.format_exc()}")
            db.close()
            raise RuntimeError(f"VehicleInsuranceService 初始化失败: {e}") from e
    return _vehicle_insurance_service


def initialize_vehicle_insurance_service(db: Session) -> bool:
    """初始化全局 VehicleInsuranceService 实例"""
    global _vehicle_insurance_service
    try:
        app_logger.info("初始化 VehicleInsuranceService...")
        _vehicle_insurance_service = VehicleInsuranceService(db)
        app_logger.info("VehicleInsuranceService 初始化成功")
        return True
    except Exception as e:
        import traceback
        app_logger.error(f"VehicleInsuranceService 初始化失败: {e}")
        app_logger.error(f"VehicleInsuranceService 初始化异常堆栈:\n{traceback.format_exc()}")
        _vehicle_insurance_service = None
        return False


def cleanup_vehicle_insurance_service():
    """清理全局 VehicleInsuranceService 实例"""
    global _vehicle_insurance_service
    if _vehicle_insurance_service is not None:
        try:
            app_logger.info("清理 VehicleInsuranceService 资源...")
            if hasattr(_vehicle_insurance_service, "db") and _vehicle_insurance_service.db:
                _vehicle_insurance_service.db.close()
            _vehicle_insurance_service = None
            app_logger.info("VehicleInsuranceService 资源清理完成")
        except Exception as e:
            app_logger.error(f"清理 VehicleInsuranceService 资源失败: {e}")


def is_vehicle_insurance_service_initialized() -> bool:
    """检查 VehicleInsuranceService 是否已初始化"""
    return _vehicle_insurance_service is not None
