"""
清空当前会话已落库聊天记录（供大模型工具调用）
"""
from typing import Any, Dict, List

from sqlalchemy import or_
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolCall, ToolExecutionRequest, ToolType
from models.wechat_group import WeChatMessage
from config.logging import api_logger


class ClearSessionChatHistoryTool(BaseTool):
    """删除当前会话在 wechat_messages 中的记录（含 sender_id=system），后续 LLM 不再引用。"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "clear_session_chat_history"

    def get_description(self) -> str:
        return (
            "删除当前会话在系统中已保存的聊天消息记录（含系统消息），后续大模型回复将不再引用此前对话。"
            "仅在用户明确要求清空聊天记录、忘记历史或重置上下文时使用，勿主动调用。"
        )

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {}

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters or {}
        if params:
            api_logger.debug(
                "[ClearSessionChatHistoryTool] 忽略多余参数 keys=%s",
                list(params.keys()),
            )

        config_id = request.config_id
        if config_id is None:
            return {
                "status": "error",
                "message": "缺少 config_id，无法限定当前微信配置",
                "deleted_count": 0,
            }

        gid = (request.group_id or "").strip()
        gname = (request.group_name or "").strip()
        if not gid and not gname:
            return {
                "status": "error",
                "message": "缺少会话范围：请在请求中提供 group_id 或 group_name",
                "deleted_count": 0,
            }

        clauses: List[Any] = []
        if gid:
            clauses.append(WeChatMessage.group_id == gid)
        if gname:
            clauses.append(WeChatMessage.group_id == gname)
        if not clauses:
            return {
                "status": "error",
                "message": "无法构建会话过滤条件",
                "deleted_count": 0,
            }

        try:
            cfg_id = int(config_id)
        except (TypeError, ValueError):
            return {
                "status": "error",
                "message": f"无效的 config_id: {config_id}",
                "deleted_count": 0,
            }

        match_filter = (
            self.db.query(WeChatMessage.id)
            .filter(or_(*clauses), WeChatMessage.config_id == cfg_id)
        )
        ids = [row[0] for row in match_filter.all()]
        if not ids:
            api_logger.info(
                "[ClearSessionChatHistoryTool] 无匹配消息 config_id=%s group_id=%s group_name=%s",
                cfg_id,
                gid,
                gname,
            )
            return {
                "status": "success",
                "message": "当前会话无已落库消息可删除",
                "deleted_count": 0,
            }

        self.db.query(WeChatMessage).filter(
            WeChatMessage.reply_message_id.in_(ids)
        ).update({WeChatMessage.reply_message_id: None}, synchronize_session=False)

        deleted = (
            self.db.query(WeChatMessage)
            .filter(WeChatMessage.id.in_(ids))
            .delete(synchronize_session=False)
        )
        self.db.commit()

        api_logger.info(
            "[ClearSessionChatHistoryTool] 已删除消息 config_id=%s group_id=%s group_name=%s count=%s",
            cfg_id,
            gid,
            gname,
            deleted,
        )
        return {
            "status": "success",
            "message": f"已删除 {deleted} 条会话消息",
            "deleted_count": deleted,
        }
