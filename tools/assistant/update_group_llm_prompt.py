"""助手工具：更新群组 LLM 提示词（可用于批量改闲鱼/微信群提示词）"""
from typing import Dict, Any

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.wechat import GroupUpdate
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class AssistantUpdateGroupLlmPromptTool(BaseTool):
    def get_name(self) -> str:
        return "assistant_update_group_llm_prompt"

    def get_description(self) -> str:
        return "更新指定群组的大模型提示词(llm_prompt)。可用于闲鱼宝贝或微信群的提示词修改。必填：group_id(数据库ID) 或 group_name；llm_prompt(新提示词内容)。批量修改多个群时请多次调用或先查询群列表取得 group_id"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "group_id": {"type": "integer", "required": False, "description": "群组数据库ID"},
            "group_name": {"type": "string", "required": False, "description": "群组/私聊名称（与 group_id 二选一）"},
            "llm_prompt": {"type": "string", "required": True, "description": "新的大模型提示词内容"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        gid = p.get("group_id")
        group_name = (p.get("group_name") or "").strip()
        llm_prompt = p.get("llm_prompt")
        if llm_prompt is None:
            raise ValueError("llm_prompt 必填")
        llm_prompt = str(llm_prompt).strip()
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
        updated = svc.update_group(gid, GroupUpdate(llm_prompt=llm_prompt))
        if not updated:
            raise ValueError("更新失败")
        return {"success": True, "message": "群组提示词已更新", "group_id": gid, "group_name": getattr(updated, "group_name", "")}
