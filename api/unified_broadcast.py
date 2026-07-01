"""
统一群发API接口
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional, List

from core.dependencies import get_db, get_current_user
from services.unified_broadcast_service import UnifiedBroadcastService
from core.schedule_manager import get_schedule_manager


def get_broadcast_service(db: Session) -> UnifiedBroadcastService:
    """获取带有调度管理器的广播服务实例"""
    schedule_manager = get_schedule_manager()
    return UnifiedBroadcastService(db, schedule_manager=schedule_manager)


from schemas.wechat import (
    BroadcastConfigCreate,
    BroadcastConfigUpdate
)
from schemas.broadcast_schedule import (
    SendNowRequest,
    BroadcastOffsetBatchCreate,
    BroadcastBatchPlanUpdate,
    BroadcastConfigBatchDelete,
)
from utils.response import success_response

router = APIRouter()


@router.post("/configs", response_model=dict)
async def create_broadcast_config(
    config_data: BroadcastConfigCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """创建群发配置"""
    service = get_broadcast_service(db)
    result = service.create_config(config_data)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/configs/batch-offset", response_model=dict)
async def create_broadcast_offset_batch(
    body: BroadcastOffsetBatchCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """按起始日与第N天偏移创建多条 once 配置（同一 batch_plan_id）。"""
    service = get_broadcast_service(db)
    result = service.create_offset_batch_plan(body)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.get("/configs/by-batch/{batch_plan_id}", response_model=dict)
async def get_broadcast_configs_by_batch(
    batch_plan_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """按 batch_plan_id 获取同批全部子配置。"""
    service = get_broadcast_service(db)
    result = service.get_configs_by_batch_plan_id(batch_plan_id)
    if result.get("code") != 200:
        raise HTTPException(status_code=404, detail=result.get("message"))
    return result


@router.put("/configs/batch/{batch_plan_id}", response_model=dict)
async def update_broadcast_batch_plan(
    batch_plan_id: str,
    body: BroadcastBatchPlanUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """批量更新同批子配置（人群、发送时刻、启停、日期平移）。"""
    service = get_broadcast_service(db)
    result = service.update_batch_plan(batch_plan_id, body)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.delete("/configs/batch/{batch_plan_id}", response_model=dict)
async def delete_broadcast_batch_plan(
    batch_plan_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """删除同批全部子配置及关联队列项。"""
    service = get_broadcast_service(db)
    result = service.delete_batch_plan(batch_plan_id)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.get("/configs", response_model=dict)
async def get_broadcast_configs(
    skip: int = Query(0, ge=0, description="跳过数量"),
    limit: int = Query(20, ge=1, le=100, description="限制数量"),
    config_id: Optional[int] = Query(None, description="微信配置ID"),
    enabled: Optional[bool] = Query(None, description="是否启用"),
    status: Optional[str] = Query(None, description="状态"),
    schedule_type: Optional[str] = Query(None, description="定时类型"),
    batch_plan_id: Optional[str] = Query(None, description="批次UUID，筛选同批子配置"),
    name: Optional[str] = Query(None, description="配置名称模糊匹配"),
    group_name: Optional[str] = Query(
        None, description="目标群组名子串，匹配任一群组名（模糊）"
    ),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取群发配置列表"""
    service = get_broadcast_service(db)
    
    filters = {}
    if config_id is not None:
        filters["config_id"] = config_id
    if enabled is not None:
        filters["enabled"] = enabled
    if status:
        filters["status"] = status
    if schedule_type:
        filters["schedule_type"] = schedule_type
    if batch_plan_id:
        filters["batch_plan_id"] = batch_plan_id
    if name:
        filters["name"] = name
    if group_name:
        filters["group_name"] = group_name

    result = service.get_configs(skip=skip, limit=limit, filters=filters)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/configs/{config_id}", response_model=dict)
