"""助手工具：删除常用问题与回答(FAQ)"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from services.assistant_faq_service import AssistantFAQService


class AssistantDeleteFaqTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_delete_faq"

    def get_description(self) -> str:
        return "删除FAQ。必填 faq_id"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "faq_id": {"type": "integer", "required": True, "description": "FAQ ID"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        faq_id = tool_call.parameters.get("faq_id")
        if faq_id is None:
            raise ValueError("faq_id 必填")

        svc = AssistantFAQService(self.db)
        success = svc.delete_faq(int(faq_id))
        if not success:
            return {"success": False, "message": "FAQ不存在"}
        return {"success": True, "message": "FAQ已删除", "id": int(faq_id)}
