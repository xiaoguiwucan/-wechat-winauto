"""助手工具：查询关键词列表"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.keyword import MatchType, ReplyType
from services.keyword_service import KeywordService
from config.logging import api_logger


class AssistantQueryKeywordsTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_query_keywords"

    def get_description(self) -> str:
        return "查询关键词列表，支持按关键词、匹配类型、回复类型、群组/私聊名称等过滤"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword": {"type": "string", "required": False, "description": "关键词模糊搜索"},
            "match_type": {"type": "string", "required": False, "description": "匹配类型: exact/contains/starts_with/ends_with/regex"},
            "reply_type": {"type": "string", "required": False, "description": "回复类型: text/image/link/template/combined/action"},
            "group_name": {"type": "string", "required": False, "description": "适用群组/私聊名称（包含即匹配）"},
            "enabled": {"type": "boolean", "required": False, "description": "是否启用"},
            "skip": {"type": "integer", "required": False, "description": "跳过条数"},
            "limit": {"type": "integer", "required": False, "description": "返回条数，默认20"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        skip = int(p.get("skip") or 0)
        limit = int(p.get("limit") or 20)
        limit = min(limit, 100)
        match_type = p.get("match_type")
        reply_type = p.get("reply_type")
        enabled = p.get("enabled")
        if match_type and isinstance(match_type, str):
            try:
                match_type = MatchType(match_type.strip()).value
            except ValueError:
                match_type = None
        if reply_type and isinstance(reply_type, str):
            try:
                reply_type = ReplyType(reply_type.strip()).value
            except ValueError:
                reply_type = None
        svc = KeywordService(self.db)
        keywords, total = svc.get_keywords(
            skip=skip,
            limit=limit,
            keyword=p.get("keyword") or None,
            match_type=match_type,
            reply_type=reply_type,
            enabled=enabled,
        )
        items = []
        group_name_filter = (p.get("group_name") or "").strip()
        for kw in keywords:
            groups = kw.groups or []
            if group_name_filter and group_name_filter not in groups:
                continue
            items.append({
                "id": kw.id,
                "keyword": kw.keyword,
                "match_type": kw.match_type,
                "reply_type": kw.reply_type,
                "reply_content": (kw.reply_content or "")[:200],
                "priority": kw.priority,
                "enabled": kw.enabled,
                "groups": groups,
            })
        return {"total": total, "count": len(items), "keywords": items}
