"""
微信API路由
"""
from typing import List, Optional, Dict, Any
import io
import threading
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status as http_status, Query, BackgroundTasks, Body, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from services.wechat_service import (
    WeChatService,
    WECHAT_SYSTEM_CONFIG_DEFAULTS,
    run_chat_session_catalog_sync_job,
)
from core.wechat_manager import get_wechat_service
from schemas.wechat import (
    GroupCreate, GroupUpdate, GroupInDB, GroupStats, GroupSearch,
    MessageSend, MessageSendResult, MessageBatch, MessageBatchResult,
    MessageSearch, MessageSearchResponse, MessageInDB, WeChatStatus, WeChatOperation,
    WeChatOperationResult, GroupSync, GroupSyncResult,
    WeChatConfigCreate, WeChatConfigUpdate, WeChatConfigInDB, WeChatConfigList,
    ChatSessionCatalog,
    ChatSessionCatalogSyncRequest,
    ChatSessionCatalogSyncStartedResponse,
    ChatSessionCatalogPatchRequest,
    GroupMessageSend, GroupMessageSendResult, MessageType,
    BroadcastConfigCreate, BroadcastConfigUpdate, BroadcastConfigInDB, BroadcastConfigList,
    BroadcastMessageSend, BroadcastMessageResult,
    WeChatSystemConfigCreate, WeChatSystemConfigUpdate, WeChatSystemConfigInDB,
    AutoAddFriendsRequest, AutoAddFriendsResponse,
    AutoAddFriendsConfigData, AutoAddFriendsConfigResponse, AutoAddFriendsConfigSaveRequest, AutoAddFriendsHistoryEntry,
    AutoAddFriendContactItem, AutoAddFriendsExcelImportResult, AutoAddFriendsTaskStatus,
    GroupAllMembersResponse
)
from models.wechat_group import WeChatConfig
from core.dependencies import get_current_user, require_wechat_read, require_wechat_write
from utils.response import success_response, error_response, pagination_response
from utils.wxauto_wrapper import wechat_wrapper
from utils.auto_add_friends_config_manager import get_auto_add_friends_config_manager
from services.auto_add_friends_runner import get_auto_add_friends_runner
from utils.auto_add_friends_excel import (
    create_template_bytes,
    parse_excel_bytes,
    validate_contacts,
)
from config.logging import api_logger
from utils.datetime_utc import parse_query_datetime

router = APIRouter()


def _background_send_message(message: MessageSend) -> None:
    try:
        get_wechat_service().send_message(message)
    except Exception as e:
        api_logger.error(f"异步发送消息失败: {e}", exc_info=True)


def _background_send_batch(batch: MessageBatch) -> None:
    try:
        get_wechat_service().send_batch_messages(batch)
    except Exception as e:
        api_logger.error(f"异步批量发送消息失败: {e}", exc_info=True)


# 微信连接管理

@router.get("/status", response_model=WeChatStatus)
async def get_wechat_status(
    current_user = Depends(get_current_user)
):
    """获取微信连接状态"""
    try:
        service = get_wechat_service()
        wechat_status = service.get_wechat_status()
        return wechat_status
    except Exception as e:
        api_logger.error(f"获取微信状态失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取微信状态失败"
        )


@router.post("/connect")
async def connect_wechat(
    config: Optional[WeChatConfigCreate] = None,
    current_user = Depends(require_wechat_write)
):
    """连接微信"""
    try:
        service = get_wechat_service()
        config_dict = config.dict() if config else None
        success = service.initialize_wechat(config_dict)
        
        if success:
            return success_response(data={"connected": True}, message="微信连接成功")
        else:
            return error_response(message="微信连接失败")
    except Exception as e:
        api_logger.error(f"连接微信失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/reconnect")
async def reconnect_wechat(
    current_user = Depends(require_wechat_write)
):
    """重新连接微信"""
    try:
        service = get_wechat_service()
        success = service.reconnect_wechat()
        
        if success:
            return success_response(data={"reconnected": True}, message="微信重连成功")
        else:
            return error_response(message="微信重连失败")
    except Exception as e:
        api_logger.error(f"重新连接微信失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/disconnect")
