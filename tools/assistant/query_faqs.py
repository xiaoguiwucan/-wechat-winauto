"""助手工具：查询常用问题与回答(FAQ)"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from services.assistant_faq_service import AssistantFAQService


class AssistantQueryFaqsTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_query_faqs"

    def get_description(self) -> str:
        return "查询助手专用FAQ列表。支持 keyword/category/status/priority 过滤及分页"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword": {"type": "string", "required": False, "description": "问题或答案关键词搜索"},
            "category": {"type": "string", "required": False, "description": "分类过滤"},
            "status": {"type": "string", "required": False, "description": "状态: active/inactive"},
            "priority": {"type": "boolean", "required": False, "description": "是否优先匹配"},
            "skip": {"type": "integer", "required": False, "description": "跳过条数"},
            "limit": {"type": "integer", "required": False, "description": "返回条数，默认20，最大100"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        skip = int(p.get("skip") or 0)
        limit = min(int(p.get("limit") or 20), 100)

        svc = AssistantFAQService(self.db)
        faqs, total = svc.get_faqs(
            skip=skip,
            limit=limit,
            category=(p.get("category") or "").strip() or None,
            status=(p.get("status") or "").strip() or None,
            keyword=(p.get("keyword") or "").strip() or None,
            priority=p.get("priority"),
        )

        items = []
        for faq in faqs:
            items.append(
                {
                    "id": faq.id,
                    "question": faq.question,
                    "answer": faq.answer or "",
                    "category": faq.category,
                    "keywords": faq.keywords or [],
                    "priority": faq.priority,
                    "groups": faq.groups or [],
                    "status": faq.status,
                    "hit_count": faq.hit_count,
                    "source": faq.source,
                    "source_doc": faq.source_doc,
                }
            )

        return {"total": total, "count": len(items), "faqs": items}
