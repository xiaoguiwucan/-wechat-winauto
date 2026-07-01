"""助手工具：查询群组列表"""
from typing import Dict, Any

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class AssistantQueryGroupsTool(BaseTool):
    def get_name(self) -> str:
        return "assistant_query_groups"

    def get_description(self) -> str:
        return "查询微信/闲鱼群组列表，支持按配置ID、群组/私聊名称过滤"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "config_id": {"type": "integer", "required": False, "description": "微信配置ID"},
            "group_name": {"type": "string", "required": False, "description": "群组/私聊名称模糊搜索"},
            "enabled": {"type": "boolean", "required": False, "description": "是否只查启用(active)的群"},
            "skip": {"type": "integer", "required": False, "description": "跳过条数"},
            "limit": {"type": "integer", "required": False, "description": "返回条数，默认50"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        skip = int(p.get("skip") or 0)
        limit = min(int(p.get("limit") or 50), 100)
        enabled = p.get("enabled")
        config_id = p.get("config_id")
        if config_id is not None:
            config_id = int(config_id)
        svc = get_wechat_service()
        groups, total = svc.get_groups(
            skip=skip,
            limit=limit,
            config_id=config_id,
            group_name=(p.get("group_name") or "").strip() or None,
            enabled=enabled,
        )
        items = []
        for g in groups:
            items.append({
                "id": g.id,
                "group_id": g.group_id,
                "group_name": g.group_name,
                "config_id": g.config_id,
                "status": getattr(g, "status", "active"),
                "auto_reply_enabled": getattr(g, "auto_reply_enabled", True),
                "keyword_detection_enabled": getattr(g, "keyword_detection_enabled", True),
                "llm_enabled": getattr(g, "llm_enabled", True),
                "llm_prompt": (getattr(g, "llm_prompt", None) or "")[:100],
            })
        return {"total": total, "count": len(items), "groups": items}
