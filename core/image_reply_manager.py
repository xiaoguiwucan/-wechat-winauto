"""
图片回复服务管理器
管理全局ImageReplyService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.image_reply_service import ImageReplyService
from database.base import SessionLocal
from config.logging import app_logger

# 全局ImageReplyService实例
_image_reply_service: Optional[ImageReplyService] = None


def get_image_reply_service() -> ImageReplyService:
    """获取全局ImageReplyService实例，第一次调用时自动初始化"""
    global _image_reply_service
    if _image_reply_service is None:
        # 第一次调用时自动初始化
        app_logger.info("ImageReplyService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _image_reply_service = ImageReplyService(db)
            app_logger.info("ImageReplyService自动初始化成功")
        except Exception as e:
            app_logger.error(f"ImageReplyService自动初始化失败: {e}")
            db.close()
            raise RuntimeError(f"ImageReplyService初始化失败: {e}")
    return _image_reply_service


def initialize_image_reply_service(db: Session) -> bool:
    """
    初始化全局ImageReplyService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _image_reply_service
    try:
        app_logger.info("初始化ImageReplyService...")
        
        # 创建服务实例
        _image_reply_service = ImageReplyService(db)
        
        app_logger.info("ImageReplyService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"ImageReplyService初始化失败: {e}")
        _image_reply_service = None
        return False


def cleanup_image_reply_service():
    """清理全局ImageReplyService实例"""
    global _image_reply_service
    if _image_reply_service is not None:
        try:
            app_logger.info("清理ImageReplyService资源...")
            # 停止服务
            _image_reply_service.stop()
            # 关闭数据库会话
            if hasattr(_image_reply_service, 'db') and _image_reply_service.db:
                _image_reply_service.db.close()
            _image_reply_service = None
            app_logger.info("ImageReplyService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理ImageReplyService资源失败: {e}")


def is_image_reply_service_initialized() -> bool:
    """检查ImageReplyService是否已初始化"""
    return _image_reply_service is not None

