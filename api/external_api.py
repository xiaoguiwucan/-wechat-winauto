"""
外部API配置管理API
"""
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from core.dependencies import get_db, get_current_user
from schemas.external_api import (
    ExternalApiConfigCreate,
    ExternalApiConfigUpdate,
    ExternalApiConfigResponse,
    TestApiRequest,
    TestApiResponse
)
from services.external_api_config_service import ExternalApiConfigService
from services.external_api_service import ExternalApiService
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)

router = APIRouter()


def get_external_api_service(db: Session) -> ExternalApiConfigService:
    """获取外部API配置服务"""
    return ExternalApiConfigService(db)


def get_external_api_fetch_service(db: Session) -> ExternalApiService:
    """获取外部API服务"""
    return ExternalApiService(db)


@router.post("/configs", response_model=dict)
async def create_external_api_config(
    config_data: ExternalApiConfigCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """创建外部API配置"""
    service = get_external_api_service(db)
    result = service.create_config(config_data.dict())
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/configs", response_model=dict)
async def get_external_api_configs(
    skip: int = Query(0, ge=0, description="跳过数量"),
    limit: int = Query(20, ge=1, le=100, description="限制数量"),
    enabled: Optional[bool] = Query(None, description="是否启用"),
    status: Optional[str] = Query(None, description="状态"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取外部API配置列表"""
    service = get_external_api_service(db)
    
    filters = {}
    if enabled is not None:
        filters["enabled"] = enabled
    if status:
        filters["status"] = status
    
    result = service.get_configs(skip=skip, limit=limit, filters=filters)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/configs/{config_id}", response_model=dict)
async def get_external_api_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取单个外部API配置"""
    service = get_external_api_service(db)
    config = service.get_config(config_id)
    
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    
    return success_response(data=config.to_dict(), message="获取配置成功")


@router.put("/configs/{config_id}", response_model=dict)
async def update_external_api_config(
    config_id: int,
    config_data: ExternalApiConfigUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """更新外部API配置"""
    service = get_external_api_service(db)
    
    # 只传递非None的字段
    update_data = {k: v for k, v in config_data.dict().items() if v is not None}
    
    result = service.update_config(config_id, update_data)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.delete("/configs/{config_id}", response_model=dict)
async def delete_external_api_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """删除外部API配置"""
    service = get_external_api_service(db)
    result = service.delete_config(config_id)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/configs/{config_id}/test", response_model=dict)
async def test_external_api(
    config_id: int,
    test_data: Optional[TestApiRequest] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """测试外部API连接"""
    config_service = get_external_api_service(db)
    api_service = get_external_api_fetch_service(db)
    
    config = config_service.get_config(config_id)
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    
    # 如果提供了测试参数，使用测试参数；否则使用配置中的参数
    merchant_id = test_data.merchant_id if test_data and test_data.merchant_id else config.merchant_id
    secret_key = test_data.secret_key if test_data and test_data.secret_key else config.secret_key
    api_url = test_data.api_url if test_data and test_data.api_url else config.api_url
    
    try:
        # 生成时间戳和签名
        import time
        import hashlib
        timestamp = int(time.time())
        sign_string = f"{merchant_id}{secret_key}{timestamp}"
        sign = hashlib.md5(sign_string.encode()).hexdigest()
        
        # 发送测试请求
        import requests
        data = {
            'id': merchant_id,
            'time': str(timestamp),
            'sign': sign
        }
        
        response = requests.post(api_url, data=data, timeout=30)
        
        if response.status_code != 200:
            return success_response(
                data={
                    "success": False,
                    "message": f"HTTP错误: {response.status_code}",
                    "error": response.text
                },
                message="测试失败"
            )
        
        result = response.json()
        
        if result.get('code') != 0:
            return success_response(
                data={
                    "success": False,
                    "message": f"API返回错误: {result.get('message', '')}",
                    "error": f"code={result.get('code')}"
                },
                message="测试失败"
            )
        
        messages = result.get('data', [])
        
        return success_response(
            data={
                "success": True,
                "message": f"成功获取 {len(messages)} 条消息",
                "data": messages
            },
            message="测试成功"
        )
        
    except Exception as e:
        logger.error(f"测试外部API失败: {str(e)}", exc_info=True)
        return success_response(
            data={
                "success": False,
                "message": "测试失败",
                "error": str(e)
            },
            message="测试失败"
        )


@router.post("/configs/{config_id}/execute", response_model=dict)
async def execute_external_api_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """立即执行外部API配置"""
    service = get_external_api_service(db)
    result = service.check_and_execute(config_id)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result

