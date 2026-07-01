"""
企业微信第三方API路由

提供iPad设备管理、登录、消息回调等接口
"""
from typing import List, Optional, Dict, Any
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, Query, Path, Body, Request
from sqlalchemy.orm import Session
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from database.base import get_db, SessionLocal
from schemas.wecom_third_party import (
    WeComThirdPartyInstanceCreate,
    WeComThirdPartyInstanceUpdate,
    WeComThirdPartyInstanceInDB,
    WeComThirdPartyInstanceList,
    LoginQrcodeResponse,
    QrcodeStatusResponse,
    VerifyCodeRequest,
    UpdateLicenseRequest,
    RestoreInstanceRequest,
    InstanceListQuery,
    InstanceStatus,
    WeComThirdPartySystemConfigUpdate,
    WeComThirdPartySystemConfigInDB,
    WeComCreateRoomRequest,
    WeComModifyRoomRemarkRequest,
    WeComModifyRoomNameRequest,
    WeComRoomIdRequest,
    WeComChangeRoomMasterRequest,
    WeComBatchGetRoomDetailRequest,
    WeComProhibitChangeRoomNameRequest,
)
from services.wecom_third_party_service import WeComThirdPartyInstanceRepository
from services.wecom_third_party_service import WeComThirdPartyService
from services.wecom_third_party_qrcode_poller import WeComThirdPartyQrcodePoller
from services.wecom_third_party_callback_service import get_shared_callback_service, update_all_threads_server_url
from utils.wecom_license_generator import (
    parse_license_code,
    validate_license_code,
    is_license_expired,
    extract_guid,
    get_expire_time
)
from utils.response import success_response, error_response, pagination_response
from core.dependencies import get_current_user, require_permission
from models.user import User
from models.wechat_group import WeChatConfig, WeChatGroup, WeChatFriend
from models.wecom_third_party import WeComThirdPartyInstance
from models.llm_config import LLMConfig
from config.logging import api_logger
from utils.config_manager import get_config_manager
from datetime import datetime

router = APIRouter()
# 创建单独的回调路由，用于直接注册到主路由（不使用前缀）
callback_router = APIRouter()
logger = logging.getLogger(__name__)

# 创建线程池执行器用于后台处理回调（模块级别，可复用）
# 设置合理的线程数，避免过多并发导致资源耗尽
_callback_executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix="WeCom-Callback")


