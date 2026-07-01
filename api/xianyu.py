"""
闲鱼管理 API 路由
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from core.dependencies import get_current_user, require_permission
from core.wechat_manager import get_wechat_service
from database.base import SessionLocal, get_db
from models.user import User
from schemas.wechat import GroupCreate
from schemas.xianyu import (
    CreateItemChatConfigFromItemRequest,
    XianyuSystemConfigInDB,
    XianyuSystemConfigUpdate,
)
from services.xianyu_service import XianyuService
from utils.config_manager import get_config_manager
from utils.response import success_response, error_response
from xianyu.item_description import XIANYU_DEFAULT_LLM_PROMPT, build_item_description

router = APIRouter()


def _get_xianyu_service():
    db = SessionLocal()
    try:
        yield XianyuService(db)
    finally:
        db.close()


@router.post("/start/{config_id}")
async def start_xianyu_session(
    config_id: int,
    current_user=Depends(get_current_user),
    service: XianyuService = Depends(_get_xianyu_service),
):
    """启动闲鱼会话（需要在弹出的浏览器中完成登录）"""
    try:
        result = service.start_session(config_id)
        return success_response(data=result, message=result.get("message", "启动成功"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"启动闲鱼会话失败: {str(e)}")


@router.post("/stop/{config_id}")
async def stop_xianyu_session(
    config_id: int,
    current_user=Depends(get_current_user),
    service: XianyuService = Depends(_get_xianyu_service),
):
    """停止闲鱼会话"""
    try:
        result = service.stop_session(config_id)
        return success_response(data=result, message=result.get("message", "停止成功"))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"停止闲鱼会话失败: {str(e)}")


@router.get("/items/{config_id}")
async def get_xianyu_items(
    config_id: int,
    current_user=Depends(get_current_user),
    service: XianyuService = Depends(_get_xianyu_service),
):
    """获取闲鱼账号的宝贝列表（从启动时的内存缓存中读取）"""
    try:
        items = service.get_items(config_id)
        return success_response(data={"items": items, "total": len(items)}, message="获取成功")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取宝贝列表失败: {str(e)}")


@router.post("/item-chat-configs/create-from-item")
async def create_item_chat_config_from_item(
    body: CreateItemChatConfigFromItemRequest,
    current_user=Depends(require_permission("wechat:write")),
    xianyu_service: XianyuService = Depends(_get_xianyu_service),
):
    """按单个宝贝创建一条宝贝聊天配置：拉取宝贝详情，生成商品描述与默认提示词后创建群组。"""
    wechat_service = get_wechat_service()
    config = wechat_service.get_config_by_id(body.config_id)
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    if config.account_type != "xianyu":
        raise HTTPException(status_code=400, detail="该配置不是闲鱼类型")
    existing = wechat_service.get_group_by_wechat_id(body.item_id)
    if existing:
        raise HTTPException(status_code=409, detail="该宝贝已添加过聊天配置")
    try:
        item_do = xianyu_service.get_item_detail(body.config_id, body.item_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    description = build_item_description(item_do)
    title = (item_do.get("title") or "").strip() or body.item_id
    group_data = GroupCreate(
        config_id=body.config_id,
        group_id=body.item_id,
        group_name=title,
        knowledge_base=description,
        llm_prompt=XIANYU_DEFAULT_LLM_PROMPT,
        auto_reply_enabled=True,
        keyword_detection_enabled=True,
        faq_enabled=True,
        llm_enabled=True,
        status="active",
        message_save_enabled=True,
        message_save_type="database",
        message_save_scope="all",
        context_config={
            "include_group_info": True,
            "include_user_info": True,
            "include_message_history": True,
            "include_faq_info": True,
            "include_product_info": True,
            "max_history_messages": 15,
            "max_faq_items": 3,
            "max_product_items": 2,
            "max_context_tokens": 2000,
            "context_compression": True,
            "human_service_wait_seconds": 0,
            "llm_message_merge_delay_seconds": 3,
        },
    )
    try:
        group = wechat_service.create_group(group_data)
        return success_response(
            data={"id": group.id, "group_id": group.group_id, "group_name": group.group_name},
            message="创建成功",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建宝贝聊天配置失败: {str(e)}")


# ==================== 闲鱼系统配置管理接口 ====================

# 默认配置值
XIANYU_SYSTEM_CONFIG_DEFAULTS = {
    "enable_tools_calling": False,
    "selected_tools_calling": None,
    "manual_takeover_command": "",
    "manual_takeover_close_message": "人工已接管，机器人自动回复关闭！",
    "manual_takeover_open_message": "机器人自动回复继续为您服务！",
    "save_images": False,
    "save_files": False,
    "image_save_path": "./uploads/images",
    "file_save_path": "./uploads/files",
    "api_call_min_interval": 3.0,
    "api_call_delay_range_min": 1.0,
    "api_call_delay_range_max": 5.0,
}


@router.get(
    "/config/system",
    response_model=dict,
    summary="获取闲鱼系统配置",
)
async def get_xianyu_system_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:read")),
):
    """获取闲鱼系统配置"""
    try:
        config_manager = get_config_manager(db)

        default_config = XIANYU_SYSTEM_CONFIG_DEFAULTS.copy()

        config_data = {}
        for key, default_value in default_config.items():
            config_key = f"xianyu.{key}"
            value = config_manager.get_config(config_key, default_value)
            config_data[key] = value

        config = XianyuSystemConfigInDB(
            id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
            **config_data,
        )

        return success_response(
            data=config.model_dump(exclude_unset=False), message="获取系统配置成功"
        )
    except Exception as e:
        # 这里不引入单独的 logger，直接通过 HTTPException 暴露错误信息
        raise HTTPException(status_code=500, detail=f"获取系统配置失败: {e}")


@router.put(
    "/config/system",
    response_model=dict,
    summary="更新闲鱼系统配置",
)
async def update_xianyu_system_config(
    config: XianyuSystemConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:write")),
):
    """更新闲鱼系统配置"""
    try:
        config_manager = get_config_manager(db)

        # 使用 exclude_unset=True：保留用户显式提交的字段（包括 selected_tools_calling: null）
        update_data = config.model_dump(exclude_unset=True)

        for field, value in update_data.items():
            config_key = f"xianyu.{field}"
            success = config_manager.set_config(
                key=config_key,
                value=value,
                user_id=current_user.id,
                reason=f"更新闲鱼系统配置: {field}",
            )
            if not success:
                return error_response(message=f"更新配置失败: {field}")

        # 返回最新配置
        refreshed_data = {}
        for key, default_value in XIANYU_SYSTEM_CONFIG_DEFAULTS.items():
            config_key = f"xianyu.{key}"
            refreshed_data[key] = config_manager.get_config(config_key, default_value)

        config_in_db = XianyuSystemConfigInDB(
            id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
            **refreshed_data,
        )

        return success_response(
            data=config_in_db.model_dump(exclude_unset=False),
            message="系统配置更新成功",
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新系统配置失败: {e}")
