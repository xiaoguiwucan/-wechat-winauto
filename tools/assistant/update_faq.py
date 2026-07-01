"""助手工具：更新常用问题与回答(FAQ)"""
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.faq import FAQUpdate
from services.assistant_faq_service import AssistantFAQService


def _normalize_string_list(value: Any) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        value = [value]
    return [str(v).strip() for v in value if str(v).strip()]


class AssistantUpdateFaqTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_update_faq"

    def get_description(self) -> str:
        return "更新FAQ。必填 faq_id，其他字段可选"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "faq_id": {"type": "integer", "required": True, "description": "FAQ ID"},
            "question": {"type": "string", "required": False, "description": "问题"},
            "answer": {"type": "string", "required": False, "description": "答案"},
            "category": {"type": "string", "required": False, "description": "分类"},
            "keywords": {"type": "array", "items": {"type": "string"}, "required": False, "description": "关键词列表"},
            "priority": {"type": "boolean", "required": False, "description": "是否优先匹配"},
            "groups": {"type": "array", "items": {"type": "string"}, "required": False, "description": "生效群组列表"},
            "status": {"type": "string", "required": False, "description": "状态: active/inactive"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        faq_id = p.get("faq_id")
        if faq_id is None:
            raise ValueError("faq_id 必填")
        faq_id = int(faq_id)

        update_data: Dict[str, Any] = {}
        if "question" in p and p["question"] is not None:
            update_data["question"] = str(p["question"]).strip()
        if "answer" in p and p["answer"] is not None:
            update_data["answer"] = str(p["answer"]).strip()
        if "category" in p and p["category"] is not None:
            update_data["category"] = str(p["category"]).strip() or None
        if "keywords" in p and p["keywords"] is not None:
            update_data["keywords"] = _normalize_string_list(p["keywords"])
        if "priority" in p and p["priority"] is not None:
            update_data["priority"] = bool(p["priority"])
        if "groups" in p and p["groups"] is not None:
            update_data["groups"] = _normalize_string_list(p["groups"])
        if "status" in p and p["status"] is not None:
            update_data["status"] = str(p["status"]).strip().lower()

        if not update_data:
            return {"success": True, "message": "无变更"}

        faq_data = FAQUpdate(**update_data)
        svc = AssistantFAQService(self.db)
        updated = svc.update_faq(faq_id, faq_data)
        if not updated:
            raise ValueError("FAQ不存在或更新失败")
        return {"success": True, "message": "FAQ已更新", "id": updated.id}
