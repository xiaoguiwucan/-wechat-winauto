"""
卡密充值服务管理器
管理全局CardRechargeService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.card_recharge_service import CardRechargeService
from database.base import SessionLocal
from config.logging import app_logger

# 全局CardRechargeService实例
_card_recharge_service: Optional[CardRechargeService] = None


def get_card_recharge_service() -> CardRechargeService:
    """获取全局CardRechargeService实例，第一次调用时自动初始化"""
    global _card_recharge_service
    if _card_recharge_service is None:
        # 第一次调用时自动初始化
        app_logger.info("CardRechargeService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _card_recharge_service = CardRechargeService(db)
            app_logger.info("CardRechargeService自动初始化成功")
        except Exception as e:
            app_logger.error(f"CardRechargeService自动初始化失败: {e}")
            db.close()
            raise RuntimeError(f"CardRechargeService初始化失败: {e}")
    return _card_recharge_service


def initialize_card_recharge_service(db: Session) -> bool:
    """
    初始化全局CardRechargeService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _card_recharge_service
    try:
        app_logger.info("初始化CardRechargeService...")
        
        # 创建服务实例
        _card_recharge_service = CardRechargeService(db)
        
        app_logger.info("CardRechargeService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"CardRechargeService初始化失败: {e}")
        _card_recharge_service = None
        return False


def cleanup_card_recharge_service():
    """清理全局CardRechargeService实例"""
    global _card_recharge_service
    if _card_recharge_service is not None:
        try:
            app_logger.info("清理CardRechargeService资源...")
            # 关闭数据库会话
            if hasattr(_card_recharge_service, 'db') and _card_recharge_service.db:
                _card_recharge_service.db.close()
            _card_recharge_service = None
            app_logger.info("CardRechargeService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理CardRechargeService资源失败: {e}")


def is_card_recharge_service_initialized() -> bool:
    """检查CardRechargeService是否已初始化"""
    return _card_recharge_service is not None

