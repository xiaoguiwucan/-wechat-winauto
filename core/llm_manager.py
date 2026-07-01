"""
LLM服务管理器
管理全局LLMService实例，避免重复初始化
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.llm_service import LLMService
from config.logging import api_logger

# 全局LLMService实例
_llm_service: Optional[LLMService] = None


def get_llm_service() -> LLMService:
    """获取全局LLMService实例"""
    global _llm_service
    if _llm_service is None:
        raise RuntimeError("LLMService尚未初始化")
    return _llm_service


def initialize_llm_service(db: Session) -> bool:
    """初始化全局LLMService实例"""
    global _llm_service
    try:
        if _llm_service is not None:
            api_logger.debug("LLMService已经初始化，跳过重复初始化")
            return True
            
        api_logger.info("初始化全局LLMService...")
        _llm_service = LLMService(db)
        api_logger.info("全局LLMService初始化成功")
        return True
    except Exception as e:
        api_logger.error(f"LLMService初始化失败: {e}")
        _llm_service = None
        return False


def refresh_llm_service(db: Session) -> bool:
    """刷新全局LLMService实例"""
    global _llm_service
    try:
        api_logger.info("刷新全局LLMService...")
        if _llm_service is not None:
            # 清理现有实例
            _llm_service.refresh_clients()
        else:
            # 重新创建实例
            _llm_service = LLMService(db)
        api_logger.info("全局LLMService刷新成功")
        return True
    except Exception as e:
        api_logger.error(f"LLMService刷新失败: {e}")
        return False


def cleanup_llm_service():
    """清理全局LLMService实例"""
    global _llm_service
    if _llm_service is not None:
        try:
            api_logger.info("清理LLMService资源...")
            # 这里可以添加清理逻辑，比如关闭客户端连接
            _llm_service = None
            api_logger.info("LLMService资源清理完成")
        except Exception as e:
            api_logger.error(f"清理LLMService资源失败: {e}")


def is_llm_service_initialized() -> bool:
    """检查LLMService是否已初始化"""
    return _llm_service is not None