async def disconnect_wechat(
    current_user = Depends(require_wechat_write)
):
    """断开微信连接"""
    try:
        service = get_wechat_service()
        service.disconnect_wechat()
        return success_response(data={"disconnected": True}, message="微信断开连接成功")
    except Exception as e:
        api_logger.error(f"断开微信连接失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


# 聊天配置管理

@router.get("/groups")
async def get_groups(
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(20, ge=1, le=10000, description="每页数量"),
    enabled: Optional[str] = Query(None, description="是否启用过滤"),
    config_id: Optional[int] = Query(None, description="根据配置ID过滤"),
    group_name: Optional[str] = Query(None, description="根据群名模糊匹配过滤"),
    # 兼容前端传参：keyword 等价于 group_name 模糊搜索
    keyword: Optional[str] = Query(None, description="关键词，等价于 group_name 模糊搜索"),
    # 兼容前端传参：status=active|inactive 映射为 enabled True|False
    status: Optional[str] = Query(None, description="状态过滤: active|inactive"),
    auto_reply_enabled: Optional[bool] = Query(None, description="自动回复是否启用"),
    keyword_detection_enabled: Optional[bool] = Query(None, description="关键词检测是否启用"),
    faq_enabled: Optional[bool] = Query(None, description="FAQ是否启用"),
    llm_enabled: Optional[bool] = Query(None, description="LLM是否启用"),
    current_user = Depends(require_wechat_read)
):
    """获取群组列表"""
    try:
        service = get_wechat_service()
        
        # 计算skip
        skip = (page - 1) * size
        
        # 处理启用状态过滤
        processed_enabled = None
        if enabled is not None and str(enabled).strip():
            enabled_str = str(enabled).strip().lower()
            if enabled_str in ['true', '1', 'yes', 'on']:
                processed_enabled = True
            elif enabled_str in ['false', '0', 'no', 'off']:
                processed_enabled = False
        # 兼容 status=active|inactive
        if processed_enabled is None and status is not None and str(status).strip():
            status_str = str(status).strip().lower()
            if status_str in ['active', 'inactive']:
                processed_enabled = True if status_str == 'active' else False
        
        groups, total = service.get_groups(
            skip=skip,
            limit=size,
            enabled=processed_enabled,
            config_id=config_id,
            group_name=(group_name or keyword),
        )
        
        # 应用额外的过滤条件
        filtered_groups = []
        for group in groups:
            # 自动回复过滤
            if auto_reply_enabled is not None and group.auto_reply_enabled != auto_reply_enabled:
                continue
            # 关键词检测过滤
            if keyword_detection_enabled is not None and group.keyword_detection_enabled != keyword_detection_enabled:
                continue
            # FAQ过滤
            if faq_enabled is not None and group.faq_enabled != faq_enabled:
                continue
            # LLM过滤
            if llm_enabled is not None and group.llm_enabled != llm_enabled:
                continue
            filtered_groups.append(group)
        
        groups_data = [GroupInDB.from_orm(group) for group in filtered_groups]
        
        return {
            "code": 200,
            "message": "success",
            "data": {
                "groups": groups_data,
                "total": total,
                "page": page,
                "size": size,
                "has_next": (page * size) < total
            }
        }
    except Exception as e:
        api_logger.error(f"获取群组列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组列表失败"
        )


@router.get("/groups/export")
async def export_groups(
    config_id: Optional[int] = Query(None, description="配置ID，为空则导出所有配置的群组"),
    current_user = Depends(require_wechat_read)
):
    """导出聊天配置数据到Excel文件"""
    try:
        service = get_wechat_service()
        excel_data = service.export_groups_to_excel(config_id)
        
        # 生成文件名
        from datetime import datetime
        import urllib.parse
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"微信群组导出_{timestamp}.xlsx"
        
        # 对文件名进行URL编码以支持中文字符
        encoded_filename = urllib.parse.quote(filename.encode('utf-8'))
        
        # 返回文件流
        return StreamingResponse(
            io.BytesIO(excel_data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet; charset=utf-8"
            }
        )
        
    except Exception as e:
        api_logger.error(f"导出聊天配置数据失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"导出聊天配置数据失败: {str(e)}"
        )


@router.post("/groups/import")
async def import_groups(
    file: UploadFile = File(..., description="Excel文件"),
    overwrite: bool = Form(False, description="是否覆盖同名群组"),
    skip_errors: bool = Form(True, description="是否跳过错误行继续导入"),
    current_user = Depends(require_wechat_write)
):
    """从Excel文件导入聊天配置数据"""
    try:
        # 验证文件类型
        if not file.filename.lower().endswith(('.xlsx', '.xls')):
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="只支持Excel文件格式(.xlsx, .xls)"
            )
        
        service = get_wechat_service()
        
        # 读取文件内容
        file_content = await file.read()
        
        # 导入数据
        result = service.import_groups_from_excel(
            excel_data=file_content,
            overwrite=overwrite,
            skip_errors=skip_errors
        )
        
        return success_response(
            data=result,
            message=f"群组导入完成，成功 {result['success']} 个，失败 {result['failed']} 个，跳过 {result['skipped']} 个"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"导入聊天配置数据失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"导入聊天配置数据失败: {str(e)}"
        )


@router.get("/groups/{group_id}", response_model=GroupInDB)
async def get_group(
    group_id: int,
    current_user = Depends(require_wechat_read)
):
    """获取群组详情"""
    try:
        service = get_wechat_service()
        group = service.get_group(group_id)
        
        if not group:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        return GroupInDB.from_orm(group)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取群组详情失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组详情失败"
        )


@router.post("/groups", response_model=GroupInDB)
async def create_group(
    group_data: GroupCreate,
    current_user = Depends(require_wechat_write)
):
    """创建群组"""
    try:
        service = get_wechat_service()
        group = service.create_group(group_data)
        return GroupInDB.from_orm(group)
    except ValueError as e:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"创建群组失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建群组失败"
        )


@router.put("/groups/{group_id}", response_model=GroupInDB)
async def update_group(
    group_id: int,
    group_data: GroupUpdate,
    current_user = Depends(require_wechat_write)
):
    """更新群组"""
    try:
        service = get_wechat_service()
        group = service.update_group(group_id, group_data)
        
        if not group:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        return GroupInDB.from_orm(group)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新群组失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组失败"
        )


@router.put("/groups/{group_id}/auto-reply-config")
async def update_group_auto_reply_config(
    group_id: int,
    auto_reply_config: dict,
    current_user = Depends(require_wechat_write)
):
    """更新群组自动回复配置"""
    try:
        service = get_wechat_service()
        
        # 构建更新数据
        update_data = GroupUpdate(
            auto_reply_enabled=auto_reply_config.get("auto_reply_enabled"),
            keyword_detection_enabled=auto_reply_config.get("keyword_detection_enabled"),
            faq_enabled=auto_reply_config.get("faq_enabled"),
            llm_enabled=auto_reply_config.get("llm_enabled"),
            llm_prompt=auto_reply_config.get("llm_prompt"),
            knowledge_base=auto_reply_config.get("knowledge_base"),
            trigger_word=auto_reply_config.get("trigger_word"),
            context_config=auto_reply_config.get("context_config")
        )
        
        group = service.update_group(group_id, update_data)
        
        if not group:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        return GroupInDB.from_orm(group)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新群组自动回复配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组自动回复配置失败"
        )


@router.get("/groups/{group_id}/auto-reply-config")
async def get_group_auto_reply_config(
    group_id: int,
    current_user = Depends(require_wechat_read)
):
    """获取群组自动回复配置"""
    try:
        service = get_wechat_service()
        group = service.get_group(group_id)
        
        if not group:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        # 返回自动回复配置
        config = {
            "auto_reply_enabled": group.auto_reply_enabled,
            "keyword_detection_enabled": group.keyword_detection_enabled,
            "faq_enabled": group.faq_enabled,
            "llm_enabled": group.llm_enabled,
            "llm_prompt": group.llm_prompt,
            "knowledge_base": group.knowledge_base,
            "trigger_word": group.trigger_word,
            "context_config": group.context_config
        }
        
        return {
            "code": 200,
            "message": "success",
            "data": config
        }
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取群组自动回复配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组自动回复配置失败"
        )


@router.delete("/groups/{group_id}")
async def delete_group(
    group_id: int,
    current_user = Depends(require_wechat_write)
):
    """删除群组"""
    try:
        service = get_wechat_service()
        success = service.delete_group(group_id)
        
        if not success:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        return success_response(message="群组删除成功")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除群组失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除群组失败"
        )


@router.get("/groups-from-wechat")
async def get_groups_from_wechat(
    current_user = Depends(require_wechat_read)
):
    """从微信获取所有群组/私聊名称"""
    try:
        service = get_wechat_service()
        group_names = service.get_all_group_names_from_wechat()
        
        return success_response(
            data={"group_names": group_names},
            message=f"成功获取 {len(group_names)} 个群组/私聊名称"
        )
    except Exception as e:
        api_logger.error(f"从微信获取群组/私聊名称失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="从微信获取群组/私聊名称失败"
        )


