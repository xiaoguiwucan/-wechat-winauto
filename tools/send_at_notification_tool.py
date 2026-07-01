"""
发送 @ 消息工具（企业微信第三方）
"""
from typing import Any, Dict, List, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger
from services.wecom_third_party_service import WeComThirdPartyService
from tools.wecom_tool_helpers import get_wechat_config, get_wecom_instance
from utils.config_manager import get_config_manager


def normalize_at_user_ids(raw: Any) -> List[str]:
    """将 at_user_ids 归一化为非空 userId 列表。"""
    if raw is None:
        return []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [raw]
    result: List[str] = []
    for item in items:
        s = str(item).strip()
        if s:
            result.append(s)
    return result


def build_hyper_text_content(
    at_all: bool,
    at_user_ids: List[str],
    message: Optional[str],
) -> List[Dict[str, Any]]:
    """组装 sendHyperText 的 content 数组。"""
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


class SendAtNotificationTool(BaseTool):
    """企业微信发送 @ 消息工具"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "send_at_notification"

    def get_description(self) -> str:
        return "企业微信第三方：发送 @ 指定成员或 @ 所有人的消息，可附带文本内容"

    def get_tool_type(self) -> ToolType:
        return ToolType.NOTIFICATION

    def get_timeout(self) -> int:
        return 300

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "message": {
                "type": "string",
                "required": False,
                "description": "附带的文本内容",
            },
            "at_user_ids": {
                "type": "array",
                "required": False,
                "description": "要 @ 的成员 userId 列表；at_all 为 true 时可省略",
            },
            "at_all": {
                "type": "boolean",
                "required": False,
                "description": "为 true 时 @ 所有人",
            },
            "recipient_id": {
                "type": "string",
                "required": False,
                "description": "接收消息的会话/群 id；不提供则使用当前会话的 group_id / group_name",
            },
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters
        message = params.get("message")
        at_all = bool(params.get("at_all"))
        at_user_ids_raw = params.get("at_user_ids")
        recipient_id = params.get("recipient_id")

        notif_id = f"AT_NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        normalized_at_user_ids: List[str] = [] if at_all else normalize_at_user_ids(at_user_ids_raw)

        def _err(msg: str) -> Dict[str, Any]:
            return {
                "notification_id": notif_id,
                "status": "error",
                "message": msg,
                "recipient_id": recipient_id,
                "at_all": at_all,
                "at_user_ids": normalized_at_user_ids,
                "text": message,
            }

        try:
            if not at_all and not normalized_at_user_ids:
                return _err("必须指定 at_all=true 或提供至少一个 at_user_ids")

            content = build_hyper_text_content(at_all, normalized_at_user_ids, message)
            if not content:
                return _err("消息内容不能为空")

            if not recipient_id:
                recipient_id = request.group_name or request.group_id
                if not recipient_id:
                    return _err("必须提供 recipient_id，或请求上下文中包含 group_id / group_name")

            config = get_wechat_config(self.db, request)
            if not config:
                return _err("无法解析企业微信配置，发送 @ 消息需要企业微信会话上下文")
            if config.account_type != "official":
                return _err("发送 @ 消息仅支持企业微信账号")

            instance = get_wecom_instance(self.db, config)
            if not instance:
                return _err("企业微信实例不存在或未登录")

            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config("wecom_third_party.server_url", "") or ""
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)

            api_logger.info(
                f"[SendAtNotificationTool] 发送 @ 消息: recipient={recipient_id}, "
                f"at_all={at_all}, at_user_ids={normalized_at_user_ids}"
            )
            send_result = wecom_service.send_hyper_text_message(
                guid=instance.guid,
                content=content,
                to_id=recipient_id,
                license_code=instance.license_code,
            )

            if send_result and not send_result.get("pending"):
                msg = "消息发送成功"
            else:
                msg = "消息发送请求已受理（可能超时）"

            return {
                "notification_id": notif_id,
                "status": "success",
                "message": msg,
                "recipient_id": recipient_id,
                "at_all": at_all,
                "at_user_ids": normalized_at_user_ids,
                "text": message,
            }
        except Exception as e:
            api_logger.error(f"[SendAtNotificationTool] 发送 @ 消息失败: {str(e)}", exc_info=True)
            return {
                "notification_id": notif_id,
                "status": "error",
                "message": f"发送 @ 消息失败: {str(e)}",
                "recipient_id": recipient_id,
                "at_all": at_all,
                "at_user_ids": normalized_at_user_ids,
                "text": message,
            }
