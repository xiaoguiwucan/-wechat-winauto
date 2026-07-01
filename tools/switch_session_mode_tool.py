"""
会话接管切换工具
"""
from datetime import datetime
from typing import Dict, Any, Optional

from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.wechat_manager import get_wechat_service
from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup


class SwitchSessionModeTool(BaseTool):
    """切换当前会话为人工接管或机器人回复"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "switch_session_mode"

    def get_description(self) -> str:
        return "切换当前会话模式：mode=human(人工接管) 或 mode=bot(机器人回复)"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "mode": {
                "type": "string",
                "required": True,
                "description": "会话模式：human(人工接管) 或 bot(机器人回复)",
            },
            # "chat_id": {
            #     "type": "string",
            #     "required": False,
            #     "description": "会话ID。不传时优先使用 request.group_id，再回退 request.group_name",
            # },
            #"config_id": {
            #    "type": "integer",
            #    "required": False,
            #    "description": "微信配置ID。闲鱼场景建议传入，避免同名会话误判",
            #},
        }

    def _resolve_config(self, request: ToolExecutionRequest, params: Dict[str, Any]) -> Optional[WeChatConfig]:
        config_id_param = params.get("config_id")
        if config_id_param is not None:
            try:
                return self.db.query(WeChatConfig).filter(WeChatConfig.id == int(config_id_param)).first()
            except Exception:
                return None
        if request.config_id:
            return self.db.query(WeChatConfig).filter(WeChatConfig.id == request.config_id).first()
        group_id = (request.group_id or "").strip()
        group_name = (request.group_name or "").strip()
        if group_id:
            group = self.db.query(WeChatGroup).filter(
                (WeChatGroup.group_id == group_id) | (WeChatGroup.group_name == group_id),
                WeChatGroup.status == "active",
            ).first()
            if group and group.config_id:
                return self.db.query(WeChatConfig).filter(WeChatConfig.id == group.config_id).first()
        if group_name:
            group = self.db.query(WeChatGroup).filter(
                WeChatGroup.group_name == group_name,
                WeChatGroup.status == "active",
            ).first()
            if group and group.config_id:
                return self.db.query(WeChatConfig).filter(WeChatConfig.id == group.config_id).first()
        return None

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters or {}
        mode = (params.get("mode") or "").strip().lower()
        chat_id = (params.get("chat_id") or "").strip()
        switch_id = f"SWITCH_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        if not chat_id:
            chat_id = (request.group_id or "").strip() or (request.group_name or "").strip()

        if not chat_id:
            return {
                "switch_id": switch_id,
                "status": "error",
                "message": "缺少会话标识：请提供 chat_id，或在请求上下文中包含 group_id/group_name",
                "chat_id": None,
                "mode": mode or None,
                "manual_takeover": None,
            }

        if mode not in ("human", "bot"):
            return {
                "switch_id": switch_id,
                "status": "error",
                "message": "mode 仅支持 human 或 bot",
                "chat_id": chat_id,
                "mode": mode or None,
                "manual_takeover": None,
            }

        enabled = mode == "human"
        try:
            config = self._resolve_config(request=request, params=params)
            account_type = (getattr(config, "account_type", "") or "").strip().lower()

            # 闲鱼使用独立的接管状态存储：key=(config_id, message_group_id)
            if account_type == "xianyu":
                if not config or not getattr(config, "id", None):
                    raise ValueError("闲鱼会话切换需要有效的 config_id")
                # 延迟导入，避免 tools <-> services 在启动阶段出现循环导入
                from services.xianyu_service import XianyuService
                XianyuService.set_manual_takeover(
                    config_id=int(config.id),
                    message_group_id=chat_id,
                    enabled=enabled,
                )
            else:
                # 个人微信与企业微信共用 WeChatService 的会话接管状态
                service = get_wechat_service()
                service.set_manual_takeover(chat_id=chat_id, enabled=enabled)

            api_logger.info(
                "[SwitchSessionModeTool] 会话模式切换成功: chat_id=%s, mode=%s, manual_takeover=%s, account_type=%s",
                chat_id,
                mode,
                enabled,
                account_type or "unknown",
            )
            return {
                "switch_id": switch_id,
                "status": "success",
                "message": "会话模式已更新",
                "chat_id": chat_id,
                "mode": mode,
                "manual_takeover": enabled,
                "account_type": account_type or "unknown",
            }
        except Exception as e:
            api_logger.error(f"[SwitchSessionModeTool] 会话模式切换失败: {e}", exc_info=True)
            return {
                "switch_id": switch_id,
                "status": "error",
                "message": f"会话模式切换失败: {e}",
                "chat_id": chat_id,
                "mode": mode,
                "manual_takeover": None,
            }
