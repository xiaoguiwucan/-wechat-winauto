"""
车辆保险保单信息提取服务管理器
管理全局 VehicleInsurancePolicyService 实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.vehicle_insurance_policy_service import VehicleInsurancePolicyService
from database.base import SessionLocal
from config.logging import app_logger

_vehicle_insurance_policy_service: Optional[VehicleInsurancePolicyService] = None


def get_vehicle_insurance_policy_service() -> VehicleInsurancePolicyService:
    """获取全局 VehicleInsurancePolicyService 实例，第一次调用时自动初始化"""
    global _vehicle_insurance_policy_service
    if _vehicle_insurance_policy_service is None:
        app_logger.info("VehicleInsurancePolicyService 未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _vehicle_insurance_policy_service = VehicleInsurancePolicyService(db)
            app_logger.info("VehicleInsurancePolicyService 自动初始化成功")
        except Exception as e:
            import traceback
            app_logger.error(f"VehicleInsurancePolicyService 自动初始化失败: {e}")
            app_logger.error(f"VehicleInsurancePolicyService 初始化异常堆栈:\n{traceback.format_exc()}")
            db.close()
            raise RuntimeError(f"VehicleInsurancePolicyService 初始化失败: {e}") from e
    return _vehicle_insurance_policy_service


def initialize_vehicle_insurance_policy_service(db: Session) -> bool:
    """初始化全局 VehicleInsurancePolicyService 实例"""
    global _vehicle_insurance_policy_service
    try:
        app_logger.info("初始化 VehicleInsurancePolicyService...")
        _vehicle_insurance_policy_service = VehicleInsurancePolicyService(db)
        app_logger.info("VehicleInsurancePolicyService 初始化成功")
        return True
    except Exception as e:
        import traceback
        app_logger.error(f"VehicleInsurancePolicyService 初始化失败: {e}")
        app_logger.error(f"VehicleInsurancePolicyService 初始化异常堆栈:\n{traceback.format_exc()}")
        _vehicle_insurance_policy_service = None
        return False


def cleanup_vehicle_insurance_policy_service():
    """清理全局 VehicleInsurancePolicyService 实例"""
    global _vehicle_insurance_policy_service
    if _vehicle_insurance_policy_service is not None:
        try:
            app_logger.info("清理 VehicleInsurancePolicyService 资源...")
            if hasattr(_vehicle_insurance_policy_service, "db") and _vehicle_insurance_policy_service.db:
                _vehicle_insurance_policy_service.db.close()
            _vehicle_insurance_policy_service = None
            app_logger.info("VehicleInsurancePolicyService 资源清理完成")
        except Exception as e:
            app_logger.error(f"清理 VehicleInsurancePolicyService 资源失败: {e}")


def is_vehicle_insurance_policy_service_initialized() -> bool:
    """检查 VehicleInsurancePolicyService 是否已初始化"""
    return _vehicle_insurance_policy_service is not None
