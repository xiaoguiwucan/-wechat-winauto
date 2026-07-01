"""
企业微信群发配置API接口
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy.orm import Session
from typing import Optional, List

from core.dependencies import get_db, get_current_user
from models.wechat_group import BroadcastConfig, WeChatConfig
from models.wecom_third_party import WeComThirdPartyInstance
from services.unified_broadcast_service import UnifiedBroadcastService
from services.wecom_third_party_service import WeComThirdPartyInstanceRepository, WeComThirdPartyService
from schemas.wechat import BroadcastConfigCreate, BroadcastConfigUpdate
from schemas.broadcast_schedule import (
    SendNowRequest,
    BroadcastOffsetBatchCreate,
    BroadcastBatchPlanUpdate,
    BroadcastConfigBatchDelete,
)
from utils.response import success_response, error_response
from core.schedule_manager import get_schedule_manager
from database.repository import BaseRepository
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


def get_broadcast_service(db: Session) -> UnifiedBroadcastService:
    """获取带有调度管理器的广播服务实例"""
    schedule_manager = get_schedule_manager()
    return UnifiedBroadcastService(db, schedule_manager=schedule_manager)


def _assert_batch_is_wecom_only(db: Session, batch_plan_id: str) -> None:
    """确保 batch 下所有子配置的 config_id 均为企业微信（official）。"""
    rows = (
        db.query(BroadcastConfig)
        .filter(BroadcastConfig.batch_plan_id == batch_plan_id)
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="批次不存在")
    for row in rows:
        wc = (
            db.query(WeChatConfig)
            .filter(
                WeChatConfig.id == row.config_id,
                WeChatConfig.account_type == "official",
            )
            .first()
        )
        if not wc:
            raise HTTPException(
                status_code=400,
                detail="批次中存在非企业微信账号的配置，禁止通过企微接口操作",
            )


def get_wecom_configs_only(db: Session, config_id: Optional[int] = None) -> List[WeChatConfig]:
    """只获取企业微信配置（account_type='official'）"""
    query = db.query(WeChatConfig).filter(WeChatConfig.account_type == 'official')
    if config_id:
        query = query.filter(WeChatConfig.id == config_id)
    return query.all()


@router.get("/configs", response_model=dict)
async def get_wecom_broadcast_configs(
    skip: int = Query(0, ge=0, description="跳过数量"),
    limit: int = Query(20, ge=1, le=100, description="限制数量"),
    config_id: Optional[int] = Query(None, description="企业微信配置ID"),
    enabled: Optional[bool] = Query(None, description="是否启用"),
    status: Optional[str] = Query(None, description="状态"),
    schedule_type: Optional[str] = Query(None, description="定时类型"),
    name: Optional[str] = Query(None, description="配置名称（模糊搜索）"),
    batch_plan_id: Optional[str] = Query(None, description="批次UUID"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取企业微信群发配置列表（只返回account_type='official'的配置）"""
    service = get_broadcast_service(db)
    
    # 获取所有企业微信配置ID
    wecom_configs = get_wecom_configs_only(db)
    wecom_config_ids = [config.id for config in wecom_configs]
    
    if not wecom_config_ids:
        return success_response(data=[], message="暂无企业微信配置")
    
    filters = {}
    # 只查询企业微信配置
    filters["config_id"] = wecom_config_ids
    
    if config_id is not None:
        if config_id not in wecom_config_ids:
            raise HTTPException(status_code=404, detail="指定的配置不是企业微信配置")
        filters["config_id"] = [config_id]
    
    if enabled is not None:
        filters["enabled"] = enabled
    if status:
        filters["status"] = status
    if schedule_type:
        filters["schedule_type"] = schedule_type
    if name:
        filters["name"] = name
    if batch_plan_id:
        filters["batch_plan_id"] = batch_plan_id

    result = service.get_configs(skip=skip, limit=limit, filters=filters)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.post("/configs/batch-offset", response_model=dict)
async def create_wecom_broadcast_offset_batch(
    body: BroadcastOffsetBatchCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    wecom_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == body.config_id,
        WeChatConfig.account_type == "official",
    ).first()
    if not wecom_config:
        raise HTTPException(status_code=400, detail="指定的配置不是企业微信配置")
    service = get_broadcast_service(db)
    result = service.create_offset_batch_plan(body)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.get("/configs/by-batch/{batch_plan_id}", response_model=dict)