@router.post("/groups-from-wechat/clear-cache")
async def clear_groups_cache(
    current_user = Depends(require_wechat_write)
):
    """清除群组/私聊名称缓存"""
    try:
        service = get_wechat_service()
        service.clear_group_names_cache()
        
        return success_response(
            message="群组/私聊名称缓存已清除"
        )
    except Exception as e:
        api_logger.error(f"清除群组/私聊名称缓存失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="清除群组/私聊名称缓存失败"
        )


@router.get("/groups/{group_name}/all-members", response_model=dict)
async def get_group_all_members(
    group_name: str,
    current_user = Depends(require_wechat_read)
):
    """获取指定群组的所有成员列表
    
    注意：此接口可能比较耗时，建议设置较长的超时时间（60-120秒）
    """
    try:
        # 检查微信是否连接
        if not wechat_wrapper._check_ready():
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="微信未连接，请先连接微信"
            )
        
        # 获取群组成员列表
        member_names = wechat_wrapper.get_group_members_by_name(group_name)
        
        return success_response(
            data={
                "group_name": group_name,
                "members": member_names,
                "total": len(member_names)
            },
            message=f"成功获取群组 {group_name} 的 {len(member_names)} 个成员"
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取群组 {group_name} 的成员列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"获取群组成员列表失败: {str(e)}"
        )


# @router.post("/groups/sync")
# async def sync_groups(
#     sync_config: Optional[GroupSync] = None,
#     background_tasks: BackgroundTasks = BackgroundTasks(),
#     current_user = Depends(require_wechat_write),
#     db: Session = Depends(get_db)
# ):
#     """同步群组信息"""
#     try:
#         service = WeChatService(db)
#         
#         # 执行同步（在后台任务中）
#         def sync_task():
#             try:
#                 service._sync_groups()
#                 api_logger.info("群组同步任务完成")
#             except Exception as e:
#                 api_logger.error(f"群组同步任务失败: {e}")
#         
#         background_tasks.add_task(sync_task)
#         
#         return success_response(message="群组同步任务已启动")
#     except Exception as e:
#         api_logger.error(f"启动群组同步失败: {e}")
#         raise HTTPException(
#             status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
#             detail="启动群组同步失败"
#         )


# @router.post("/groups/{group_id}/sync-members")
# async def sync_group_members(
#     group_id: str,
#     background_tasks: BackgroundTasks,
#     current_user = Depends(require_wechat_write),
#     db: Session = Depends(get_db)
# ):
#     """同步群成员"""
#     try:
#         service = WeChatService(db)
#         
#         # 执行同步（在后台任务中）
#         def sync_task():
#             try:
#                 success = service.sync_group_members(group_id)
#                 if success:
#                     api_logger.info(f"群成员同步任务完成: {group_id}")
#                 else:
#                     api_logger.error(f"群成员同步任务失败: {group_id}")
#             except Exception as e:
#                 api_logger.error(f"群成员同步任务异常: {e}")
#         
#         background_tasks.add_task(sync_task)
#         
#         return success_response(message="群成员同步任务已启动")
#     except Exception as e:
#         api_logger.error(f"启动群成员同步失败: {e}")
#         raise HTTPException(
#             status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
#             detail="启动群成员同步失败"
#         )


# 消息管理

@router.post("/messages/send", response_model=MessageSendResult)
async def send_message(
    message: MessageSend,
    background_tasks: BackgroundTasks,
    async_send: bool = Query(False, description="为 true 时后台异步发送，立即返回受理结果"),
    current_user = Depends(require_wechat_write)
):
    """发送消息"""
    try:
        if async_send:
            background_tasks.add_task(_background_send_message, message.model_copy(deep=True))
            return MessageSendResult(
                success=True,
                message_id=None,
                error=None,
                timestamp=datetime.now(),
            )
        service = get_wechat_service()
        result = service.send_message(message)
        return result
    except Exception as e:
        api_logger.error(f"发送消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="发送消息失败"
        )

@router.post("/message/send-to-group", response_model=GroupMessageSendResult)
async def send_msg_to_group(
    key: str = Query(..., description="聊天配置ID"),
    message: GroupMessageSend = Body(...)
):
    """发送消息到指定群组（无需认证）"""
    api_logger.info(f"=== 开始发送群组消息 ===")
    api_logger.info(f"请求参数 - key: {key}")
    api_logger.info(f"请求参数 - message: {message}")
    
    try:
        # 1. 通过key查找对应的微信群组
        api_logger.info(f"步骤1: 通过key '{key}' 查找微信群组")
        service = get_wechat_service()
        api_logger.info(f"微信服务实例获取成功: {type(service)}")
        
        group = service.get_group_by_wechat_id(key)
        api_logger.info(f"群组查询结果: {group}")
        
        if not group:
            api_logger.warning(f"未找到聊天配置ID为 {key} 的微信群组")
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail=f"未找到聊天配置ID为 {key} 的微信群组"
            )
        
        api_logger.info(f"群组信息: ID={getattr(group, 'id', 'N/A')}, 名称={getattr(group, 'name', 'N/A')}")
        
        # 2. 验证消息类型和内容
        api_logger.info(f"步骤2: 验证消息类型和内容")
        api_logger.info(f"消息类型: {message.msgtype}")
        api_logger.info(f"消息文本内容: {message.text}")
        
        if message.msgtype != "text":
            api_logger.warning(f"不支持的消息类型: {message.msgtype}")
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="目前只支持文本消息类型"
            )
        
        if not message.text or "content" not in message.text:
            api_logger.warning(f"消息内容验证失败: text={message.text}")
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="文本消息必须包含content字段"
            )
        
        # 3. 构建MessageSend对象
        api_logger.info(f"步骤3: 构建MessageSend对象")
        content = message.text["content"]
        mentioned_list = message.text.get("mentioned_list", [])
        mentioned_mobile_list = message.text.get("mentioned_mobile_list", [])
        
        api_logger.info(f"消息内容: {content}")
        api_logger.info(f"@用户列表: {mentioned_list}")
        api_logger.info(f"@手机号列表: {mentioned_mobile_list}")
        
        # 处理@用户
        at_users = []
        if mentioned_list:
            at_users.extend(mentioned_list)
        if mentioned_mobile_list:
            at_users.extend(mentioned_mobile_list)
        
        api_logger.info(f"合并后的@用户列表: {at_users}")
        
        # 创建MessageSend对象
        message_send = MessageSend(
            chat_id=key,  # 使用key作为chat_id
            content=content,
            message_type=MessageType.TEXT,
            at_users=at_users
        )
        
        api_logger.info(f"MessageSend对象创建成功: {message_send}")
        api_logger.info(f"MessageSend详情 - chat_id: {message_send.chat_id}")
        api_logger.info(f"MessageSend详情 - content: {message_send.content}")
        api_logger.info(f"MessageSend详情 - message_type: {message_send.message_type}")
        api_logger.info(f"MessageSend详情 - at_users: {message_send.at_users}")
        
        # 4. 调用微信服务发送消息
        api_logger.info(f"步骤4: 调用微信服务发送消息")
        api_logger.info(f"开始调用 service.send_message()")
        
        result = service.send_message(message_send)
        
        api_logger.info(f"微信服务发送消息完成")
        api_logger.info(f"发送结果: {result}")
        api_logger.info(f"发送成功: {result.success}")
        api_logger.info(f"消息ID: {result.message_id}")
        api_logger.info(f"错误信息: {result.error}")
        api_logger.info(f"时间戳: {result.timestamp}")
        
        response = GroupMessageSendResult(
            success=result.success,
            message_id=result.message_id,
            error=result.error,
            timestamp=result.timestamp
        )
        
        api_logger.info(f"响应对象创建成功: {response}")
        api_logger.info(f"=== 群组消息发送完成 ===")
        
        return response
        
    except HTTPException as he:
        api_logger.error(f"HTTP异常: {he.status_code} - {he.detail}")
        raise
    except Exception as e:
        api_logger.error(f"发送群组消息失败: {e}")
        api_logger.error(f"异常类型: {type(e)}")
        api_logger.error(f"异常详情: {str(e)}")
        import traceback
        api_logger.error(f"异常堆栈: {traceback.format_exc()}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="发送群组消息失败"
        )


