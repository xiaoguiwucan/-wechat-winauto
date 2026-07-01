"""
创建消息群发配置工具
"""
from typing import Dict, Any, Optional, List
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.schedule_manager import get_schedule_manager
from schemas.wechat import BroadcastConfigCreate
from services.unified_broadcast_service import UnifiedBroadcastService
from utils.wechat_config_resolver import resolve_config_id
from config.logging import api_logger


def _parse_date(value: Any) -> Optional[datetime]:
    """将日期字符串或 datetime 转为 datetime，失败返回 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value.strip()[:10], "%Y-%m-%d")
        except ValueError:
            pass
    return None


class CreateBroadcastConfigTool(BaseTool):
    """创建消息群发配置工具"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "create_broadcast_config"

    def get_description(self) -> str:
        return "创建消息群发配置，支持定时发送（每天/每周/每月/指定日期）、发送时间、目标群组、消息类型与内容、配置名称"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "name": {
                "type": "string",
                "required": True,
                "description": "配置名称",
            },
            "schedule_type": {
                "type": "string",
                "required": True,
                "description": "定时类型: daily(每天), weekly(每周), monthly(每月), once(指定日期)",
            },
            "schedule_time": {
                "type": "string",
                "required": True,
                "description": "点模式 HH:mm（如 09:00）；时段内重复为 开始|结束|间隔秒，如 09:00|18:00|1800（每30分钟）",
            },
            "group_names": {
                "type": "array",
                "required": True,
                "description": "目标群组/私聊名称列表",
            },
            "message_type": {
                "type": "string",
                "required": True,
                "description": "消息类型: text, image, file",
            },
            "message_content": {
                "type": "string",
                "required": True,
                "description": "消息内容",
            },
            # "config_id": {
            #     "type": "integer",
            #     "required": False,
            #     "description": "微信配置ID，个人微信不需要传，不传则从当前会话解析",
            # },
            "weekdays": {
                "type": "array",
                "required": False,
                "description": "每周发送的星期 [0-6]，0=周一；schedule_type 为 weekly 时必填，如 [1,3,5]",
            },
            "month_days": {
                "type": "array",
                "required": False,
                "description": "每月发送的日期 [1-31]；schedule_type 为 monthly 时必填，如 [1,15]",
            },
            "start_date": {
                "type": "string",
                "required": False,
                "description": "指定日期，格式 YYYY-MM-DD；schedule_type 为 once 时必填",
            },
            "description": {
                "type": "string",
                "required": False,
                "description": "配置描述",
            },
            "end_date": {
                "type": "string",
                "required": False,
                "description": "结束日期，格式 YYYY-MM-DD",
            },
            "status": {
                "type": "string",
                "required": False,
                "description": "状态: active, inactive, paused，默认 active",
            },
            "enabled": {
                "type": "boolean",
                "required": False,
                "description": "是否启用，默认 true",
            },
            "retry_count": {
                "type": "integer",
                "required": False,
                "description": "重试次数，默认 3",
            },
            "retry_interval": {
                "type": "integer",
                "required": False,
                "description": "重试间隔(秒)，默认 300",
            },
            "priority": {
                "type": "integer",
                "required": False,
                "description": "优先级，数字越小越高，默认 0",
            },
        }

    async def execute(
        self, tool_call: ToolCall, request: ToolExecutionRequest
    ) -> Dict[str, Any]:
        """执行创建群发配置"""
        params = tool_call.parameters

        # 1. 解析 config_id
        config_id = params.get("config_id")
        if config_id is not None:
            try:
                config_id = int(config_id)
            except (TypeError, ValueError):
                config_id = None
        if config_id is None:
            config_id = resolve_config_id(self.db, request)
        if config_id is None:
            api_logger.warning(
                "[CreateBroadcastConfigTool] 未提供 config_id 且无法从 request 解析"
            )
            return {
                "status": "error",
                "message": "未提供微信配置ID且无法从当前会话解析，请传入 config_id 或确保 request 中包含 config_id/group_id/group_name",
            }

        name = params.get("name") or ""
        schedule_type = (params.get("schedule_type") or "").strip().lower()
        schedule_time = (params.get("schedule_time") or "").strip()
        group_names = params.get("group_names")
        message_type = (params.get("message_type") or "text").strip().lower()
        message_content = params.get("message_content") or ""

        if not name:
            return {"status": "error", "message": "配置名称不能为空"}
        if schedule_type not in ("daily", "weekly", "monthly", "once"):
            return {
                "status": "error",
                "message": "schedule_type 必须为 daily, weekly, monthly 或 once",
            }
        if not schedule_time:
            return {"status": "error", "message": "发送时间 schedule_time 不能为空"}
        if not isinstance(group_names, list) or len(group_names) == 0:
            return {"status": "error", "message": "目标群组 group_names 不能为空且必须为列表"}
        if message_type not in ("text", "image", "file", "video"):
            return {"status": "error", "message": "message_type 必须为 text, image, file 或 video"}
        if not message_content:
            return {"status": "error", "message": "消息内容不能为空"}

        if schedule_type == "weekly":
            weekdays = params.get("weekdays")
            if not weekdays or not isinstance(weekdays, list):
                return {"status": "error", "message": "每周类型必须提供 weekdays，如 [1,3,5]"}
        else:
            weekdays = params.get("weekdays")

        if schedule_type == "monthly":
            month_days = params.get("month_days")
            if not month_days or not isinstance(month_days, list):
                return {"status": "error", "message": "每月类型必须提供 month_days，如 [1,15]"}
        else:
            month_days = params.get("month_days")

        if schedule_type == "once":
            start_date_str = params.get("start_date")
            if not start_date_str:
                return {"status": "error", "message": "指定日期类型必须提供 start_date，格式 YYYY-MM-DD"}
            start_date = _parse_date(start_date_str)
            if start_date is None:
                return {"status": "error", "message": "start_date 格式错误，请使用 YYYY-MM-DD"}
        else:
            start_date = _parse_date(params.get("start_date"))

        end_date = _parse_date(params.get("end_date"))

        description = params.get("description")
        status = params.get("status") or "active"
        enabled = params.get("enabled") if params.get("enabled") is not None else True
        retry_count = params.get("retry_count") if params.get("retry_count") is not None else 3
        retry_interval = params.get("retry_interval") if params.get("retry_interval") is not None else 300
        priority = params.get("priority") if params.get("priority") is not None else 0

        try:
            config_data = BroadcastConfigCreate(
                name=name,
                description=description,
                group_names=group_names,
                config_id=config_id,
                message_type=message_type,
                message_content=message_content,
                schedule_type=schedule_type,
                schedule_time=schedule_time,
                weekdays=weekdays,
                month_days=month_days,
                start_date=start_date,
                end_date=end_date,
                status=status,
                enabled=enabled,
                retry_count=retry_count,
                retry_interval=retry_interval,
                priority=priority,
            )
        except Exception as e:
            api_logger.error(f"[CreateBroadcastConfigTool] 构建配置参数失败: {e}")
            return {"status": "error", "message": f"参数校验失败: {str(e)}"}

        try:
            schedule_manager = get_schedule_manager()
            if schedule_manager is None:
                api_logger.warning(
                    "[CreateBroadcastConfigTool] 调度管理器未初始化，创建配置后不会自动启动调度器"
                )
            service = UnifiedBroadcastService(
                self.db, schedule_manager=schedule_manager
            )
            result = service.create_config(config_data)
        except Exception as e:
            api_logger.error(f"[CreateBroadcastConfigTool] 创建群发配置失败: {e}", exc_info=True)
            return {"status": "error", "message": f"创建群发配置失败: {str(e)}"}

        code = result.get("code", 0)
        message = result.get("message", "")
        data = result.get("data") or {}

        if code != 200:
            return {
                "status": "error",
                "message": message or "创建群发配置失败",
            }

        return {
            "status": "success",
            "message": message or "群发配置创建成功",
            "config_id": data.get("id"),
            "config_name": data.get("name"),
            "next_run": data.get("next_run"),
        }
