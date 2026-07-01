"""中止当前会话的无回复续聊等待（供大模型工具调用）。"""
from typing import Any, Dict

from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolCall, ToolExecutionRequest, ToolType
from services.tool_execution_service import cancel_no_reply_followup_timers
from config.logging import api_logger


class CancelNoReplyFollowupTool(BaseTool):
    """取消当前聊天挂起的无回复续聊定时器并重置本条链路已发送计数。"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "cancel_no_reply_followup_wait"

    def get_description(self) -> str:
        return (
            "中止当前会话的无回复续聊等待：取消已启动的「客户未回复则自动跟进」计时，并重置本条跟进链路的计数。"
            "适用于已明确结束本轮跟进、不希望再自动发续聊话术的场合；勿在无用户诉求时滥用。"
        )

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {}

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters or {}
        if params:
            api_logger.debug(
                "[CancelNoReplyFollowupTool] 忽略多余参数 keys=%s",
                list(params.keys()),
            )

        if request.config_id is None:
            return {
                "status": "error",
                "message": "缺少 config_id，无法限定当前微信配置",
                "cancelled": False,
            }

        gid = (request.group_id or "").strip()
        gname = (request.group_name or "").strip()
        chat_id = gid or gname
        if not chat_id:
            return {
                "status": "error",
                "message": "缺少会话范围：请在请求中提供 group_id 或 group_name",
                "cancelled": False,
            }

        cancel_no_reply_followup_timers(chat_id)
        api_logger.info(
            "[CancelNoReplyFollowupTool] 已请求取消无回复续聊计时 config_id=%s chat_id=%s",
            request.config_id,
            chat_id,
        )
        return {
            "status": "success",
            "message": "已中止当前会话的无回复续聊等待",
            "cancelled": True,
            "chat_id": chat_id,
        }