@router.post("/messages/send-batch", response_model=MessageBatchResult)
async def send_batch_messages(
    batch: MessageBatch,
    background_tasks: BackgroundTasks,
    async_send: bool = Query(False, description="为 true 时后台异步发送，立即返回受理结果"),
    current_user = Depends(require_wechat_write)
):
    """批量发送消息"""
    try:
        total = len(batch.messages)
        if async_send:
            background_tasks.add_task(_background_send_batch, batch.model_copy(deep=True))
            now = datetime.now()
            accepted = [
                MessageSendResult(success=True, message_id=None, error=None, timestamp=now)
                for _ in batch.messages
            ]
            return MessageBatchResult(
                total=total,
                success=total,
                failed=0,
                results=accepted,
            )
        service = get_wechat_service()
        results = service.send_batch_messages(batch)

        success_count = sum(1 for r in results if r.success)
        failed_count = total - success_count

        return MessageBatchResult(
            total=total,
            success=success_count,
            failed=failed_count,
            results=results
        )
    except Exception as e:
        api_logger.error(f"批量发送消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="批量发送消息失败"
        )


@router.get("/messages", response_model=dict)
async def get_messages(
    chat_id: Optional[str] = Query(None, description="聊天ID过滤"),
    config_id: Optional[int] = Query(None, description="微信配置ID，用于区分不同微信账号"),
    message_type: Optional[str] = Query(None, description="消息类型过滤"),
    direction: Optional[str] = Query(None, description="消息方向过滤(incoming|outgoing|received|sent)"),
    start_time: Optional[datetime] = Query(None, description="开始时间"),
    end_time: Optional[datetime] = Query(None, description="结束时间"),
    page: Optional[int] = Query(None, ge=1, description="页码"),
    page_size: Optional[int] = Query(None, ge=1, le=100, description="每页大小"),
    skip: Optional[int] = Query(None, ge=0, description="跳过数量（向后兼容）"),
    limit: Optional[int] = Query(None, ge=1, le=100, description="返回数量（向后兼容）"),
    current_user = Depends(require_wechat_read)
):
    """获取消息列表（支持分页）"""
    try:
        # 处理分页参数：优先使用 page/page_size，如果没有则使用 skip/limit（向后兼容）
        if page is not None and page_size is not None:
            # 使用新的分页参数
            skip_value = (page - 1) * page_size
            limit_value = page_size
            current_page = page
            current_page_size = page_size
        elif skip is not None and limit is not None:
            # 向后兼容：使用 skip/limit，计算 page
            skip_value = skip
            limit_value = limit
            current_page = (skip // limit) + 1 if limit > 0 else 1
            current_page_size = limit
        else:
            # 默认值
            skip_value = 0
            limit_value = 20
            current_page = 1
            current_page_size = 20
        
        normalized_direction = direction
        if direction:
            lower_direction = direction.lower()
            if lower_direction == "received":
                normalized_direction = "incoming"
            elif lower_direction == "sent":
                normalized_direction = "outgoing"

        start_time = parse_query_datetime(start_time)
        end_time = parse_query_datetime(end_time)

        service = get_wechat_service()
        messages, total = service.get_messages(
            chat_id=chat_id,
            config_id=config_id,
            message_type=message_type,
            direction=normalized_direction,
            start_time=start_time,
            end_time=end_time,
            skip=skip_value,
            limit=limit_value
        )
        
        messages_data = []
        for msg in messages:
            # Convert WeChatMessage to MessageInDB format
            message_data = {
                "id": msg.id,
                "content": msg.content,
                "message_type": msg.message_type,
                "chat_id": msg.receiver_id,  # Use receiver_id as chat_id
                "chat_name": msg.sender_name,  # Use sender_name as chat_name for now
                "chat_type": "friend" if not msg.group_id else "group",  # Determine chat type based on group_id
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "timestamp": msg.timestamp,
                "direction": msg.direction,
                "processed": msg.processed,
                "reply_message_id": msg.reply_message_id,
                "extra_data": {},
                "created_at": msg.created_at.isoformat() if msg.created_at else "",
                "updated_at": msg.updated_at.isoformat() if msg.updated_at else ""
            }
            messages_data.append(MessageInDB(**message_data))
        
        # 返回分页响应
        return pagination_response(
            list_data=messages_data,
            total=total,
            page=current_page,
            page_size=current_page_size
        )
    except Exception as e:
        api_logger.error(f"获取消息列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取消息列表失败"
        )


@router.post("/messages/export")
async def export_messages(
    search_request: MessageSearch,
    current_user = Depends(require_wechat_read)
):
    """导出聊天消息到Excel文件"""
    try:
        service = get_wechat_service()
        excel_data = service.export_messages_to_excel(search_request, export_max_rows=10000)

        import urllib.parse
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"聊天消息导出_{timestamp}.xlsx"
        encoded_filename = urllib.parse.quote(filename.encode("utf-8"))

        return StreamingResponse(
            io.BytesIO(excel_data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet; charset=utf-8"
            }
        )
    except ValueError as e:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"导出聊天消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"导出聊天消息失败: {str(e)}"
        )


