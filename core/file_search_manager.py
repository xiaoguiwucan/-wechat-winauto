"""
文件查询服务管理器
管理全局FileSearchService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.plugins.file_search_service import FileSearchService
from database.base import SessionLocal
from config.logging import app_logger

# 全局FileSearchService实例
_file_search_service: Optional[FileSearchService] = None


def get_file_search_service() -> FileSearchService:
    """获取全局FileSearchService实例，第一次调用时自动初始化"""
    global _file_search_service
    if _file_search_service is None:
        # 第一次调用时自动初始化
        app_logger.info("FileSearchService未初始化，正在自动初始化...")
        db = SessionLocal()
        try:
            _file_search_service = FileSearchService(db)
            app_logger.info("FileSearchService自动初始化成功")
        except Exception as e:
            app_logger.error(f"FileSearchService自动初始化失败: {e}")
            db.close()
            raise RuntimeError(f"FileSearchService初始化失败: {e}")
    return _file_search_service


def initialize_file_search_service(db: Session) -> bool:
    """
    初始化全局FileSearchService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _file_search_service
    try:
        app_logger.info("初始化FileSearchService...")
        
        # 创建服务实例
        _file_search_service = FileSearchService(db)
        
        app_logger.info("FileSearchService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"FileSearchService初始化失败: {e}")
        _file_search_service = None
        return False


def cleanup_file_search_service():
    """清理全局FileSearchService实例"""
    global _file_search_service
    if _file_search_service is not None:
        try:
            app_logger.info("清理FileSearchService资源...")
            # 关闭数据库会话
            if hasattr(_file_search_service, 'db') and _file_search_service.db:
                _file_search_service.db.close()
            _file_search_service = None
            app_logger.info("FileSearchService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理FileSearchService资源失败: {e}")


def is_file_search_service_initialized() -> bool:
    """检查FileSearchService是否已初始化"""
    return _file_search_service is not None

