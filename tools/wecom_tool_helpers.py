"""
企业微信第三方工具共用：配置、实例、客户 userId 解析。
"""
from typing import Optional

from sqlalchemy.orm import Session

from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup
from models.wecom_third_party import WeComThirdPartyInstance
from schemas.tool_calling import ToolExecutionRequest


def get_wechat_config(db: Session, request: ToolExecutionRequest) -> Optional[WeChatConfig]:
    try:
        if request.config_id:
            config = (
                db.query(WeChatConfig).filter(WeChatConfig.id == request.config_id).first()
            )
            if config:
                return config
        if request.group_id:
            group = (
                db.query(WeChatGroup)
                .filter(
                    (WeChatGroup.group_id == request.group_id)
                    | (WeChatGroup.group_name == request.group_id),
                    WeChatGroup.status == "active",
                )
                .first()
            )
            if group and group.config_id:
                config = (
                    db.query(WeChatConfig)
                    .filter(WeChatConfig.id == group.config_id)
                    .first()
                )
                if config:
                    return config
        if request.group_name:
            group = (
                db.query(WeChatGroup)
                .filter(
                    WeChatGroup.group_name == request.group_name,
                    WeChatGroup.status == "active",
                )
                .first()
            )
            if group and group.config_id:
                config = (
                    db.query(WeChatConfig)
                    .filter(WeChatConfig.id == group.config_id)
                    .first()
                )
                if config:
                    return config
        return None
    except Exception as e:
        api_logger.error(f"[wecom_tool_helpers] 获取微信配置失败: {e}", exc_info=True)
        return None


def get_wecom_instance(
    db: Session, config: WeChatConfig
) -> Optional[WeComThirdPartyInstance]:
    try:
        if not config.wxid:
            return None
        return (
            db.query(WeComThirdPartyInstance)
            .filter(
                WeComThirdPartyInstance.wecom_user_id == config.wxid,
                WeComThirdPartyInstance.status == 2,
            )
            .first()
        )
    except Exception as e:
        api_logger.error(f"[wecom_tool_helpers] 获取企业微信实例失败: {e}", exc_info=True)
        return None


def resolve_contact_user_id(request: ToolExecutionRequest) -> Optional[str]:
    uid = (request.user_id or "").strip() if request.user_id else ""
    if uid:
        return uid
    ctx = request.context or {}
    ui = ctx.get("user_info") or {}
    uid = (ui.get("id") or "").strip() if isinstance(ui, dict) else ""
    if uid:
        return uid
    sid = ctx.get("sender_id")
    if sid is not None:
        s = str(sid).strip()
        if s:
            return s
    return None