@router.post("/messages/search", response_model=MessageSearchResponse)
async def search_messages(
    search_request: MessageSearch,
    current_user = Depends(require_wechat_read)
):
    """搜索消息"""
    try:
        service = get_wechat_service()
        messages, total = service.search_messages(search_request)
        
        messages_data = []
        for msg in messages:
            # Convert WeChatMessage to MessageInDB format
            message_data = {
                "id": msg.id,
                "content": msg.content,
                "message_type": msg.message_type,
                "chat_id": msg.receiver_id,  # Use receiver_id as chat_id
                "chat_name": msg.sender_name,  # Use sender_name as chat_name for now
                "chat_type": "friend" if not msg.group_id else "group",  # Determine chat type based on group_id
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "timestamp": msg.timestamp,
                "direction": msg.direction,
                "processed": msg.processed,
                "reply_message_id": msg.reply_message_id,
                "extra_data": {},
                "created_at": msg.created_at.isoformat() if msg.created_at else "",
                "updated_at": msg.updated_at.isoformat() if msg.updated_at else ""
            }
            messages_data.append(MessageInDB(**message_data))
        
        return MessageSearchResponse(messages=messages_data, total=total)
    except Exception as e:
        api_logger.error(f"搜索消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="搜索消息失败"
        )


@router.delete("/messages/{message_id}")
async def delete_message(
    message_id: int,
    current_user = Depends(require_wechat_write)
):
    """删除指定消息"""
    try:
        service = get_wechat_service()
        success = service.delete_message(message_id)
        
        if success:
            return {"message": "消息删除成功", "message_id": message_id}
        else:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="消息不存在或删除失败"
            )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除消息失败"
        )


@router.post("/messages/batch-delete")
async def delete_messages_batch(
    message_ids: List[int] = Body(..., description="消息ID列表"),
    current_user = Depends(require_wechat_write)
):
    """批量删除消息"""
    try:
        if not message_ids:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="消息ID列表不能为空"
            )
        
        service = get_wechat_service()
        result = service.delete_messages(message_ids)
        
        if result["success"]:
            return success_response(
                data={
                    "deleted_count": result["deleted_count"],
                    "failed_count": result["failed_count"],
                    "failed_ids": result["failed_ids"]
                },
                message=result["message"]
            )
        else:
            raise HTTPException(
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=result["message"]
            )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"批量删除消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"批量删除消息失败: {str(e)}"
        )


# 配置管理

@router.get("/configs/", response_model=WeChatConfigList)
async def get_wechat_configs(
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(10, ge=1, le=100, description="每页数量"),
    status: Optional[str] = Query(None, description="状态过滤"),
    account_type: Optional[str] = Query(None, description="账号类型过滤: personal|official"),
    current_user = Depends(require_wechat_read)
):
    """获取微信配置列表"""
    try:
        service = get_wechat_service()
        configs = service.get_configs(page=page, size=size, status=status, account_type=account_type)
        return configs
    except Exception as e:
        api_logger.error(f"获取微信配置列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取微信配置列表失败"
        )


@router.post("/configs/", response_model=WeChatConfigInDB)
async def create_wechat_config(
    config: WeChatConfigCreate,
    current_user = Depends(require_wechat_write)
):
    """创建微信配置"""
    try:
        service = get_wechat_service()
        created_config = service.create_config(config)
        return created_config
    except Exception as e:
        api_logger.error(f"创建微信配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建微信配置失败"
        )


@router.get("/configs/{config_id}", response_model=WeChatConfigInDB)
async def get_wechat_config(
    config_id: int,
    current_user = Depends(require_wechat_read)
):
    """获取微信配置详情"""
    try:
        service = get_wechat_service()
        config = service.get_config_by_id(config_id)
        
        if not config:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="微信配置不存在"
            )
        
        return config
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取微信配置详情失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取微信配置详情失败"
        )


@router.get("/configs/{config_id}/chat-session-catalog", response_model=ChatSessionCatalog)
async def get_chat_session_catalog(
    config_id: int,
    current_user=Depends(require_wechat_read),
):
    """读取数据库中缓存的微信会话目录（不访问微信客户端）。"""
    try:
        service = get_wechat_service()
        return service.get_chat_session_catalog(config_id)
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        api_logger.error(f"获取会话目录失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取会话目录失败",
        )


@router.post(
    "/configs/{config_id}/chat-session-catalog/sync",
    response_model=ChatSessionCatalogSyncStartedResponse,
)
async def sync_chat_session_catalog(
    config_id: int,
    body: ChatSessionCatalogSyncRequest = Body(),
    current_user=Depends(require_wechat_write),
):
    """在独立线程中执行耗时会话目录同步；HTTP 立即返回，完成后请 GET 刷新缓存。"""
    try:
        service = get_wechat_service()
        service.validate_chat_session_catalog_sync_request(config_id)
        payload = body.model_dump()
        threading.Thread(
            target=run_chat_session_catalog_sync_job,
            args=(config_id, payload),
            name=f"chat-session-catalog-sync-{config_id}",
            daemon=True,
        ).start()
        if body.source == "contacts":
            mode_label = "通讯录"
            hint = "通讯录联系人同步已在后台开始，耗时可能较长；完成后请点击「刷新缓存」加载最新目录。"
        else:
            mode_label = "全量" if body.mode == "full" else "增量"
            hint = f"{mode_label}同步已在后台开始，耗时可能较长；完成后请点击「刷新缓存」加载最新会话目录。"
        return ChatSessionCatalogSyncStartedResponse(
            status="accepted",
            message=hint,
            mode=body.mode,
            source=body.source,
        )
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        api_logger.error(f"排队会话目录同步失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="排队会话目录同步失败",
        )


@router.patch("/configs/{config_id}/chat-session-catalog", response_model=ChatSessionCatalog)
async def patch_chat_session_catalog_tags(
    config_id: int,
    body: ChatSessionCatalogPatchRequest,
    current_user=Depends(require_wechat_write),
):
    """更新会话目录中的标签，或从目录删除会话条目（不访问微信）。"""
    try:
        service = get_wechat_service()
        return service.patch_chat_session_catalog_tags(config_id, body)
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        api_logger.error(f"更新会话标签失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新会话标签失败",
        )


@router.put("/configs/{config_id}", response_model=WeChatConfigInDB)
async def update_wechat_config(
    config_id: int,
    config: WeChatConfigUpdate,
    current_user = Depends(require_wechat_write)
):
    """更新微信配置"""
    try:
        service = get_wechat_service()
        updated_config = service.update_config_by_id(config_id, config)
        
        if not updated_config:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="微信配置不存在"
            )
        
        return updated_config
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新微信配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新微信配置失败"
        )