async def get_wecom_broadcast_configs_by_batch(
    batch_plan_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _assert_batch_is_wecom_only(db, batch_plan_id)
    service = get_broadcast_service(db)
    result = service.get_configs_by_batch_plan_id(batch_plan_id)
    if result.get("code") != 200:
        raise HTTPException(status_code=404, detail=result.get("message"))
    return result


@router.put("/configs/batch/{batch_plan_id}", response_model=dict)
async def update_wecom_broadcast_batch_plan(
    batch_plan_id: str,
    body: BroadcastBatchPlanUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _assert_batch_is_wecom_only(db, batch_plan_id)
    service = get_broadcast_service(db)
    result = service.update_batch_plan(batch_plan_id, body)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.delete("/configs/batch/{batch_plan_id}", response_model=dict)
async def delete_wecom_broadcast_batch_plan(
    batch_plan_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _assert_batch_is_wecom_only(db, batch_plan_id)
    service = get_broadcast_service(db)
    result = service.delete_batch_plan(batch_plan_id)
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.post("/configs", response_model=dict)
async def create_wecom_broadcast_config(
    config_data: BroadcastConfigCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """创建企业微信群发配置"""
    # 验证配置ID是否为企业微信配置
    wecom_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == config_data.config_id,
        WeChatConfig.account_type == 'official'
    ).first()
    
    if not wecom_config:
        raise HTTPException(status_code=400, detail="指定的配置不是企业微信配置")
    
    service = get_broadcast_service(db)
    result = service.create_config(config_data)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.get("/configs/{config_id}", response_model=dict)
async def get_wecom_broadcast_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取单个企业微信群发配置"""
    service = get_broadcast_service(db)
    config = service.get_config(config_id)
    
    if not config:
        raise HTTPException(status_code=404, detail="群发配置不存在")
    
    # 验证是否为企业微信配置
    wecom_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == config.config_id,
        WeChatConfig.account_type == 'official'
    ).first()
    
    if not wecom_config:
        raise HTTPException(status_code=404, detail="指定的配置不是企业微信配置")
    
    return success_response(data=config.to_dict(), message="获取群发配置成功")


@router.put("/configs/{config_id}", response_model=dict)
async def update_wecom_broadcast_config(
    config_id: int,
    update_data: BroadcastConfigUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """更新企业微信群发配置"""
    # 获取现有配置
    existing_config = db.query(BroadcastConfig).filter(BroadcastConfig.id == config_id).first()
    if not existing_config:
        raise HTTPException(status_code=404, detail="群发配置不存在")
    
    # 验证是否为企业微信配置
    wecom_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == existing_config.config_id,
        WeChatConfig.account_type == 'official'
    ).first()
    
    if not wecom_config:
        raise HTTPException(status_code=400, detail="指定的配置不是企业微信配置")
    
    # 如果更新了config_id，验证新的config_id是否为企业微信配置
    if update_data.config_id and update_data.config_id != existing_config.config_id:
        new_wecom_config = db.query(WeChatConfig).filter(
            WeChatConfig.id == update_data.config_id,
            WeChatConfig.account_type == 'official'
        ).first()
        
        if not new_wecom_config:
            raise HTTPException(status_code=400, detail="新的配置不是企业微信配置")
    
    service = get_broadcast_service(db)
    result = service.update_config(config_id, update_data)
    
    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    return result


@router.delete("/configs/{config_id}", response_model=dict)
async def delete_wecom_broadcast_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """删除企业微信群发配置"""
    # 获取现有配置
    existing_config = db.query(BroadcastConfig).filter(BroadcastConfig.id == config_id).first()
    if not existing_config:
        raise HTTPException(status_code=404, detail="群发配置不存在")
    
    # 验证是否为企业微信配置
    wecom_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == existing_config.config_id,
        WeChatConfig.account_type == 'official'
    ).first()
    
    if not wecom_config:
        raise HTTPException(status_code=400, detail="指定的配置不是企业微信配置")
    
    service = get_broadcast_service(db)
    result = service.delete_config(config_id)

    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))

    return result


@router.post("/configs/batch-delete", response_model=dict)
async def batch_delete_wecom_broadcast_configs(
    payload: BroadcastConfigBatchDelete,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """批量删除企业微信群发配置"""
    # 获取目标配置
    rows = db.query(BroadcastConfig).filter(
        BroadcastConfig.id.in_(payload.config_ids)
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail="群发配置不存在")

    # 验证全部为企业微信（official）配置，禁止通过企微接口删除非企微配置
    for row in rows:
        wecom_config = db.query(WeChatConfig).filter(
            WeChatConfig.id == row.config_id,
            WeChatConfig.account_type == 'official'
        ).first()
        if not wecom_config:
            raise HTTPException(
                status_code=400,
                detail="存在非企业微信账号的配置，禁止通过企微接口删除"
            )

    service = get_broadcast_service(db)
    result = service.delete_configs([row.id for row in rows])

    if result.get("code") != 200:
        raise HTTPException(status_code=400, detail=result.get("message"))

    return result


@router.post("/configs/{config_id}/send-now", response_model=dict)
async def send_wecom_broadcast_now(
    config_id: int,
    request: SendNowRequest = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """立即发送企业微信群发消息"""
    try:
        logger.info(f"开始处理立即发送企业微信广播消息请求 - 配置ID: {config_id}")
        
        # 获取配置并验证是否为企业微信配置
        config = db.query(BroadcastConfig).filter(BroadcastConfig.id == config_id).first()
        if not config:
            raise HTTPException(status_code=404, detail="群发配置不存在")
        
        # 验证是否为企业微信配置
        wecom_config = db.query(WeChatConfig).filter(
            WeChatConfig.id == config.config_id,
            WeChatConfig.account_type == 'official'
        ).first()
        
        if not wecom_config:
            raise HTTPException(status_code=400, detail="指定的配置不是企业微信配置")
        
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
        logger.error(f"处理立即发送企业微信广播消息请求失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"内部服务器错误: {str(e)}")


def get_server_url_from_config(db: Session) -> Optional[str]:
    """从配置中获取服务器地址"""
    from utils.config_manager import get_config_manager
    config_manager = get_config_manager(db)
    server_url = config_manager.get_config('wecom_third_party.server_url', '')
    if not server_url:
        logger.warning("企业微信第三方API服务器地址未配置")
        return None
    return server_url


@router.get("/rooms", response_model=dict, summary="获取群组列表（支持缓存）")
async def get_wecom_rooms(
    guid: str = Query(..., description="实例设备ID"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(100, ge=1, le=1000, description="每页数量"),
    use_cache: bool = Query(True, description="是否使用缓存"),
    all: bool = Query(False, description="是否返回所有数据（不分页）"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取群组列表（支持分页和缓存）"""
    try:
        # 获取实例信息
        instance_repo = WeComThirdPartyInstanceRepository(db)
        instance = instance_repo.get_by_guid(guid)
        if not instance:
            raise HTTPException(status_code=404, detail="实例不存在")
        
        if not instance.license_code:
            raise HTTPException(status_code=400, detail="实例缺少授权码")
        
        # 获取服务器地址
        server_url = get_server_url_from_config(db)
        if not server_url:
            raise HTTPException(status_code=400, detail="服务器地址未配置")
        
        wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
        
        # 如果请求所有数据，直接返回所有群组
        if all:
            all_rooms = wecom_service.get_all_rooms(
                guid=guid,
                license_code=instance.license_code,
                use_cache=use_cache
            )
            return success_response(data={
                'rooms': all_rooms,
                'total': len(all_rooms)
            }, message="获取群组列表成功")
        
        # 如果使用缓存且请求第一页，返回所有缓存数据
        if use_cache and page == 1:
            try:
                all_rooms = wecom_service.get_all_rooms(
                    guid=guid,
                    license_code=instance.license_code,
                    use_cache=True
                )
                
                # 分页处理
                total = len(all_rooms)
                start = (page - 1) * page_size
                end = start + page_size
                rooms = all_rooms[start:end]
                
                return success_response(data={
                    'rooms': rooms,
                    'total': total,
                    'page': page,
                    'page_size': page_size,
                    'has_more': end < total
                }, message="获取群组列表成功")
            except Exception as e:
                logger.warning(f"从缓存获取群组失败，尝试从API获取: {e}")
        
        # 从API分页获取
        next_start_index = (page - 1) * page_size
        result = wecom_service.get_room_list(
            guid=guid,
            license_code=instance.license_code,
            next_start_index=next_start_index,
            limit=page_size
        )
        
        room_list = result.get('roomList', [])
        total = result.get('roomCount', len(room_list))
        has_more = result.get('hasMore', False)
        
        return success_response(data={
            'rooms': room_list,
            'total': total,
            'page': page,
            'page_size': page_size,
            'has_more': has_more
        }, message="获取群组列表成功")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取群组列表失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取群组列表失败")


@router.get("/labels", response_model=dict, summary="获取标签列表")
async def get_wecom_labels(
    guid: str = Query(..., description="实例设备ID"),
    label_type: int = Query(2, ge=1, le=2, description="标签类型（1=企业标签, 2=个人标签）"),
    current_seq: int = Query(0, ge=0, description="游标"),
    limit: int = Query(100, ge=1, le=1000, description="每页数量"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """获取标签列表"""
    try:
        # 获取实例信息
        instance_repo = WeComThirdPartyInstanceRepository(db)
        instance = instance_repo.get_by_guid(guid)
        if not instance:
            raise HTTPException(status_code=404, detail="实例不存在")
        
        if not instance.license_code:
            raise HTTPException(status_code=400, detail="实例缺少授权码")
        
        # 获取服务器地址
        server_url = get_server_url_from_config(db)
        if not server_url:
            raise HTTPException(status_code=400, detail="服务器地址未配置")
        
        wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
        
        # 获取标签列表
        result = wecom_service.sync_label_list(
            guid=guid,
            license_code=instance.license_code,
            label_type=label_type,
            current_seq=current_seq,
            limit=limit
        )
        
        label_list = result.get('labelList', [])
        total = result.get('labelCount', len(label_list))
        has_more = result.get('hasMore', False)
        next_seq = result.get('currentSeq', -1)
        
        return success_response(data={
            'labels': label_list,
            'total': total,
            'current_seq': current_seq,
            'next_seq': next_seq,
            'has_more': has_more,
            'label_type': label_type
        }, message="获取标签列表成功")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取标签列表失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取标签列表失败")

