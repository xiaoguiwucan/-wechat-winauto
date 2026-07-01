"""
从 ToolExecutionRequest 解析 WeChatConfig 或 config_id 的公共函数
供 SendNotificationTool、CreateBroadcastConfigTool 等工具共用。
"""
from typing import Optional
from sqlalchemy.orm import Session

from schemas.tool_calling import ToolExecutionRequest
from models.wechat_group import WeChatConfig, WeChatGroup
from config.logging import api_logger

_LOG_PREFIX = "[WechatConfigResolver]"


def resolve_wechat_config(db: Session, request: ToolExecutionRequest) -> Optional[WeChatConfig]:
    """
    从 request 的 config_id 或 group_id/group_name 解析出 WeChatConfig。

    优先级：request.config_id -> request.group_id -> request.group_name。
    查 WeChatGroup 时仅考虑 status=active 的群组。
    """
    try:
        if request.config_id:
            api_logger.info(f"{_LOG_PREFIX} 尝试通过 config_id 获取配置: {request.config_id}")
            config = db.query(WeChatConfig).filter(
                WeChatConfig.id == request.config_id
            ).first()
            if config:
                api_logger.info(
                    f"{_LOG_PREFIX} 通过 config_id 找到配置: {config.id}, "
                    f"account_type: {config.account_type}, wxid: {config.wxid}"
                )
                return config
            api_logger.warning(f"{_LOG_PREFIX} 通过 config_id 未找到配置: {request.config_id}")

        if request.group_id:
            api_logger.info(f"{_LOG_PREFIX} 尝试通过 group_id 获取配置: {request.group_id}")
            group = db.query(WeChatGroup).filter(
                (WeChatGroup.group_id == request.group_id)
                | (WeChatGroup.group_name == request.group_id),
                WeChatGroup.status == "active",
            ).first()

            if group and group.config_id:
                config = db.query(WeChatConfig).filter(
                    WeChatConfig.id == group.config_id
                ).first()
                if config:
                    api_logger.info(
                        f"{_LOG_PREFIX} 通过 group_id 找到配置: {config.id}, "
                        f"account_type: {config.account_type}, wxid: {config.wxid}"
                    )
                    return config
                api_logger.warning(
                    f"{_LOG_PREFIX} 通过 group_id 找到群组但配置不存在: "
                    f"group_id={request.group_id}, config_id={group.config_id}"
                )
            else:
                api_logger.warning(f"{_LOG_PREFIX} 通过 group_id 未找到群组: {request.group_id}")

        if request.group_name:
            api_logger.info(f"{_LOG_PREFIX} 尝试通过 group_name 获取配置: {request.group_name}")
            group = db.query(WeChatGroup).filter(
                WeChatGroup.group_name == request.group_name,
                WeChatGroup.status == "active",
            ).first()

            if group and group.config_id:
                config = db.query(WeChatConfig).filter(
                    WeChatConfig.id == group.config_id
                ).first()
                if config:
                    api_logger.info(
                        f"{_LOG_PREFIX} 通过 group_name 找到配置: {config.id}, "
                        f"account_type: {config.account_type}, wxid: {config.wxid}"
                    )
                    return config
                api_logger.warning(
                    f"{_LOG_PREFIX} 通过 group_name 找到群组但配置不存在: "
                    f"group_name={request.group_name}, config_id={group.config_id}"
                )
            else:
                api_logger.warning(
                    f"{_LOG_PREFIX} 通过 group_name 未找到群组: {request.group_name}"
                )

        api_logger.warning(
            f"{_LOG_PREFIX} 无法找到微信配置 - config_id: {request.config_id}, "
            f"group_id: {request.group_id}, group_name: {request.group_name}"
        )
        return None

    except Exception as e:
        api_logger.error(
            f"{_LOG_PREFIX} 获取微信配置失败: {str(e)}",
            exc_info=True,
        )
        return None


def resolve_config_id(db: Session, request: ToolExecutionRequest) -> Optional[int]:
    """
    从 request 解析出微信配置 ID。
    内部调用 resolve_wechat_config，有配置则返回 config.id，否则返回 None。
    """
    config = resolve_wechat_config(db, request)
    return config.id if config else None
