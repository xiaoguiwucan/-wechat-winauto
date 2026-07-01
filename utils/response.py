"""
统一响应格式
"""
from typing import Any, Optional
from datetime import datetime
from pydantic import BaseModel
import logging

# 获取logger
logger = logging.getLogger(__name__)


class ApiResponse(BaseModel):
    """API统一响应格式"""
    code: int = 200
    message: str = "success"
    data: Optional[Any] = None
    timestamp: str = datetime.now().isoformat()


class PaginationResponse(BaseModel):
    """分页响应格式"""
    items: list = []
    total: int = 0
    page: int = 1
    pageSize: int = 10


def success_response(data: Any = None, message: str = "success") -> dict:
    """成功响应"""
    return ApiResponse(
        code=200,
        message=message,
        data=data
    ).dict()


def error_response(code: int = 400, message: str = "error", data: Any = None) -> dict:
    """错误响应"""
    return ApiResponse(
        code=code,
        message=message,
        data=data
    ).dict()


def pagination_response(
    list_data: list, 
    total: int, 
    page: int = 1, 
    page_size: int = 10
) -> dict:
    """分页响应"""
    logger.debug(f"构建分页响应 - 数据条数: {len(list_data)}, 总数: {total}, 页码: {page}, 页大小: {page_size}")
    
    try:
        response = success_response(
            data=PaginationResponse(
                items=list_data,
                total=total,
                page=page,
                pageSize=page_size
            ).dict()
        )
        logger.debug(f"分页响应构建成功 - 响应数据大小: {len(str(response))} 字符")
        return response
    except Exception as e:
        logger.error(f"构建分页响应失败: {e}")
        raise