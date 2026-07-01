"""助手工具：创建常用问题与回答(FAQ)"""
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.faq import FAQCreate
from services.assistant_faq_service import AssistantFAQService


def _normalize_groups(value: Any) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        value = [value]
    return [str(v).strip() for v in value if str(v).strip()]


class AssistantCreateFaqTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_create_faq"

    def get_description(self) -> str:
        return "创建一条FAQ。必填 question/answer；可选 category/keywords/priority/groups"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "question": {"type": "string", "required": True, "description": "问题"},
            "answer": {"type": "string", "required": True, "description": "答案"},
            "category": {"type": "string", "required": False, "description": "分类"},
            "keywords": {"type": "array", "items": {"type": "string"}, "required": False, "description": "关键词列表"},
            "priority": {"type": "boolean", "required": False, "description": "是否优先匹配"},
            "groups": {"type": "array", "items": {"type": "string"}, "required": False, "description": "生效群组列表"},
            "source": {"type": "string", "required": False, "description": "来源标识，默认 assistant_manual"},
            "source_doc": {"type": "string", "required": False, "description": "来源文档路径"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        question = (p.get("question") or "").strip()
        answer = (p.get("answer") or "").strip()
        if not question:
            raise ValueError("question 不能为空")
        if not answer:
            raise ValueError("answer 不能为空")

        keywords = p.get("keywords")
        if keywords is None:
            keywords = []
        if not isinstance(keywords, list):
            keywords = [keywords]
        keywords = [str(k).strip() for k in keywords if str(k).strip()]

        faq_data = FAQCreate(
            question=question,
            answer=answer,
            category=(p.get("category") or "").strip() or None,
            keywords=keywords,
            priority=bool(p.get("priority") if p.get("priority") is not None else False),
            groups=_normalize_groups(p.get("groups")),
        )
        svc = AssistantFAQService(self.db)
        faq = svc.create_faq(
            faq_data,
            source=(p.get("source") or "assistant_manual").strip() or "assistant_manual",
            source_doc=(p.get("source_doc") or "").strip() or None,
        )
        return {"success": True, "message": "FAQ已创建", "id": faq.id, "question": faq.question}