def get_server_url_from_config(db: Session, instance_data: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """
    从系统配置中获取服务器地址
    
    优先从系统配置 wecom_third_party.server_url 获取，
    如果系统配置中没有，则回退到 instance_data 中的值（向后兼容）
    
    Args:
        db: 数据库会话
        instance_data: 实例数据（可选，用于向后兼容）
    
    Returns:
        服务器地址，如果都不存在则返回 None
    """
    try:
        config_manager = get_config_manager(db)
        server_url = config_manager.get_config('wecom_third_party.server_url', '')
        
        if server_url:
            logger.debug(f"从系统配置获取服务器地址: {server_url}")
            return server_url
        
        # 向后兼容：如果系统配置中没有，尝试从 instance_data 中获取
        if instance_data:
            fallback_url = instance_data.get('server_url')
            if fallback_url:
                logger.warning(f"系统配置中未找到服务器地址，使用实例数据中的值: {fallback_url}")
                return fallback_url
        
        return None
    except Exception as e:
        logger.error(f"获取服务器地址失败: {e}", exc_info=True)
        # 发生错误时，尝试从 instance_data 中获取
        if instance_data:
            return instance_data.get('server_url')
        return None


def get_proxy_url_from_config(db: Session) -> Optional[str]:
    """从系统配置中获取代理地址"""
    try:
        value = (get_config_manager(db).get_config('wecom_third_party.proxy_url', '') or '').strip()
        return value or None
    except Exception as e:
        logger.error(f"获取代理地址失败: {e}", exc_info=True)
        return None


def _handle_login_success(db: Session, guid: str, instance, user_info: Dict[str, Any]):
    """
    处理登录成功后的操作
    
    1. 更新实例的当前登录用户信息（已在轮询器中完成）
    2. 调用setGuidNotifyUrl API设置回调（已在轮询器中完成）
    3. 在wechat_configs表中查找或创建配置
    4. 在wechat_groups表中查找或创建默认群组
    """
    try:
        wecom_user_id = user_info.get('acctid') or instance.wecom_user_id
        nickname = user_info.get('nickname', '')
        
        if not wecom_user_id:
            logger.warning(f"实例 {guid} 登录成功但缺少用户ID")
            return
        
        # 3. 在wechat_configs表中查找或创建配置
        config = db.query(WeChatConfig).filter(
            WeChatConfig.wxid == wecom_user_id,
            WeChatConfig.account_type == 'official'
        ).first()
        
        if not config:
            # 创建新配置
            config_name = f"{nickname}的企业微信配置" if nickname else f"企业微信配置-{guid}"
            config = WeChatConfig(
                name=config_name,
                account_type='official',
                wxid=wecom_user_id,
                nickname=nickname,
                avatar=user_info.get('avatarUrl', ''),
                status='active',
                connection_status='connected'
            )
            db.add(config)
            db.commit()
            db.refresh(config)
            logger.info(f"创建微信配置: {config.name} (ID: {config.id})")
        else:
            # 更新连接状态
            config.connection_status = 'connected'
            config.nickname = nickname
            if user_info.get('avatarUrl'):
                config.avatar = user_info.get('avatarUrl')
            db.commit()
            logger.info(f"更新微信配置连接状态: {config.name} (ID: {config.id})")
        
        # 4. 在wechat_groups表中查找或创建默认群组
        # 使用企业微信ID作为group_id创建默认群组
        group = db.query(WeChatGroup).filter(
            WeChatGroup.config_id == config.id,
            WeChatGroup.group_id == wecom_user_id
        ).first()
        
        if not group:
            group = WeChatGroup(
                config_id=config.id,
                group_id=wecom_user_id,
                group_name=f"{nickname}的默认群组" if nickname else f"默认群组-{wecom_user_id}",
                status='active'
            )
            db.add(group)
            db.commit()
            db.refresh(group)
            logger.info(f"创建默认群组: {group.group_name} (ID: {group.id})")
        
    except Exception as e:
        logger.error(f"处理登录成功后操作失败: {e}", exc_info=True)
        db.rollback()

# 全局轮询器实例（按guid管理）
_qrcode_pollers: Dict[str, WeComThirdPartyQrcodePoller] = {}


def get_qrcode_poller(db: Session) -> WeComThirdPartyQrcodePoller:
    """获取二维码轮询器实例"""
    # 使用线程ID作为key，确保每个请求有独立的实例
    import threading
    thread_id = threading.current_thread().ident
    key = f"poller_{thread_id}"
    
    if key not in _qrcode_pollers:
        _qrcode_pollers[key] = WeComThirdPartyQrcodePoller(db)
    return _qrcode_pollers[key]


# ==================== 运行实例管理 ====================

@router.post("/instances", response_model=dict)
async def create_instance(
    instance_data: WeComThirdPartyInstanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """创建iPad设备"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        
        # 验证授权码格式和有效性
        is_valid, error_msg = validate_license_code(instance_data.license_code)
        if not is_valid:
            return error_response(
                code=400,
                message=f"授权码格式错误: {error_msg}"
            )
        
        # 检查授权码是否过期
        if is_license_expired(instance_data.license_code):
            return error_response(
                code=400,
                message="授权码已过期，无法创建实例"
            )
        
        # 解析授权码获取guid和过期时间
        license_guid = extract_guid(instance_data.license_code)
        if not license_guid:
            return error_response(
                code=400,
                message="无法从授权码中提取GUID"
            )
        
        # 如果前端没有提供guid，使用授权码中的guid
        final_guid = instance_data.guid if instance_data.guid else license_guid
        if instance_data.guid and license_guid != instance_data.guid:
            return error_response(
                code=400,
                message="授权码中的guid与提供的guid不匹配"
            )
        
        # 从授权码中获取过期时间
        expire_timestamp = get_expire_time(instance_data.license_code)
        if expire_timestamp is None:
            return error_response(
                code=400,
                message="无法从授权码中提取过期时间"
            )
        final_expire_time = instance_data.expire_time if instance_data.expire_time else datetime.fromtimestamp(expire_timestamp)
        
        # 检查guid是否已存在
        existing = repo.get_by_guid(final_guid)
        if existing:
            return error_response(
                code=400,
                message=f"实例guid已存在: {final_guid}"
            )
        
        # 创建实例
        db_instance = repo.model(
            guid=final_guid,
            device_name=instance_data.device_name,
            device_type=instance_data.device_type,
            license_code=instance_data.license_code,
            expire_time=final_expire_time,
            status=InstanceStatus.NOT_LOGGED_IN,
            instance_data=instance_data.instance_data or {}
        )
        
        db.add(db_instance)
        db.commit()
        db.refresh(db_instance)
        
        return success_response(
            data=WeComThirdPartyInstanceInDB.model_validate(db_instance).dict(),
            message="实例创建成功"
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"创建实例失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"创建实例失败: {str(e)}"
        )


@router.get("/instances", response_model=dict)
async def get_instances(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    status: Optional[int] = Query(None, description="状态过滤"),
    device_type: Optional[int] = Query(None, description="设备类型过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取实例列表"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        
        filters = {}
        if status is not None:
            filters['status'] = status
        if device_type is not None:
            filters['device_type'] = device_type
        
        instances = repo.get_multi(
            skip=(page - 1) * page_size,
            limit=page_size,
            filters=filters,
            order_by='created_at DESC'
        )
        
        total = repo.db.query(repo.model).count()
        
        items = [WeComThirdPartyInstanceInDB.model_validate(inst).dict() for inst in instances]
        
        return pagination_response(
            list_data=items,
            total=total,
            page=page,
            page_size=page_size
        )
        
    except Exception as e:
        logger.error(f"获取实例列表失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"获取实例列表失败: {str(e)}"
        )


@router.get("/instances/{guid}", response_model=dict)
async def get_instance(
    guid: str = Path(..., description="实例guid"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取实例详情"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 获取轮询状态
        poller = get_qrcode_poller(db)
        polling_status = poller.get_polling_status(guid)
        
        instance_dict = WeComThirdPartyInstanceInDB.model_validate(instance).dict()
        if polling_status:
            instance_dict['polling_status'] = polling_status
        
        return success_response(
            data=instance_dict,
            message="获取实例详情成功"
        )
        
    except Exception as e:
        logger.error(f"获取实例详情失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"获取实例详情失败: {str(e)}"
        )


@router.put("/instances/{guid}", response_model=dict)
async def update_instance(
    guid: str = Path(..., description="实例guid"),
    update_data: WeComThirdPartyInstanceUpdate = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """更新实例"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 更新字段
        update_dict = update_data.dict(exclude_unset=True)
        for key, value in update_dict.items():
            if hasattr(instance, key):
                setattr(instance, key, value)
        
        db.commit()
        db.refresh(instance)
        
        return success_response(
            data=WeComThirdPartyInstanceInDB.model_validate(instance).dict(),
            message="更新实例成功"
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"更新实例失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"更新实例失败: {str(e)}"
        )


@router.delete("/instances/{guid}", response_model=dict)
async def delete_instance(
    guid: str = Path(..., description="实例guid"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:delete"))
):
    """删除实例"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 停止轮询（如果正在轮询）
        poller = get_qrcode_poller(db)
        poller.stop_polling(guid)
        
        # 尝试停止客户端（如果服务器地址可用）
        try:
            instance_data = instance.instance_data or {}
            server_url = get_server_url_from_config(db, instance_data)
            if server_url:
                service = WeComThirdPartyService(server_url, db)
                service.stop_instance(guid, instance.license_code)
                logger.info(f"删除实例前已停止客户端: {guid}")
            else:
                logger.warning(f"删除实例时未找到服务器地址，跳过停止客户端操作: {guid}")
        except Exception as stop_error:
            # 停止客户端失败不影响删除操作，只记录警告
            logger.warning(f"删除实例前停止客户端失败（继续删除）: {guid}, 错误: {str(stop_error)}")
        
        # 删除实例
        db.delete(instance)
        db.commit()
        
        return success_response(
            message="删除实例成功"
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"删除实例失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"删除实例失败: {str(e)}"
        )


@router.put("/instances/{guid}/license", response_model=dict)
async def update_license(
    guid: str = Path(..., description="实例guid"),
    request: UpdateLicenseRequest = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """更新授权码"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 验证新授权码格式和有效性
        is_valid, error_msg = validate_license_code(request.license_code)
        if not is_valid:
            return error_response(
                code=400,
                message=f"授权码格式错误: {error_msg}"
            )
        
        # 检查授权码是否过期
        if is_license_expired(request.license_code):
            return error_response(
                code=400,
                message="授权码已过期"
            )
        
        # 提取新授权码中的GUID
        new_license_guid = extract_guid(request.license_code)
        if not new_license_guid:
            return error_response(
                code=400,
                message="无法从授权码中提取GUID"
            )
        
        # 确保GUID一致
        if new_license_guid != guid:
            return error_response(
                code=400,
                message=f"授权码GUID不匹配：新授权码的GUID为 {new_license_guid}，当前实例的GUID为 {guid}"
            )
        
        # 解析授权码获取过期时间
        license_data = parse_license_code(request.license_code)
        expire_timestamp = license_data.get('expire_time')
        if expire_timestamp is None:
            return error_response(
                code=400,
                message="无法从授权码中提取过期时间"
            )
        
        from datetime import datetime
        expire_time = datetime.fromtimestamp(expire_timestamp)
        
        # 更新iPad设备中的授权码和过期时间
        instance.license_code = request.license_code
        instance.expire_time = expire_time
        
        db.commit()
        db.refresh(instance)
        
        return success_response(
            data=WeComThirdPartyInstanceInDB.model_validate(instance).dict(),
            message="更新授权码成功"
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"更新授权码失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"更新授权码失败: {str(e)}"
        )


# ==================== 登录相关 ====================

@router.post("/instances/{guid}/login/qrcode", response_model=dict)
async def get_login_qrcode(
    guid: str = Path(..., description="实例guid"),
    use_cache: bool = Query(False, description="是否使用缓存"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """获取登录二维码（登录前必须验证授权码是否过期）"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # **重要：登录前验证授权码是否过期**
        if is_license_expired(instance.license_code):
            # 更新状态为-1
            repo.update_status(guid, InstanceStatus.LOGIN_EXPIRED)
            return error_response(
                code=400,
                message="授权码已过期，无法登录"
            )
        
        # 从系统配置获取服务器地址
        instance_data = instance.instance_data or {}
        server_url = get_server_url_from_config(db, instance_data)
        if not server_url:
            return error_response(
                code=400,
                message="系统配置中未配置服务器地址，请在系统配置中设置服务器地址"
            )
        
        # 创建服务实例
        service = WeComThirdPartyService(server_url, db)
        
        proxy_url = get_proxy_url_from_config(db)
        
        # 获取二维码
        qrcode_data = service.get_login_qrcode(
            guid, instance.license_code, use_cache, proxy_url=proxy_url
        )
        
        qrcode_base64 = qrcode_data.get('loginQrcodeBase64Data')
        qrcode_key = qrcode_data.get('loginQrcodeKey', '')
        
        # 获取回调地址（优先从系统配置获取）
        config_manager = get_config_manager(db)
        callback_url = config_manager.get_config('wecom_third_party.callback_url', '') or instance_data.get('callback_url', '')
        
        # 开始轮询检测状态
        poller = get_qrcode_poller(db)
        poller.start_polling(guid, server_url, instance.license_code, callback_url)
        
        return success_response(
            data={
                'qrcode_base64': qrcode_base64,
                'qrcode_key': qrcode_key,
                'guid': guid
            },
            message="获取二维码成功"
        )
        
    except Exception as e:
        logger.error(f"获取二维码失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"获取二维码失败: {str(e)}"
        )


@router.get("/instances/{guid}/login/status", response_model=dict)
async def get_login_status(
    guid: str = Path(..., description="实例guid"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取登录状态（前端轮询此接口）"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 获取轮询状态
        poller = get_qrcode_poller(db)
        polling_status = poller.get_polling_status(guid)
        
        if polling_status:
            return success_response(
                data=polling_status,
                message="获取登录状态成功"
            )
        else:
            # 如果没有轮询状态，返回数据库中的状态
            return success_response(
                data={
                    'status': instance.status,
                    'is_polling': False
                },
                message="获取登录状态成功"
            )
        
    except Exception as e:
        logger.error(f"获取登录状态失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"获取登录状态失败: {str(e)}"
        )


@router.post("/instances/{guid}/login/verify", response_model=dict)
async def verify_login_code(
    guid: str = Path(..., description="实例guid"),
    request: VerifyCodeRequest = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """验证6位验证码"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 从系统配置获取服务器地址
        instance_data = instance.instance_data or {}
        server_url = get_server_url_from_config(db, instance_data)
        if not server_url:
            return error_response(
                code=400,
                message="系统配置中未配置服务器地址，请在系统配置中设置服务器地址"
            )
        
        # 创建服务实例
        service = WeComThirdPartyService(server_url, db)
        
        # 验证验证码
        result = service.verify_login_qrcode(guid, request.code, instance.license_code)
        
        return success_response(
            data=result,
            message="验证码验证成功"
        )
        
    except Exception as e:
        logger.error(f"验证验证码失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"验证验证码失败: {str(e)}"
        )


@router.post("/instances/{guid}/login/stop-polling", response_model=dict)
async def stop_polling(
    guid: str = Path(..., description="实例guid"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """停止轮询检测"""
    try:
        poller = get_qrcode_poller(db)
        success = poller.stop_polling(guid)
        
        if success:
            return success_response(message="停止轮询成功")
        else:
            return error_response(
                code=400,
                message="未找到正在轮询的实例"
            )
        
    except Exception as e:
        logger.error(f"停止轮询失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"停止轮询失败: {str(e)}"
        )


@router.post("/instances/{guid}/logout", response_model=dict)
async def logout_instance(
    guid: str = Path(..., description="实例guid"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """退出登录（停止实例）"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 停止轮询
        poller = get_qrcode_poller(db)
        poller.stop_polling(guid)
        
        # 从系统配置获取服务器地址
        instance_data = instance.instance_data or {}
        server_url = get_server_url_from_config(db, instance_data)
        if not server_url:
            return error_response(
                code=400,
                message="系统配置中未配置服务器地址，请在系统配置中设置服务器地址"
            )
        
        # 调用停止实例API
        service = WeComThirdPartyService(server_url, db)
        service.stop_instance(guid, instance.license_code)
        
        # 更新状态
        repo.update_status(guid, InstanceStatus.NOT_LOGGED_IN)
        repo.update_user_info(guid, wecom_user_id=None, wecom_user_info=None)
        
        return success_response(message="退出登录成功")
        
    except Exception as e:
        logger.error(f"退出登录失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"退出登录失败: {str(e)}"
        )


@router.post("/instances/{guid}/restore", response_model=dict)
async def restore_instance(
    guid: str = Path(..., description="实例guid"),
    request: RestoreInstanceRequest = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """恢复实例（自动登录，登录前必须验证授权码是否过期）"""
    try:
        repo = WeComThirdPartyInstanceRepository(db)
        instance = repo.get_by_guid(guid)
        
        if not instance:
            return error_response(
                code=404,
                message=f"实例不存在: {guid}"
            )
        
        # 使用提供的授权码或实例中的授权码
        license_code = request.license_code or instance.license_code
        
        # **重要：登录前验证授权码是否过期**
        if is_license_expired(license_code):
            # 更新状态为-1
            repo.update_status(guid, InstanceStatus.LOGIN_EXPIRED)
            return error_response(
                code=400,
                message="授权码已过期，无法登录"
            )
        
        # 从系统配置获取服务器地址
        instance_data = instance.instance_data or {}
        server_url = get_server_url_from_config(db, instance_data)
        if not server_url:
            return error_response(
                code=400,
                message="系统配置中未配置服务器地址，请在系统配置中设置服务器地址"
            )
        
        # 创建服务实例
        service = WeComThirdPartyService(server_url, db)
        
        proxy_url = request.proxy_url or get_proxy_url_from_config(db)
        
        # 恢复实例
        result = service.restore_instance(
            guid=guid,
            license_code=license_code,
            device_name=instance.device_name,
            device_type=instance.device_type,
            log_user_id=request.log_user_id,
            proxy_url=proxy_url
        )
        
        return success_response(
            data=result,
            message="恢复实例成功"
        )
        
    except Exception as e:
        logger.error(f"恢复实例失败: {e}", exc_info=True)
        return error_response(
            code=500,
            message=f"恢复实例失败: {str(e)}"
        )


# ==================== 消息回调 ====================

def _process_callback_async(callback_data: Dict[str, Any]):
    """
    后台异步处理回调消息
    
    在独立线程中执行，创建新的数据库会话以确保线程安全。
    每个线程拥有独立的数据库会话和服务实例，避免并发冲突。
    
    Args:
        callback_data: 回调数据（JSON格式）
    """
    # 在后台线程中创建新的数据库会话（SQLAlchemy会话不是线程安全的）
    # 每个线程必须使用自己的会话，不能共享
    db = SessionLocal()
    thread_name = threading.current_thread().name
    try:
        logger.info(f"后台线程 [{thread_name}] 开始处理回调消息")
        # 获取线程本地的服务实例（每个线程都有独立的实例和会话）
        callback_service = get_shared_callback_service(db)
        result = callback_service.process_callback(callback_data)
        
        # 记录处理结果
        success = result.get('success', False)
        message = result.get('message', '')
        logger.info(
            f"后台回调处理完成 [{thread_name}] - "
            f"success: {success}, "
            f"message: {message}"
        )
    except Exception as e:
        # 后台处理中的异常不应影响HTTP响应，只记录日志
        logger.error(
            f"后台处理回调消息异常 [{thread_name}] - "
            f"callback_data: {callback_data}, "
            f"error: {e}, "
            f"error_type: {type(e).__name__}",
            exc_info=True
        )
    finally:
        # 确保数据库会话被正确关闭，避免资源泄漏
        # 即使发生异常也要关闭会话
        try:
            db.close()
            logger.debug(f"后台线程 [{thread_name}] 数据库会话已关闭")
        except Exception as close_error:
            logger.warning(f"关闭数据库会话时出错 [{thread_name}]: {close_error}")


# 回调路由注册到 callback_router，以便在主路由中直接注册（不使用前缀）
@callback_router.post("/wecom_third_party_callback", response_model=dict)
async def wecom_third_party_callback(
    request: Request
):
    """
    接收第三方API回调消息
    
    注意：此接口为公开接口，不需要权限验证，允许外部系统直接调用。
    必须在3秒内响应。
    """
    # 记录请求信息
    client_host = request.client.host if request.client else "unknown"
    client_port = request.client.port if request.client else 0
    request_url = str(request.url)
    request_method = request.method
    request_headers = dict(request.headers)
    
    logger.info(
        f"收到第三方API回调请求 - "
        f"method: {request_method}, "
        f"url: {request_url}, "
        f"client: {client_host}:{client_port}, "
        f"headers_count: {len(request_headers)}"
    )
    logger.debug(f"回调请求头信息: {request_headers}")
    
    try:
        # 获取请求体
        callback_data = await request.json()
        
        # 记录回调数据基本信息
        code = callback_data.get('code', -1)
        msg = callback_data.get('msg', '')
        data_list = callback_data.get('data', [])
        data_count = len(data_list) if isinstance(data_list, list) else 0
        
        logger.info(
            f"回调数据解析完成 - "
            f"code: {code}, "
            f"msg: {msg}, "
            f"data_count: {data_count}, "
            f"callback_keys: {list(callback_data.keys())}"
        )
        
        # 记录每个数据项的cmd和guid信息
        if isinstance(data_list, list) and data_list:
            cmd_guids = []
            for idx, data in enumerate(data_list):
                cmd = data.get('cmd')
                guid = data.get('guid')
                cmd_guids.append(f"data[{idx}]: cmd={cmd}, guid={guid}")
            logger.debug(f"回调数据项详情: {'; '.join(cmd_guids)}")
        
        logger.debug(f"完整回调数据: {callback_data}")
        
        # 将回调处理提交到后台线程池，立即返回响应
        # 确保在3秒内返回，避免因耗时操作（数据库操作、大模型调用等）导致超时
        logger.info("提交回调处理到后台线程池")
        _callback_executor.submit(_process_callback_async, callback_data)
        
        # 立即返回成功响应，不等待处理完成（必须在3秒内）
        logger.debug("立即返回成功响应，后台处理继续进行")
        return success_response(message="回调接收成功，正在后台处理")
        
    except Exception as e:
        logger.error(
            f"处理回调消息异常 - "
            f"client: {client_host}:{client_port}, "
            f"url: {request_url}, "
            f"error: {e}, "
            f"error_type: {type(e).__name__}",
            exc_info=True
        )
        # 即使出错也要返回成功，避免第三方重试
        logger.info("返回成功响应以避免第三方重试")
        return success_response(message="回调接收成功")


# ==================== 企业微信第三方API系统配置管理接口 ====================

# 默认配置值
WECOM_THIRD_PARTY_SYSTEM_CONFIG_DEFAULTS = {
    'enable_tools_calling': False,
    'selected_tools_calling': None,
    'manual_takeover_command': '',
    'manual_takeover_close_message': '人工已接管，机器人自动回复关闭！',
    'manual_takeover_open_message': '机器人自动回复继续为您服务！',
    'server_url': '',
    'callback_url': '',
    'proxy_url': '',
    'save_images': False,
    'image_recognition_enabled': False,
    'image_recognition_llm_config_id': None,
    'save_files': False,
    'image_save_path': './uploads/images',
    'file_save_path': './uploads/files',
    'api_call_min_interval': 3.0,
    'api_call_delay_range_min': 1.0,
    'api_call_delay_range_max': 5.0,
    'outbound_callback_url': '',
    'outbound_callback_group_member_change': False,
    'outbound_callback_normal_message': False,
}


@router.get("/config/system", response_model=dict, summary="获取企业微信第三方API系统配置")
async def get_wecom_third_party_system_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取企业微信第三方API系统配置"""
    try:
        config_manager = get_config_manager(db)
        
        # 定义默认配置值
        default_config = WECOM_THIRD_PARTY_SYSTEM_CONFIG_DEFAULTS.copy()
        
        # 从统一配置系统获取配置值
        config_data = {}
        for key, default_value in default_config.items():
            config_key = f"wecom_third_party.{key}"
            value = config_manager.get_config(config_key, default_value)
            config_data[key] = value
        
        config = WeComThirdPartySystemConfigInDB(
            id=1,  # 使用固定ID，因为系统配置通常只有一条记录
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
            **config_data
        )
        
        # 使用 exclude_unset=False 确保包含所有字段，包括默认值
        return success_response(data=config.dict(exclude_unset=False), message="获取系统配置成功")
        
    except Exception as e:
        logger.error(f"获取企业微信第三方API系统配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取系统配置失败")


@router.put("/config/system", response_model=dict, summary="更新企业微信第三方API系统配置")
async def update_wecom_third_party_system_config(
    config: WeComThirdPartySystemConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """更新企业微信第三方API系统配置"""
    try:
        config_manager = get_config_manager(db)
        
        # 使用 exclude_unset=True：保留用户显式提交的字段（包括 selected_tools_calling: null）
        # 这样可以确保空字符串也能被包含；只有未提交的字段会被排除
        update_data = config.dict(exclude_unset=True)
        logger.info(f"收到更新配置请求，字段: {list(update_data.keys())}, 数据: {update_data}")
        
        # 移除配置字段（不再支持系统级别的配置）
        update_data.pop('friend_auto_reply', None)
        update_data.pop('auto_group', None)

        merged_save_images = update_data.get(
            "save_images",
            config_manager.get_config("wecom_third_party.save_images", False),
        )
        if update_data.get("image_recognition_enabled") is True and not merged_save_images:
            return error_response(message="开启图片识别前请先开启「保存图片」")

        if "image_recognition_llm_config_id" in update_data:
            rid = update_data.get("image_recognition_llm_config_id")
            if rid is not None:
                try:
                    rid_int = int(rid)
                except (TypeError, ValueError):
                    return error_response(message="图片识别大模型配置 ID 无效")
                if rid_int <= 0:
                    return error_response(message="图片识别大模型配置 ID 无效")
                if not db.query(LLMConfig).filter(LLMConfig.id == rid_int).first():
                    return error_response(message="指定的大模型配置不存在")
                update_data["image_recognition_llm_config_id"] = rid_int

        # 更新配置项
        for field, value in update_data.items():
            config_key = f"wecom_third_party.{field}"
            logger.info(f"更新配置项: {config_key} = {repr(value)} (类型: {type(value).__name__})")
            success = config_manager.set_config(
                key=config_key,
                value=value,
                user_id=current_user.id,
                reason=f"更新企业微信第三方API系统配置: {field}"
            )
            if not success:
                logger.error(f"更新配置失败: {config_key}")
                return error_response(message=f"更新配置失败: {field}")
            else:
                logger.info(f"配置项 {config_key} 更新成功")

        save_after = config_manager.get_config("wecom_third_party.save_images", False)
        if not save_after:
            config_manager.set_config(
                key="wecom_third_party.image_recognition_enabled",
                value=False,
                user_id=current_user.id,
                reason="关闭保存图片时同步关闭图片识别",
            )
        
        # 如果更新了server_url，同步更新所有线程的服务实例
        if 'server_url' in update_data:
            try:
                # 更新全局 server_url，所有线程会在下次使用时自动同步
                update_all_threads_server_url(update_data['server_url'])
                # 同时更新当前线程的服务实例（立即生效）
                callback_service = get_shared_callback_service(db)
                callback_service.update_server_url(update_data['server_url'])
                logger.info(f"已更新所有线程的 callback_service server_url: {update_data['server_url']}")
            except Exception as e:
                logger.error(f"更新回调服务server_url失败: {e}", exc_info=True)
                # 不中断配置更新流程，仅记录错误
        
        # 获取更新后的配置
        default_config = WECOM_THIRD_PARTY_SYSTEM_CONFIG_DEFAULTS.copy()
        config_data = {}
        for key, default_value in default_config.items():
            config_key = f"wecom_third_party.{key}"
            value = config_manager.get_config(config_key, default_value)
            config_data[key] = value
        
        updated_config = WeComThirdPartySystemConfigInDB(
            id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
            **config_data
        )
        
        logger.info(f"用户 {current_user.username} 更新了企业微信第三方API系统配置")
        # 使用 exclude_unset=False 确保包含所有字段，包括默认值
        return success_response(data=updated_config.dict(exclude_unset=False), message="更新系统配置成功")
        
    except Exception as e:
        logger.error(f"更新企业微信第三方API系统配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="更新系统配置失败")


# ==================== 联系人管理接口 ====================

def convert_label_ids_to_strings(contacts: list) -> list:
    """
    将联系人列表中的 labelList 里的 labelId 转换为字符串
    避免JavaScript大整数精度丢失问题
    """
    if not contacts:
        return contacts
    
    converted_contacts = []
    for contact in contacts:
        # 确保 contact 是字典类型
        if not isinstance(contact, dict):
            # 如果不是字典，尝试转换或跳过
            converted_contacts.append(contact)
            continue
        
        # 创建联系人副本，避免修改原始数据
        contact_copy = contact.copy()
        
        # 处理 labelList 中的 labelId
        if 'labelList' in contact_copy and isinstance(contact_copy['labelList'], list):
            contact_copy['labelList'] = [
                {
                    **label_item,
                    'labelId': str(label_item.get('labelId', ''))
                }
                if isinstance(label_item, dict) else label_item
                for label_item in contact_copy['labelList']
            ]
        
        converted_contacts.append(contact_copy)
    
    return converted_contacts

@router.get("/contacts/external", response_model=dict, summary="获取外部联系人列表")
async def get_external_contacts(
    guid: str = Query(..., description="实例设备ID"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(100, ge=1, le=1000, description="每页数量"),
    use_cache: bool = Query(True, description="是否使用缓存"),
    all: bool = Query(False, description="是否返回所有数据（不分页）"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取外部联系人列表（支持分页和缓存）"""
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
        
        # 如果请求所有数据，直接返回所有联系人
        if all:
            all_contacts = wecom_service.get_all_external_contacts(
                guid=guid,
                license_code=instance.license_code,
                use_cache=use_cache
            )
            # 将 labelId 转换为字符串
            all_contacts = convert_label_ids_to_strings(all_contacts)
            return success_response(data={
                'contacts': all_contacts,
                'total': len(all_contacts)
            }, message="获取外部联系人列表成功")
        
        # 如果使用缓存且请求第一页，返回所有缓存数据
        if use_cache and page == 1:
            try:
                all_contacts = wecom_service.get_all_external_contacts(
                    guid=guid,
                    license_code=instance.license_code,
                    use_cache=True
                )
                
                # 分页处理
                total = len(all_contacts)
                start = (page - 1) * page_size
                end = start + page_size
                contacts = all_contacts[start:end]
                # 将 labelId 转换为字符串
                contacts = convert_label_ids_to_strings(contacts)
                
                return success_response(data={
                    'contacts': contacts,
                    'total': total,
                    'page': page,
                    'page_size': page_size,
                    'has_more': end < total
                }, message="获取外部联系人列表成功")
            except Exception as e:
                logger.warning(f"从缓存获取外部联系人失败，尝试从API获取: {e}")
        
        # 从API分页获取
        result = wecom_service.get_wx_contact_list(
            guid=guid,
            license_code=instance.license_code,
            current_seq=(page - 1) * page_size,
            limit=page_size,
            biz_type=1
        )
        
        contact_list = result.get('contactList', [])
        # 将 labelId 转换为字符串
        contact_list = convert_label_ids_to_strings(contact_list)
        total = result.get('contactCount', len(contact_list))
        has_more = result.get('hasMore', False)
        
        return success_response(data={
            'contacts': contact_list,
            'total': total,
            'page': page,
            'page_size': page_size,
            'has_more': has_more
        }, message="获取外部联系人列表成功")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取外部联系人列表失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取外部联系人列表失败")


@router.get("/contacts/internal", response_model=dict, summary="获取内部联系人列表")
async def get_internal_contacts(
    guid: str = Query(..., description="实例设备ID"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(100, ge=1, le=1000, description="每页数量"),
    use_cache: bool = Query(True, description="是否使用缓存"),
    all: bool = Query(False, description="是否返回所有数据（不分页）"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read"))
):
    """获取内部联系人列表（支持分页和缓存）"""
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
        
        # 如果请求所有数据，直接返回所有联系人
        if all:
            all_contacts = wecom_service.get_all_internal_contacts(
                guid=guid,
                license_code=instance.license_code,
                use_cache=use_cache
            )
            return success_response(data={
                'contacts': all_contacts,
                'total': len(all_contacts)
            }, message="获取内部联系人列表成功")
        
        # 如果使用缓存且请求第一页，返回所有缓存数据
        if use_cache and page == 1:
            try:
                all_contacts = wecom_service.get_all_internal_contacts(
                    guid=guid,
                    license_code=instance.license_code,
                    use_cache=True
                )
                
                # 分页处理
                total = len(all_contacts)
                start = (page - 1) * page_size
                end = start + page_size
                contacts = all_contacts[start:end]
                
                return success_response(data={
                    'contacts': contacts,
                    'total': total,
                    'page': page,
                    'page_size': page_size,
                    'has_more': end < total
                }, message="获取内部联系人列表成功")
            except Exception as e:
                logger.warning(f"从缓存获取内部联系人失败，尝试从API获取: {e}")
        
        # 从API分页获取
        # 注意：内部联系人API使用clientVersion作为游标，不是页码
        client_version = "" if page == 1 else str(page)
        result = wecom_service.get_wx_work_contact_list(
            guid=guid,
            license_code=instance.license_code,
            client_version=client_version,
            limit=page_size
        )
        
        contact_list = result.get('contactList', [])
        total = result.get('contactCount', len(contact_list))
        has_more = result.get('hasMore', False)
        
        return success_response(data={
            'contacts': contact_list,
            'total': total,
            'page': page,
            'page_size': page_size,
            'has_more': has_more
        }, message="获取内部联系人列表成功")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取内部联系人列表失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取内部联系人列表失败")


@router.post("/contacts/refresh-cache", response_model=dict, summary="刷新联系人缓存")
async def refresh_contact_cache(
    guid: str = Body(..., embed=True, description="实例设备ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """刷新联系人缓存"""
    try:
        # 获取服务器地址
        server_url = get_server_url_from_config(db)
        if not server_url:
            raise HTTPException(status_code=400, detail="服务器地址未配置")
        
        wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
        wecom_service.refresh_contact_cache(guid)
        
        return success_response(message="刷新联系人缓存成功")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"刷新联系人缓存失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="刷新联系人缓存失败")


@router.post("/contacts/fetch", response_model=dict, summary="获取联系人并保存到数据库")
async def fetch_contacts(
    guid: str = Body(..., embed=True, description="实例设备ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """获取联系人详细信息并保存到数据库"""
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
        
        # 获取并保存联系人
        result = wecom_service.fetch_and_save_contacts(guid=guid, instance=instance)
        
        return success_response(
            data=result,
            message=f"获取联系人成功：内部联系人 {result.get('internal_count', 0)} 个，外部联系人 {result.get('external_count', 0)} 个"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取联系人失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"获取联系人失败: {str(e)}")


def _resolve_wecom_instance_by_guid(guid: str, db: Session):
    """根据 guid 解析实例并返回 (instance, WeComThirdPartyService)。"""
    instance_repo = WeComThirdPartyInstanceRepository(db)
    instance = instance_repo.get_by_guid(guid)
    if not instance:
        raise HTTPException(status_code=404, detail="实例不存在")
    if not instance.license_code:
        raise HTTPException(status_code=400, detail="实例缺少授权码")
    server_url = get_server_url_from_config(db)
    if not server_url:
        raise HTTPException(status_code=400, detail="服务器地址未配置")
    wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
    return instance, wecom_service


@router.post("/rooms/create", response_model=dict, summary="创建群")
async def create_wecom_room(
    request: WeComCreateRoomRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """创建企业微信群组。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.create_room(
            guid=request.guid,
            member_list=request.member_list,
            is_outer_room=request.is_outer_room,
            license_code=instance.license_code,
        )
        wecom_service.refresh_contact_cache(request.guid)
        return success_response(data=result, message="创建群成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"创建群失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"创建群失败: {str(e)}")


@router.post("/rooms/modify-remark", response_model=dict, summary="修改群备注")
async def modify_wecom_room_remark(
    request: WeComModifyRoomRemarkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """修改群备注（仅自己可见）。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.modify_room_remark_name(
            guid=request.guid,
            room_id=request.room_id,
            remark_name=request.remark_name,
            license_code=instance.license_code,
        )
        wecom_service.refresh_contact_cache(request.guid)
        return success_response(data=result, message="修改群备注成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"修改群备注失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"修改群备注失败: {str(e)}")


@router.post("/rooms/modify-name", response_model=dict, summary="修改群名称")
async def modify_wecom_room_name(
    request: WeComModifyRoomNameRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """修改群名称。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.modify_room_name(
            guid=request.guid,
            room_id=request.room_id,
            name=request.name,
            license_code=instance.license_code,
        )
        wecom_service.refresh_contact_cache(request.guid)
        return success_response(data=result, message="修改群名称成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"修改群名称失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"修改群名称失败: {str(e)}")


@router.post("/rooms/prohibit-change-name", response_model=dict, summary="禁止群改名")
async def prohibit_change_wecom_room_name(
    request: WeComProhibitChangeRoomNameRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """禁止或允许指定群被改名。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.prohibit_change_room_name(
            guid=request.guid,
            room_id=request.room_id,
            disable=request.disable,
            new_flag=request.new_flag,
            license_code=instance.license_code,
        )
        return success_response(data=result, message="禁止群改名设置成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"禁止群改名设置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"禁止群改名设置失败: {str(e)}")


@router.post("/rooms/qrcode", response_model=dict, summary="获取群二维码")
async def get_wecom_room_qrcode(
    request: WeComRoomIdRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read")),
):
    """获取群二维码。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.get_room_qrcode(
            guid=request.guid,
            room_id=request.room_id,
            license_code=instance.license_code,
        )
        return success_response(data=result, message="获取群二维码成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取群二维码失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"获取群二维码失败: {str(e)}")


@router.post("/rooms/batch-detail", response_model=dict, summary="批量获取群详情（含群成员）")
async def batch_get_wecom_room_detail(
    request: WeComBatchGetRoomDetailRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:read")),
):
    """批量获取群详情及群成员信息。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.batch_get_room_detail(
            guid=request.guid,
            room_id_list=request.room_id_list,
            license_code=instance.license_code,
        )
        return success_response(data=result, message="批量获取群详情成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"批量获取群详情失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"批量获取群详情失败: {str(e)}")


@router.post("/rooms/change-master", response_model=dict, summary="转让群主")
async def change_wecom_room_master(
    request: WeComChangeRoomMasterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """转让群主。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.change_room_master(
            guid=request.guid,
            room_id=request.room_id,
            new_owner_id=request.new_owner_id,
            license_code=instance.license_code,
        )
        wecom_service.refresh_contact_cache(request.guid)
        return success_response(data=result, message="转让群主成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"转让群主失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"转让群主失败: {str(e)}")


@router.post("/rooms/dismiss", response_model=dict, summary="解散群")
async def dismiss_wecom_room(
    request: WeComRoomIdRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write")),
):
    """解散群。"""
    try:
        instance, wecom_service = _resolve_wecom_instance_by_guid(request.guid, db)
        result = wecom_service.dismiss_room(
            guid=request.guid,
            room_id=request.room_id,
            license_code=instance.license_code,
        )
        wecom_service.refresh_contact_cache(request.guid)
        return success_response(data=result, message="解散群成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"解散群失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"解散群失败: {str(e)}")


def _normalize_at_user_ids(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [raw]
    return [str(item).strip() for item in items if str(item).strip()]


def _build_hyper_text_content(
    at_all: bool,
    at_user_ids: List[str],
    message: Optional[str],
) -> List[Dict[str, Any]]:
    content: List[Dict[str, Any]] = []
    if at_all:
        content.append({"subtype": 1, "text": "0"})
    else:
        for uid in at_user_ids:
            content.append({"subtype": 1, "text": uid})
    text = (message or "").strip()
    if text:
        content.append({"subtype": 0, "text": text})
    return content


def _extra_get(extra: Optional[Dict[str, Any]], *keys: str) -> Any:
    """从 extra 中取值，同时支持 snake_case 与 camelCase 键名。"""
    if not extra:
        return None
    for key in keys:
        if key in extra and extra[key] is not None:
            return extra[key]
        camel = key
        if "_" in key:
            parts = key.split("_")
            camel = parts[0] + "".join(p.capitalize() for p in parts[1:])
            if camel in extra and extra[camel] is not None:
                return extra[camel]
    return None


def _wecom_message_id(result: Optional[Dict[str, Any]]) -> str:
    if not result:
        return ""
    msg_id = result.get("msgId")
    if msg_id is not None and msg_id != "":
        return str(msg_id)
    msg_server_id = result.get("msgServerId")
    if msg_server_id is not None and msg_server_id != "":
        return str(msg_server_id)
    return ""


def _wecom_send_success_response(result: Optional[Dict[str, Any]]) -> dict:
    if result is None:
        raise HTTPException(status_code=500, detail="消息发送失败：返回结果为空")
    return success_response(
        data={"success": True, "message_id": _wecom_message_id(result)},
        message="消息发送成功",
    )


def _resolve_wecom_send_instance(config_id: int, db: Session):
    """解析 config_id 对应的已登录实例与企业微信服务。"""
    wechat_config = db.query(WeChatConfig).filter(
        WeChatConfig.id == config_id,
        WeChatConfig.account_type == "official",
    ).first()
    if not wechat_config:
        raise HTTPException(status_code=404, detail="未找到企业微信配置或配置不是企业微信类型")

    instance = db.query(WeComThirdPartyInstance).filter(
        WeComThirdPartyInstance.wecom_user_id == wechat_config.wxid,
        WeComThirdPartyInstance.status == 2,
    ).first()
    if not instance:
        raise HTTPException(
            status_code=400,
            detail="未找到已登录的企业微信实例，请先登录企业微信",
        )
    if not instance.license_code:
        raise HTTPException(status_code=400, detail="企业微信实例缺少授权码")

    server_url = get_server_url_from_config(db)
    if not server_url:
        raise HTTPException(status_code=400, detail="企业微信服务器地址未配置")

    wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
    return instance, wecom_service


def _require_extra_fields(message_type: str, extra: Optional[Dict[str, Any]], *fields: str) -> Dict[str, Any]:
    extra = extra or {}
    missing = [f for f in fields if _extra_get(extra, f) in (None, "")]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"消息类型 {message_type} 缺少 extra 字段: {', '.join(missing)}",
        )
    return extra


@router.post("/messages/send", response_model=dict, summary="发送消息到企业微信群组")
async def send_wecom_group_message(
    config_id: int = Body(..., description="企业微信配置ID"),
    group_id: str = Body(..., description="群组/会话ID（room id）"),
    message_type: str = Body("text", description="消息类型"),
    content: Optional[str] = Body(None, description="消息内容（text/image/voice/video 等）"),
    extra: Optional[Dict[str, Any]] = Body(None, description="按消息类型填写的专用参数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wecom_third_party:write"))
):
    """
    发送消息到指定的企业微信群组。

    支持 message_type: text, image, link, card, location, voice, video, hypertext, at
    """
    try:
        instance, wecom_service = _resolve_wecom_send_instance(config_id, db)
        guid = instance.guid
        license_code = instance.license_code
        msg_type = (message_type or "text").strip().lower()

        if msg_type == "text":
            if not content or not content.strip():
                raise HTTPException(status_code=400, detail="文本消息缺少 content")
            result = wecom_service.send_text_message(
                guid=guid,
                content=content,
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "image":
            file_path = (content or "").strip().replace("\\", os.sep)
            if not file_path:
                raise HTTPException(status_code=400, detail="图片消息缺少文件路径")
            result = wecom_service.send_image_message_by_file_name(
                guid=guid,
                filename_or_path=file_path,
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "link":
            _require_extra_fields(msg_type, extra, "title", "icon_url", "link_url", "desc")
            result = wecom_service.send_link_message(
                guid=guid,
                title=str(_extra_get(extra, "title")),
                icon_url=str(_extra_get(extra, "icon_url")),
                link_url=str(_extra_get(extra, "link_url")),
                desc=str(_extra_get(extra, "desc")),
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "card":
            _require_extra_fields(msg_type, extra, "shared_id")
            result = wecom_service.send_personal_card_message(
                guid=guid,
                shared_id=str(_extra_get(extra, "shared_id")),
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "location":
            _require_extra_fields(msg_type, extra, "title", "address", "latitude", "longitude")
            result = wecom_service.send_location_message(
                guid=guid,
                title=str(_extra_get(extra, "title")),
                address=str(_extra_get(extra, "address")),
                latitude=float(_extra_get(extra, "latitude")),
                longitude=float(_extra_get(extra, "longitude")),
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "voice":
            file_path = (content or "").strip().replace("\\", os.sep)
            if not file_path:
                raise HTTPException(status_code=400, detail="语音消息缺少文件路径")
            _require_extra_fields(msg_type, extra, "voice_time")
            voice_time_raw = _extra_get(extra, "voice_time")
            try:
                voice_time = int(voice_time_raw)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="voice_time 必须为整数（秒）")
            result = wecom_service.send_voice_message_by_file_name(
                guid=guid,
                filename_or_path=file_path,
                voice_time=voice_time,
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        if msg_type == "video":
            file_path = (content or "").strip().replace("\\", os.sep)
            if not file_path:
                raise HTTPException(status_code=400, detail="视频消息缺少文件路径")
            duration = int(_extra_get(extra, "duration") or 0)
            cover_image_size = int(_extra_get(extra, "cover_image_size") or 0)
            result = wecom_service.send_video_message_by_file_name(
                guid=guid,
                filename_or_path=file_path,
                to_id=group_id,
                license_code=license_code,
                cover_image_size=cover_image_size,
                duration=duration,
            )
            return _wecom_send_success_response(result)

        if msg_type in ("hypertext", "at"):
            hyper_content = _extra_get(extra, "content")
            if isinstance(hyper_content, list) and hyper_content:
                result = wecom_service.send_hyper_text_message(
                    guid=guid,
                    content=hyper_content,
                    to_id=group_id,
                    license_code=license_code,
                )
                return _wecom_send_success_response(result)

            at_all = bool(_extra_get(extra, "at_all"))
            at_user_ids = _normalize_at_user_ids(_extra_get(extra, "at_user_ids"))
            if not at_all and not at_user_ids:
                raise HTTPException(
                    status_code=400,
                    detail="hypertext/at 消息需 extra.content 数组，或 extra.at_all / extra.at_user_ids",
                )
            built = _build_hyper_text_content(at_all, at_user_ids, content)
            if not built:
                raise HTTPException(status_code=400, detail="hypertext/at 消息内容不能为空")
            result = wecom_service.send_hyper_text_message(
                guid=guid,
                content=built,
                to_id=group_id,
                license_code=license_code,
            )
            return _wecom_send_success_response(result)

        raise HTTPException(
            status_code=400,
            detail=(
                f"暂不支持的消息类型: {message_type}，"
                "支持 text, image, link, card, location, voice, video, hypertext, at"
            ),
        )
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=f"文件不存在: {e}")
    except Exception as e:
        logger.error(f"发送企业微信消息失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"发送消息失败: {str(e)}",
        )
