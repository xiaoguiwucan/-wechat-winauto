"""助手工具：获取系统配置项"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from utils.config_manager import get_config_manager
from config.logging import api_logger


class AssistantGetSystemConfigTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_get_system_config"

    def get_description(self) -> str:
        return "根据 key 获取系统配置项的值。key 如 wechat.xxx、xianyu.xxx 等"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "key": {"type": "string", "required": True, "description": "配置键，如 wechat.auto_send_delay_min"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        key = (p.get("key") or "").strip()
        if not key:
            raise ValueError("key 必填")
        cm = get_config_manager(self.db)
        value = cm.get_config(key)
        return {"key": key, "value": value}