async def get_broadcast_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取单个群发配置"""
    service = get_broadcast_service(db)
    config = service.get_config(config_id)
    
    if not config:
        raise HTTPException(status_code=404, detail="群发配置不存在")
    
    return success_response(data=config.to_dict(), message="获取群发配置成功")


@router.put("/configs/{config_id}", response_model=dict)
async def update_broadcast_config(
    config_id: int,
    update_data: BroadcastConfigUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """更新群发配置"""
    service = get_broadcast_service(db)
    result = service.update_config(config_id, update_data)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.delete("/configs/{config_id}", response_model=dict)
async def delete_broadcast_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """删除群发配置"""
    service = get_broadcast_service(db)
    result = service.delete_config(config_id)

    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))

    return result


@router.post("/configs/batch-delete", response_model=dict)
async def batch_delete_broadcast_configs(
    payload: BroadcastConfigBatchDelete,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """批量删除群发配置"""
    service = get_broadcast_service(db)
    result = service.delete_configs(payload.config_ids)

    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))

    return result


@router.post("/configs/{config_id}/add-to-queue", response_model=dict)
async def add_config_to_queue(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """将群发配置添加到发送队列"""
    service = get_broadcast_service(db)
    result = service.add_to_queue(config_id)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/queue/items", response_model=dict)
async def get_queue_items(
    status: Optional[str] = Query(None, description="状态"),
    limit: int = Query(100, ge=1, le=500, description="限制数量"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取队列中的待发送消息"""
    service = get_broadcast_service(db)
    result = service.get_queue_items(status, limit)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/queue/{queue_item_id}/process", response_model=dict)
async def process_queue_item(
    queue_item_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """处理队列中的消息"""
    service = get_broadcast_service(db)
    result = service.process_queue_item(queue_item_id)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/configs/{config_id}/send-now", response_model=dict)
async def send_broadcast_now(
    config_id: int,
    request: SendNowRequest = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """立即发送群发消息"""
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        logger.info(f"开始处理立即发送广播消息请求 - 配置ID: {config_id}")
        
        service = get_broadcast_service(db)
        logger.info("广播服务实例创建成功")
        
        # 先添加到队列，然后立即处理
        logger.info("开始添加配置到队列")
        # 提取自定义消息参数
        custom_message_type = request.message_type if request else None
        custom_message_content = request.message_content if request else None
        
        add_result = service.add_to_queue(
            config_id, 
            custom_message_type=custom_message_type,
            custom_message_content=custom_message_content
        )
        logger.info(f"添加到队列结果: {add_result}")
        
        if add_result.get("code") != 200:
            logger.error(f"添加到队列失败: {add_result.get('message')}")
            raise HTTPException(status_code=400, detail=add_result.get("message"))
        
        # 获取队列项并立即处理
        logger.info("开始获取队列项")
        queue_result = service.get_queue_items(limit=1)
        logger.info(f"获取队列项结果: {queue_result}")
        
        if queue_result.get("code") == 200:
            queue_items = queue_result.get("data", [])
            if queue_items:
                logger.info(f"找到队列项，开始处理: {queue_items[0]['id']}")
                # 处理最新的队列项
                process_result = service.process_queue_item(queue_items[0]["id"])
                logger.info(f"处理队列项结果: {process_result}")
                return process_result
        
        logger.info("消息已添加到队列，但未立即处理")
        return success_response(message="消息已添加到队列")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"处理立即发送广播消息请求失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"内部服务器错误: {str(e)}")


@router.get("/queue/status", response_model=dict)
async def get_queue_status(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取队列状态"""
    service = get_broadcast_service(db)
    result = service.get_queue_status()
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/scheduler/status", response_model=dict)
async def get_scheduler_status(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取调度器状态"""
    service = get_broadcast_service(db)
    result = service.get_scheduler_status()
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/queue/restart", response_model=dict)
async def restart_queue_processor(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """重启队列处理器"""
    service = get_broadcast_service(db)
    result = service.restart_queue_processor()
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/scheduler/restart", response_model=dict)
async def restart_scheduler(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """重启调度器"""
    service = get_broadcast_service(db)
    result = service.restart_scheduler()
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/configs/refresh", response_model=dict)
async def refresh_configs(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """刷新配置"""
    service = get_broadcast_service(db)
    result = service.refresh_configs()
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result