@router.delete("/configs/{config_id}")
async def delete_wechat_config(
    config_id: int,
    current_user = Depends(require_wechat_write)
):
    """删除微信配置"""
    try:
        service = get_wechat_service()
        success = service.delete_config_by_id(config_id)
        
        if not success:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="微信配置不存在"
            )
        
        return {"code": 200, "message": "微信配置删除成功", "data": None}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除微信配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除微信配置失败"
        )


# 统计分析

@router.get("/stats", response_model=GroupStats)
async def get_group_stats(
    config_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    account_type: Optional[str] = Query(
        None, description="账号类型过滤: personal|official|xianyu"
    ),
    current_user = Depends(require_wechat_read),
):
    """获取群组统计"""
    try:
        from utils.datetime_utc import resolve_stats_date_range

        allowed_types = {"personal", "official", "xianyu"}
        if account_type is not None and account_type not in allowed_types:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail=f"account_type 无效，允许: {', '.join(sorted(allowed_types))}",
            )

        service = get_wechat_service()
        if config_id is not None and account_type is not None:
            config = service.db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
            if config is None:
                raise HTTPException(
                    status_code=http_status.HTTP_404_NOT_FOUND,
                    detail="微信配置不存在",
                )
            if config.account_type != account_type:
                raise HTTPException(
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                    detail="config_id 与 account_type 不匹配",
                )

        start, end = resolve_stats_date_range(start_date, end_date)
        stats = service.get_group_stats(
            config_id=config_id,
            start=start,
            end=end,
            account_type=account_type,
        )
        return stats
    except Exception as e:
        api_logger.error(f"获取群组统计失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组统计失败"
        )


# 系统操作

@router.post("/operations", response_model=WeChatOperationResult)
async def execute_operation(
    operation: WeChatOperation,
    current_user = Depends(require_wechat_write)
):
    """执行微信操作"""
    try:
        service = get_wechat_service()
        
        # 根据操作类型执行不同的操作
        if operation.operation == "toggle_auto_reply":
            enabled = operation.params.get("enabled", True)
            service.toggle_auto_reply(enabled)
            result = WeChatOperationResult(
                success=True,
                result={"auto_reply_enabled": enabled},
                timestamp=datetime.now()
            )
        elif operation.operation == "heartbeat":
            from utils.wxauto_wrapper import wechat_wrapper
            success = wechat_wrapper.heartbeat()
            result = WeChatOperationResult(
                success=success,
                result={"heartbeat": success},
                timestamp=datetime.now()
            )
        else:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail=f"不支持的操作类型: {operation.operation}"
            )
        
        return result
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"执行微信操作失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="执行微信操作失败"
        )


# 群发配置管理

@router.get("/broadcast-configs")
async def get_broadcast_configs(
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(20, ge=1, le=100, description="每页数量"),
    config_id: Optional[int] = Query(None, description="根据配置ID过滤"),
    name: Optional[str] = Query(None, description="根据名称模糊匹配过滤"),
    status: Optional[str] = Query(None, description="状态过滤"),
    group_name: Optional[str] = Query(None, description="目标群组名子串，匹配任一群组名（模糊）"),
    current_user = Depends(require_wechat_read)
):
    """获取群发配置列表"""
    try:
        service = get_wechat_service()
        
        # 计算skip
        skip = (page - 1) * size
        
        configs, total = service.get_broadcast_configs(
            skip=skip,
            limit=size,
            config_id=config_id,
            name=name,
            status=status,
            group_name=group_name
        )
        
        configs_data = [BroadcastConfigInDB.from_orm(config) for config in configs]
        
        return {
            "code": 200,
            "message": "success",
            "data": {
                "configs": configs_data,
                "total": total,
                "page": page,
                "size": size,
                "has_next": (page * size) < total
            }
        }
    except Exception as e:
        api_logger.error(f"获取群发配置列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群发配置列表失败"
        )


@router.post("/broadcast-configs", response_model=BroadcastConfigInDB)
async def create_broadcast_config(
    config_data: BroadcastConfigCreate,
    current_user = Depends(require_wechat_write)
):
    """创建群发配置"""
    try:
        service = get_wechat_service()
        config = service.create_broadcast_config(config_data)
        return BroadcastConfigInDB.from_orm(config)
    except ValueError as e:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"创建群发配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建群发配置失败"
        )


@router.get("/broadcast-configs/{config_id}", response_model=BroadcastConfigInDB)
async def get_broadcast_config(
    config_id: int,
    current_user = Depends(require_wechat_read)
):
    """获取群发配置详情"""
    try:
        service = get_wechat_service()
        config = service.get_broadcast_config(config_id)
        
        if not config:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群发配置不存在"
            )
        
        return BroadcastConfigInDB.from_orm(config)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取群发配置详情失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群发配置详情失败"
        )


@router.put("/broadcast-configs/{config_id}", response_model=BroadcastConfigInDB)
async def update_broadcast_config(
    config_id: int,
    config_data: BroadcastConfigUpdate,
    current_user = Depends(require_wechat_write)
):
    """更新群发配置"""
    try:
        service = get_wechat_service()
        config = service.update_broadcast_config(config_id, config_data)
        
        if not config:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群发配置不存在"
            )
        
        return BroadcastConfigInDB.from_orm(config)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新群发配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群发配置失败"
        )


@router.delete("/broadcast-configs/{config_id}")
async def delete_broadcast_config(
    config_id: int,
    current_user = Depends(require_wechat_write)
):
    """删除群发配置"""
    try:
        service = get_wechat_service()
        success = service.delete_broadcast_config(config_id)
        
        if not success:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="群发配置不存在"
            )
        
        return success_response(message="群发配置删除成功")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除群发配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除群发配置失败"
        )


# 群发消息

@router.post("/broadcast-message", response_model=BroadcastMessageResult)
async def send_broadcast_message(
    message_data: BroadcastMessageSend,
    current_user = Depends(require_wechat_write)
):
    """发送群发消息"""
    try:
        service = get_wechat_service()
        result = service.send_broadcast_message(message_data)
        return result
    except Exception as e:
        api_logger.error(f"发送群发消息失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="发送群发消息失败"
        )

@router.get("/message-save-stats", response_model=Dict[str, Any])
async def get_message_save_stats():
    """获取消息保存统计信息"""
    try:
        from services.message_save_service import message_save_service
        stats = message_save_service.get_save_stats()
        return success_response(data=stats)
    except Exception as e:
        api_logger.error(f"获取消息保存统计失败: {e}")
        return error_response(message="获取消息保存统计失败")


@router.post("/flush-all-caches", response_model=Dict[str, Any])
async def flush_all_caches():
    """刷新所有消息保存缓存"""
    try:
        from services.message_save_service import message_save_service
        message_save_service.flush_all_caches()
        return success_response(data={"message": "所有缓存已刷新"})
    except Exception as e:
        api_logger.error(f"刷新所有缓存失败: {e}")
        return error_response(message="刷新所有缓存失败")


