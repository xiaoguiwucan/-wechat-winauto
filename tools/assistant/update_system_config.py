"""助手工具：更新系统配置项"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from utils.config_manager import get_config_manager
from config.logging import api_logger


class AssistantUpdateSystemConfigTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_update_system_config"

    def get_description(self) -> str:
        return "设置系统配置项。必填 key 和 value。部分配置修改后需重启程序生效，请告知用户。user_id 从上下文获取"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "key": {"type": "string", "required": True, "description": "配置键"},
            "value": {"type": "string", "required": True, "description": "配置值（字符串或数字，根据配置类型）"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        key = (p.get("key") or "").strip()
        if not key:
            raise ValueError("key 必填")
        value = p.get("value")
        if value is None:
            raise ValueError("value 必填")
        user_id = 0
        if request.context and isinstance(request.context, dict):
            user_id = int(request.context.get("user_id") or 0)
        cm = get_config_manager(self.db)
        success = cm.set_config(key, value, user_id=user_id, reason="助手修改")
        if not success:
            return {"success": False, "message": "设置失败"}
        return {"success": True, "message": "已更新", "key": key, "note": "部分配置需重启程序后生效"}
