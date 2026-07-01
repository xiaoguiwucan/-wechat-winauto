"""
微信服务管理器
管理全局WeChatService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.wechat_service import WeChatService
from config.logging import app_logger

# 全局WeChatService实例
_wechat_service: Optional[WeChatService] = None


def get_wechat_service() -> WeChatService:
    """获取全局WeChatService实例"""
    global _wechat_service
    if _wechat_service is None:
        raise RuntimeError("WeChatService尚未初始化")
    return _wechat_service


def initialize_wechat_service(db: Session) -> bool:
    """初始化全局WeChatService实例"""
    global _wechat_service
    try:
        app_logger.info("初始化WeChatService...")
        _wechat_service = WeChatService(db)
        
        # 初始化微信服务
        success = _wechat_service.initialize_wechat()
        if success:
            app_logger.info("WeChatService初始化成功")
        else:
            app_logger.warning("WeChatService初始化失败，但应用将继续启动")
        
        return success
    except Exception as e:
        app_logger.error(f"WeChatService初始化失败: {e}")
        _wechat_service = None
        return False


def cleanup_wechat_service():
    """清理全局WeChatService实例"""
    global _wechat_service
    if _wechat_service is not None:
        try:
            app_logger.info("清理WeChatService资源...")
            _wechat_service.disconnect_wechat()
            if hasattr(_wechat_service, 'db') and _wechat_service.db:
                _wechat_service.db.close()
            _wechat_service = None
            app_logger.info("WeChatService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理WeChatService资源失败: {e}")


def is_wechat_service_initialized() -> bool:
    """检查WeChatService是否已初始化"""
    return _wechat_service is not None 