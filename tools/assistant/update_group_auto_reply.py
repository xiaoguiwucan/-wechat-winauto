"""助手工具：更新群组自动回复配置"""
from typing import Dict, Any

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class AssistantUpdateGroupAutoReplyTool(BaseTool):
    def get_name(self) -> str:
        return "assistant_update_group_auto_reply"

    def get_description(self) -> str:
        return "更新群组的自动回复开关。必填：group_id(数据库主键ID) 或 group_name(群名称)。可更新 auto_reply_enabled, keyword_detection_enabled, faq_enabled, llm_enabled"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "group_id": {"type": "integer", "required": False, "description": "群组数据库ID"},
            "group_name": {"type": "string", "required": False, "description": "群组/私聊名称（若按名称查找则必填其一）"},
            "auto_reply_enabled": {"type": "boolean", "required": False},
            "keyword_detection_enabled": {"type": "boolean", "required": False},
            "faq_enabled": {"type": "boolean", "required": False},
            "llm_enabled": {"type": "boolean", "required": False},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        gid = p.get("group_id")
        group_name = (p.get("group_name") or "").strip()
        svc = get_wechat_service()
        if gid is not None:
            group = svc.get_group(int(gid))
        elif group_name:
            groups, _ = svc.get_groups(limit=1, group_name=group_name)
            if not groups:
                raise ValueError(f"未找到群组: {group_name}")
            group = groups[0]
            gid = group.id
        else:
            raise ValueError("请提供 group_id 或 group_name")
        if not group:
            raise ValueError("群组不存在")
        update = {}
        if "auto_reply_enabled" in p and p["auto_reply_enabled"] is not None:
            update["auto_reply_enabled"] = p["auto_reply_enabled"]
        if "keyword_detection_enabled" in p and p["keyword_detection_enabled"] is not None:
            update["keyword_detection_enabled"] = p["keyword_detection_enabled"]
        if "faq_enabled" in p and p["faq_enabled"] is not None:
            update["faq_enabled"] = p["faq_enabled"]
        if "llm_enabled" in p and p["llm_enabled"] is not None:
            update["llm_enabled"] = p["llm_enabled"]
        if not update:
            return {"success": True, "message": "无变更"}
        from schemas.wechat import GroupUpdate
        try:
            updated = svc.update_group(gid, GroupUpdate(**update))
        except Exception as e:
            raise ValueError(str(e))
        if not updated:
            raise ValueError("更新失败")
        return {"success": True, "message": "已更新", "group_id": gid}
