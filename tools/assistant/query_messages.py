"""助手工具：查询/搜索消息"""
from typing import Dict, Any
from datetime import datetime

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.wechat import MessageSearch
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class AssistantQueryMessagesTool(BaseTool):
    def get_name(self) -> str:
        return "assistant_query_messages"

    def get_description(self) -> str:
        return "按条件搜索聊天消息。支持：group_name(群名称), keyword(关键词), start_time/end_time(ISO格式), config_id, limit"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "group_name": {"type": "string", "required": False, "description": "群组/私聊名称"},
            "keyword": {"type": "string", "required": False, "description": "消息内容关键词"},
            "start_time": {"type": "string", "required": False, "description": "开始时间 ISO 格式"},
            "end_time": {"type": "string", "required": False, "description": "结束时间 ISO 格式"},
            "config_id": {"type": "integer", "required": False, "description": "微信配置ID"},
            "skip": {"type": "integer", "required": False, "description": "跳过条数"},
            "limit": {"type": "integer", "required": False, "description": "返回条数，默认20"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        skip = int(p.get("skip") or 0)
        limit = min(int(p.get("limit") or 20), 100)
        start_time = None
        end_time = None
        if p.get("start_time"):
            try:
                start_time = datetime.fromisoformat(str(p["start_time"]).replace("Z", "+00:00"))
            except Exception:
                pass
        if p.get("end_time"):
            try:
                end_time = datetime.fromisoformat(str(p["end_time"]).replace("Z", "+00:00"))
            except Exception:
                pass
        config_id = p.get("config_id")
        if config_id is not None:
            config_id = int(config_id)
        req = MessageSearch(
            keyword=(p.get("keyword") or "").strip() or None,
            group_name=(p.get("group_name") or "").strip() or None,
            config_id=config_id,
            start_time=start_time,
            end_time=end_time,
            skip=skip,
            limit=limit,
        )
        svc = get_wechat_service()
        messages, total = svc.search_messages(req)
        items = []
        for m in messages:
            items.append({
                "id": m.id,
                "content": (m.content or "")[:300],
                "message_type": getattr(m, "message_type", "text"),
                "sender_name": getattr(m, "sender_name", ""),
                "receiver_id": getattr(m, "receiver_id", ""),
                "timestamp": m.timestamp.isoformat() if hasattr(m.timestamp, "isoformat") else str(m.timestamp),
            })
        return {"total": total, "count": len(items), "messages": items}
