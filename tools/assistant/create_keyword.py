"""助手工具：创建关键词"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.keyword import KeywordCreate, MatchType, ReplyType
from services.keyword_service import KeywordService
from config.logging import api_logger


class AssistantCreateKeywordTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_create_keyword"

    def get_description(self) -> str:
        return "创建一条关键词回复规则。参数：keyword(必填), match_type(默认contains), reply_type(默认text), reply_content(必填), groups(群组/私聊名称列表，空表示全部群生效), priority, is_case_sensitive, enabled"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword": {"type": "string", "required": True, "description": "关键词"},
            "match_type": {"type": "string", "required": False, "description": "匹配类型，默认contains"},
            "reply_type": {"type": "string", "required": False, "description": "回复类型，默认text"},
            "reply_content": {"type": "string", "required": True, "description": "回复内容"},
            "groups": {"type": "array", "items": {"type": "string"}, "required": False, "description": "适用群组/私聊名称列表，空则全部群"},
            "priority": {"type": "integer", "required": False, "description": "优先级，默认0"},
            "is_case_sensitive": {"type": "boolean", "required": False, "description": "是否区分大小写"},
            "enabled": {"type": "boolean", "required": False, "description": "是否启用"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        keyword = (p.get("keyword") or "").strip()
        if not keyword:
            raise ValueError("keyword 不能为空")
        reply_content = (p.get("reply_content") or "").strip()
        if not reply_content:
            raise ValueError("reply_content 不能为空")
        match_type = MatchType.CONTAINS
        if p.get("match_type"):
            try:
                match_type = MatchType(str(p["match_type"]).strip().lower())
            except ValueError:
                pass
        reply_type = ReplyType.TEXT
        if p.get("reply_type"):
            try:
                reply_type = ReplyType(str(p["reply_type"]).strip().lower())
            except ValueError:
                pass
        groups = p.get("groups")
        if groups is None:
            groups = []
        if not isinstance(groups, list):
            groups = [str(groups)] if groups else []
        groups = [str(g).strip() for g in groups if g]
        data = KeywordCreate(
            keyword=keyword,
            match_type=match_type,
            reply_type=reply_type,
            reply_content=reply_content,
            priority=int(p.get("priority") or 0),
            is_case_sensitive=bool(p.get("is_case_sensitive")),
            enabled=bool(p.get("enabled") if p.get("enabled") is not None else True),
            groups=groups,
        )
        svc = KeywordService(self.db)
        kw = svc.create_keyword(data)
        return {"success": True, "message": "关键词已创建", "id": kw.id, "keyword": kw.keyword}