# 微信系统配置管理

@router.get("/system-config")
async def get_wechat_system_config(
    current_user = Depends(require_wechat_read)
):
    """获取微信系统配置"""
    try:
        service = get_wechat_service()
        config = service.get_system_config()
        
        if not config:
            # 如果没有配置，返回默认配置
            config_data = WeChatSystemConfigInDB(
                id=1,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
                **WECHAT_SYSTEM_CONFIG_DEFAULTS
            )
        else:
            config_data = config
        
        return success_response(data=config_data.dict())
    except Exception as e:
        api_logger.error(f"获取微信系统配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取微信系统配置失败"
        )


@router.put("/system-config")
async def update_wechat_system_config(
    config_data: WeChatSystemConfigUpdate,
    current_user = Depends(require_wechat_write)
):
    """更新微信系统配置"""
    try:
        service = get_wechat_service()
        config = service.update_system_config(config_data)
        
        if not config:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="微信系统配置不存在"
            )
        
        # 同步更新wechat_wrapper的配置
        try:
            # 将数据库模型转换为字典格式，用于更新wrapper配置
            wrapper_config = {
                'timeout': config.timeout,
                'retry_times': config.retry_times,
                'retry_delay': config.retry_delay,
                'auto_send_delay_min': config.auto_send_delay_min,
                'auto_send_delay_max': config.auto_send_delay_max,
                'auto_accept_friend': config.auto_accept_friend,
                'auto_accept_friend_set_remark': config.auto_accept_friend_set_remark,
                'auto_accept_friend_remark_template': config.auto_accept_friend_remark_template,
                'auto_accept_friend_set_tags': config.auto_accept_friend_set_tags,
                'auto_accept_friend_tags': config.auto_accept_friend_tags,
                'auto_accept_friend_send_messages': config.auto_accept_friend_send_messages,
                'auto_accept_friend_messages': config.auto_accept_friend_messages,
                'auto_join_group': config.auto_join_group,
                'save_images': config.save_images,
                'save_files': config.save_files,
                'extract_text_from_images': config.extract_text_from_images,
                'image_save_path': config.image_save_path,
                'file_save_path': config.file_save_path,
                'monitor_all_groups': config.monitor_all_groups,
                'monitor_excluded_groups': config.monitor_excluded_groups,
                'monitor_muted_groups': config.monitor_muted_groups,
                'monitor_only_groups': config.monitor_only_groups,
                'new_messages_polling_interval': config.new_messages_polling_interval,
                'manual_takeover_command': config.manual_takeover_command,
                'manual_takeover_close_message': config.manual_takeover_close_message,
                'manual_takeover_open_message': config.manual_takeover_open_message,
            }
            wechat_wrapper.update_config(wrapper_config)
            api_logger.info("wechat_wrapper配置已同步更新")
        except Exception as e:
            api_logger.error(f"同步更新wechat_wrapper配置失败: {e}")
            # 不影响主流程，只记录错误
        
        return success_response(data=config.dict(), message="系统配置更新成功")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新微信系统配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新微信系统配置失败"
        )


@router.post("/system-config/reset")
async def reset_wechat_system_config(
    current_user = Depends(require_wechat_write)
):
    """重置微信系统配置为默认值"""
    try:
        service = get_wechat_service()
        config = service.reset_system_config()
        
        # 同步更新wechat_wrapper的配置
        try:
            # 将数据库模型转换为字典格式，用于更新wrapper配置
            wrapper_config = {
                'timeout': config.timeout,
                'retry_times': config.retry_times,
                'retry_delay': config.retry_delay,
                'auto_send_delay_min': config.auto_send_delay_min,
                'auto_send_delay_max': config.auto_send_delay_max,
                'auto_accept_friend': config.auto_accept_friend,
                'auto_accept_friend_set_remark': config.auto_accept_friend_set_remark,
                'auto_accept_friend_remark_template': config.auto_accept_friend_remark_template,
                'auto_accept_friend_set_tags': config.auto_accept_friend_set_tags,
                'auto_accept_friend_tags': config.auto_accept_friend_tags,
                'auto_accept_friend_send_messages': config.auto_accept_friend_send_messages,
                'auto_accept_friend_messages': config.auto_accept_friend_messages,
                'auto_join_group': config.auto_join_group,
                'save_images': config.save_images,
                'save_files': config.save_files,
                'extract_text_from_images': config.extract_text_from_images,
                'image_save_path': config.image_save_path,
                'file_save_path': config.file_save_path,
                'monitor_all_groups': config.monitor_all_groups,
                'monitor_excluded_groups': config.monitor_excluded_groups,
                'monitor_muted_groups': config.monitor_muted_groups,
                'monitor_only_groups': config.monitor_only_groups,
                'new_messages_polling_interval': config.new_messages_polling_interval,
                'manual_takeover_command': config.manual_takeover_command,
                'manual_takeover_close_message': config.manual_takeover_close_message,
                'manual_takeover_open_message': config.manual_takeover_open_message,
            }
            wechat_wrapper.update_config(wrapper_config)
            api_logger.info("wechat_wrapper配置已同步重置为默认值")
        except Exception as e:
            api_logger.error(f"同步重置wechat_wrapper配置失败: {e}")
            # 不影响主流程，只记录错误
        
        return success_response(
            data=config.dict(),
            message="微信系统配置已重置为默认值"
        )
    except Exception as e:
        api_logger.error(f"重置微信系统配置失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="重置微信系统配置失败"
        )


# 自动添加好友

def _resolve_auto_add_contacts(request_data: AutoAddFriendsRequest) -> List[Dict[str, Any]]:
    if request_data.contacts:
        return [c.model_dump() for c in request_data.contacts]
    return [
        {
            "identifier": item,
            "remark": "",
            "tags": "",
            "greeting_message": "",
        }
        for item in request_data.identifiers
    ]


@router.get("/auto-add-friends/excel-template", summary="下载自动添加好友 Excel 模板")
async def download_auto_add_friends_excel_template(
    current_user=Depends(require_wechat_read),
):
    """下载批量添加好友 Excel 模板"""
    try:
        excel_data = create_template_bytes()
        return StreamingResponse(
            io.BytesIO(excel_data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="auto_add_friends_template.xlsx"'
            },
        )
    except Exception as e:
        api_logger.error(f"生成自动添加好友 Excel 模板失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"生成 Excel 模板失败: {str(e)}",
        )


