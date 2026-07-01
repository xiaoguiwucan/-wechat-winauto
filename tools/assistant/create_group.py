"""助手工具：创建群组"""
from typing import Dict, Any

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.wechat import GroupCreate
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class AssistantCreateGroupTool(BaseTool):
    def get_name(self) -> str:
        return "assistant_create_group"

    def get_description(self) -> str:
        return "创建一个群组配置。必填：config_id(微信配置ID), group_id(群组唯一ID), group_name(显示名称)。可选：auto_reply_enabled, keyword_detection_enabled 等"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "config_id": {"type": "integer", "required": True, "description": "微信配置ID"},
            "group_id": {"type": "string", "required": True, "description": "群组唯一ID（如微信群名或闲鱼宝贝ID）"},
            "group_name": {"type": "string", "required": True, "description": "群组显示名称"},
            "auto_reply_enabled": {"type": "boolean", "required": False, "description": "是否启用自动回复"},
            "keyword_detection_enabled": {"type": "boolean", "required": False, "description": "是否启用关键词检测"},
            "llm_enabled": {"type": "boolean", "required": False, "description": "是否启用LLM"},
            "llm_prompt": {"type": "string", "required": False, "description": "大模型提示词"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        config_id = int(p.get("config_id"))
        group_id = str(p.get("group_id", "")).strip()
        group_name = str(p.get("group_name", "")).strip()
        if not group_id or not group_name:
            raise ValueError("group_id 和 group_name 必填")
        data = GroupCreate(
            config_id=config_id,
            group_id=group_id,
            group_name=group_name,
            auto_reply_enabled=bool(p.get("auto_reply_enabled") if p.get("auto_reply_enabled") is not None else True),
            keyword_detection_enabled=bool(p.get("keyword_detection_enabled") if p.get("keyword_detection_enabled") is not None else True),
            faq_enabled=True,
            llm_enabled=bool(p.get("llm_enabled") if p.get("llm_enabled") is not None else True),
            llm_prompt=(p.get("llm_prompt") or "").strip() or None,
            status="active",
        )
        if hasattr(data, "model_dump"):
            d = data.model_dump()
        else:
            d = data.dict()
        svc = get_wechat_service()
        group = svc.create_group(data)
        return {"success": True, "message": "群组已创建", "id": group.id, "group_id": group.group_id, "group_name": group.group_name}
