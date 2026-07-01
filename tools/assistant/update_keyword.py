"""助手工具：更新关键词"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.keyword import KeywordUpdate, MatchType, ReplyType
from services.keyword_service import KeywordService
from config.logging import api_logger


class AssistantUpdateKeywordTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_update_keyword"

    def get_description(self) -> str:
        return "更新已有关键词规则。必填 keyword_id；其他字段可选。"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword_id": {"type": "integer", "required": True, "description": "关键词ID"},
            "keyword": {"type": "string", "required": False},
            "match_type": {"type": "string", "required": False},
            "reply_type": {"type": "string", "required": False},
            "reply_content": {"type": "string", "required": False},
            "groups": {"type": "array", "items": {"type": "string"}, "required": False},
            "priority": {"type": "integer", "required": False},
            "enabled": {"type": "boolean", "required": False},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        kid = p.get("keyword_id")
        if kid is None:
            raise ValueError("keyword_id 必填")
        kid = int(kid)
        update_data = {}
        if "keyword" in p and p["keyword"] is not None:
            update_data["keyword"] = str(p["keyword"]).strip()
        if "match_type" in p and p["match_type"] is not None:
            try:
                update_data["match_type"] = MatchType(str(p["match_type"]).strip().lower())
            except ValueError:
                pass
        if "reply_type" in p and p["reply_type"] is not None:
            try:
                update_data["reply_type"] = ReplyType(str(p["reply_type"]).strip().lower())
            except ValueError:
                pass
        if "reply_content" in p and p["reply_content"] is not None:
            update_data["reply_content"] = str(p["reply_content"])
        if "groups" in p and p["groups"] is not None:
            update_data["groups"] = [str(g).strip() for g in p["groups"] if g]
        if "priority" in p and p["priority"] is not None:
            update_data["priority"] = int(p["priority"])
        if "enabled" in p and p["enabled"] is not None:
            update_data["enabled"] = bool(p["enabled"])
        if not update_data:
            return {"success": True, "message": "无变更"}
        data = KeywordUpdate(**update_data)
        svc = KeywordService(self.db)
        updated = svc.update_keyword(kid, data)
        if not updated:
            raise ValueError("关键词不存在或更新失败")
        return {"success": True, "message": "已更新", "id": updated.id}