@router.post("/auto-add-friends/excel-import", response_model=dict, summary="Excel 导入自动添加好友联系人")
async def import_auto_add_friends_excel(
    file: UploadFile = File(...),
    current_user=Depends(require_wechat_write),
):
    """上传 Excel 并解析联系人列表"""
    try:
        if not file.filename:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="未选择文件",
            )
        content = await file.read()
        raw_contacts = parse_excel_bytes(content)
        validation = validate_contacts(raw_contacts)
        contacts = [AutoAddFriendContactItem(**item) for item in raw_contacts]
        result = AutoAddFriendsExcelImportResult(
            total_rows=validation["total_rows"],
            valid_rows=validation["valid_rows"],
            contacts=contacts,
            errors=validation["errors"],
            warnings=validation["warnings"],
        )
        return success_response(
            message="Excel 解析完成",
            data=result.model_dump(),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"导入自动添加好友 Excel 失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"导入 Excel 失败: {str(e)}",
        )


@router.post("/auto-add-friends")
async def auto_add_friends(
    request_data: AutoAddFriendsRequest,
    current_user = Depends(require_wechat_write)
):
    """自动添加好友（后台任务调度执行）"""
    try:
        if not wechat_wrapper.wx:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="微信未连接，请先连接微信"
            )

        contacts = _resolve_auto_add_contacts(request_data)
        runner = get_auto_add_friends_runner()

        time_windows = [
            w.model_dump() for w in request_data.time_windows
        ]
        if not time_windows:
            config_manager = get_auto_add_friends_config_manager()
            time_windows = config_manager.get_config().get("time_windows") or []

        snapshot = {
            "add_mode": request_data.add_mode,
            "groups": request_data.groups,
            "identifiers": request_data.identifiers,
            "contacts": contacts,
            "greeting_message": request_data.greeting_message,
            "excluded_contacts": request_data.excluded_contacts,
            "interval_seconds": request_data.interval_seconds,
            "time_windows": time_windows,
        }

        try:
            runner.start(snapshot)
        except ValueError as e:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail=str(e),
            )

        response_data = {
            "task_started": True,
            "add_mode": request_data.add_mode,
        }
        if request_data.add_mode == "phone":
            response_data["contacts_count"] = len(contacts)
        else:
            response_data["groups_count"] = len(request_data.groups)

        return success_response(
            message="自动添加好友任务已启动",
            data=response_data
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"启动自动添加好友任务失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"启动自动添加好友任务失败: {str(e)}"
        )


@router.get("/auto-add-friends/status", response_model=dict, summary="获取自动添加好友任务状态")
async def get_auto_add_friends_status(
    current_user = Depends(require_wechat_read)
):
    """获取当前自动添加好友任务运行状态"""
    try:
        runner = get_auto_add_friends_runner()
        status_data = runner.get_status()
        return success_response(
            data=AutoAddFriendsTaskStatus(**status_data).model_dump(),
            message="获取任务状态成功",
        )
    except Exception as e:
        api_logger.error(f"获取自动添加好友任务状态失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"获取任务状态失败: {str(e)}",
        )


@router.post("/auto-add-friends/stop", response_model=dict, summary="停止自动添加好友任务")
async def stop_auto_add_friends(
    current_user = Depends(require_wechat_write)
):
    """停止正在运行的自动添加好友任务"""
    try:
        runner = get_auto_add_friends_runner()
        stopped = runner.stop()
        if not stopped:
            return error_response(message="当前没有正在运行的自动添加好友任务")
        return success_response(message="已请求停止自动添加好友任务")
    except Exception as e:
        api_logger.error(f"停止自动添加好友任务失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"停止任务失败: {str(e)}",
        )


# 自动添加好友配置管理

@router.get("/auto-add-friends/config", response_model=dict, summary="获取自动添加好友配置和历史")
async def get_auto_add_friends_config(
    current_user = Depends(require_wechat_read)
):
    """获取自动添加好友配置和历史记录"""
    try:
        config_manager = get_auto_add_friends_config_manager()
        data = config_manager.load_config()
        
        # 转换历史记录格式
        history = {}
        for group_name, entries in data.get("history", {}).items():
            history[group_name] = [
                AutoAddFriendsHistoryEntry(**entry) for entry in entries
            ]
        
        # 转换配置数据格式
        config_data = data.get("config", {})
        config = AutoAddFriendsConfigData(**config_data)
        
        response = AutoAddFriendsConfigResponse(
            config=config,
            history=history
        )
        
        return success_response(
            data=response.dict(),
            message="获取配置成功"
        )
    except Exception as e:
        api_logger.error(f"获取自动添加好友配置失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"获取配置失败: {str(e)}"
        )


@router.post("/auto-add-friends/config", response_model=dict, summary="保存自动添加好友配置")
async def save_auto_add_friends_config(
    request_data: AutoAddFriendsConfigSaveRequest,
    current_user = Depends(require_wechat_write)
):
    """保存自动添加好友配置"""
    try:
        config_manager = get_auto_add_friends_config_manager()
        
        # 加载当前配置（保留历史记录）
        current_data = config_manager.load_config()
        
        # 更新配置部分
        current_data["config"] = request_data.config.dict()
        
        # 保存配置
        success = config_manager.save_config(current_data)
        
        if success:
            return success_response(
                message="保存配置成功"
            )
        else:
            raise HTTPException(
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="保存配置失败"
            )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"保存自动添加好友配置失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"保存配置失败: {str(e)}"
        )


@router.get("/auto-add-friends/history", response_model=dict, summary="获取自动添加好友历史记录")
async def get_auto_add_friends_history(
    current_user = Depends(require_wechat_read)
):
    """获取自动添加好友最新历史记录"""
    try:
        config_manager = get_auto_add_friends_config_manager()
        history = config_manager.get_history()
        
        # 转换历史记录格式
        formatted_history = {}
        for group_name, entries in history.items():
            formatted_history[group_name] = [
                AutoAddFriendsHistoryEntry(**entry).dict() for entry in entries
            ]
        
        return success_response(
            data=formatted_history,
            message="获取历史记录成功"
        )
    except Exception as e:
        api_logger.error(f"获取自动添加好友历史记录失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"获取历史记录失败: {str(e)}"
        )


@router.delete("/auto-add-friends/history", response_model=dict, summary="清空自动添加好友历史记录")
async def clear_auto_add_friends_history(
    current_user = Depends(require_wechat_write)
):
    """清空全部自动添加好友历史记录"""
    try:
        config_manager = get_auto_add_friends_config_manager()
        if not config_manager.clear_history():
            raise HTTPException(
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="清空历史失败",
            )
        return success_response(message="添加好友历史已清空")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"清空自动添加好友历史记录失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"清空历史记录失败: {str(e)}",
        )
