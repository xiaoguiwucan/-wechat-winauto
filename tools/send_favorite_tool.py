"""
发送微信收藏内容工具（个人微信 3.9 / 4.x）
"""
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.wechat_manager import get_wechat_service
from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup


class SendFavoriteTool(BaseTool):
    """从微信收藏发送指定条目到联系人或当前会话"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "send_favorite"

    def get_description(self) -> str:
        return "从微信收藏发送指定条目到联系人或当前会话"

    def get_tool_type(self) -> ToolType:
        return ToolType.NOTIFICATION

    def get_timeout(self) -> int:
        return 120

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "item_name": {
                "type": "string",
                "required": True,
                "description": "收藏条目名称，用于在收藏页搜索过滤",
            },
            "recipient": {
                "type": "string",
                "required": False,
                "description": "接收人昵称或群名；不提供则发送到当前会话",
            },
        }

    def _get_wechat_config(self, request: ToolExecutionRequest) -> Optional[WeChatConfig]:
        try:
            if request.config_id:
                config = self.db.query(WeChatConfig).filter(
                    WeChatConfig.id == request.config_id
                ).first()
                if config:
                    return config

            if request.group_id:
                group = self.db.query(WeChatGroup).filter(
                    (WeChatGroup.group_id == request.group_id)
                    | (WeChatGroup.group_name == request.group_id),
                    WeChatGroup.status == "active",
                ).first()
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(
                        WeChatConfig.id == group.config_id
                    ).first()
                    if config:
                        return config

            if request.group_name:
                group = self.db.query(WeChatGroup).filter(
                    WeChatGroup.group_name == request.group_name,
                    WeChatGroup.status == "active",
                ).first()
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(
                        WeChatConfig.id == group.config_id
                    ).first()
                    if config:
                        return config

            return None
        except Exception as e:
            api_logger.error(
                f"[SendFavoriteTool] 获取微信配置失败: {str(e)}", exc_info=True
            )
            return None

    @staticmethod
    def _default_recipient_for_request(
        request: ToolExecutionRequest, config: Optional[WeChatConfig]
    ) -> str:
        if config is not None and config.account_type == "official":
            return (request.group_id or request.group_name or "").strip()
        if config is not None and config.account_type == "xianyu":
            return (request.group_id or request.group_name or "").strip()
        return (request.group_name or request.group_id or "").strip()

    async def execute(
        self, tool_call: ToolCall, request: ToolExecutionRequest
    ) -> Dict[str, Any]:
        params = tool_call.parameters
        item_name = (params.get("item_name") or "").strip()
        recipient = params.get("recipient")
        favorite_id = f"FAV_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        def _result(status: str, message: str, **extra) -> Dict[str, Any]:
            return {
                "favorite_id": favorite_id,
                "status": status,
                "message": message,
                "item_name": item_name,
                "recipient": recipient,
                **extra,
            }

        try:
            if not item_name:
                return _result("error", "收藏条目名称不能为空")

            config = self._get_wechat_config(request)
            if config and config.account_type == "official":
                return _result("error", "发送收藏暂不支持企业微信账号")
            if config and config.account_type == "xianyu":
                return _result("error", "发送收藏暂不支持闲鱼账号")

            if not recipient or not str(recipient).strip():
                recipient = self._default_recipient_for_request(request, config)
                if not recipient:
                    return _result(
                        "error",
                        "必须提供 recipient，或请求上下文中包含 group_name / group_id",
                    )
                api_logger.info(f"[SendFavoriteTool] 使用当前会话作为接收者: {recipient}")
            else:
                recipient = str(recipient).strip()

            api_logger.info(
                f"[SendFavoriteTool] 发送收藏 - 条目: {item_name}, 接收者: {recipient}"
            )

            wechat_service = get_wechat_service()
            send_result = wechat_service.send_favorite_content(item_name, recipient)

            if send_result.get("success"):
                return _result("success", send_result.get("message") or "发送成功")

            return _result(
                "error",
                send_result.get("message") or "发送收藏失败",
            )
        except RuntimeError as e:
            api_logger.error(f"[SendFavoriteTool] 微信服务未初始化: {str(e)}")
            return _result("error", f"微信服务未初始化: {str(e)}")
        except Exception as e:
            api_logger.error(f"[SendFavoriteTool] 发送收藏失败: {str(e)}", exc_info=True)
            return _result("error", f"发送收藏失败: {str(e)}")
