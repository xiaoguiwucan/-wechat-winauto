"""
发送定位消息工具（企业微信第三方）
"""
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup
from models.wecom_third_party import WeComThirdPartyInstance
from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager


class SendLocationTool(BaseTool):
    """企业微信发送定位消息工具"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "send_location"

    def get_description(self) -> str:
        return "企业微信发送定位消息（标题、地址、经纬度）"

    def get_tool_type(self) -> ToolType:
        return ToolType.NOTIFICATION

    def get_timeout(self) -> int:
        return 300

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "title": {"type": "string", "required": True, "description": "位置标题"},
            "address": {"type": "string", "required": True, "description": "地址描述"},
            "latitude": {"type": "number", "required": True, "description": "纬度"},
            "longitude": {"type": "number", "required": True, "description": "经度"},
            "recipient_id": {
                "type": "string",
                "required": False,
                "description": "接收者 id 或群 id；不提供则使用当前会话的 group_id / group_name",
            },
        }

    def _get_wechat_config(self, request: ToolExecutionRequest) -> Optional[WeChatConfig]:
        try:
            if request.config_id:
                config = self.db.query(WeChatConfig).filter(WeChatConfig.id == request.config_id).first()
                if config:
                    return config
            if request.group_id:
                group = self.db.query(WeChatGroup).filter(
                    (WeChatGroup.group_id == request.group_id) | (WeChatGroup.group_name == request.group_id),
                    WeChatGroup.status == "active",
                ).first()
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(WeChatConfig.id == group.config_id).first()
                    if config:
                        return config
            if request.group_name:
                group = self.db.query(WeChatGroup).filter(
                    WeChatGroup.group_name == request.group_name,
                    WeChatGroup.status == "active",
                ).first()
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(WeChatConfig.id == group.config_id).first()
                    if config:
                        return config
            return None
        except Exception as e:
            api_logger.error(f"[SendLocationTool] 获取微信配置失败: {str(e)}", exc_info=True)
            return None

    def _get_wecom_instance(self, config: WeChatConfig) -> Optional[WeComThirdPartyInstance]:
        try:
            if not config.wxid:
                return None
            return self.db.query(WeComThirdPartyInstance).filter(
                WeComThirdPartyInstance.wecom_user_id == config.wxid,
                WeComThirdPartyInstance.status == 2,
            ).first()
        except Exception as e:
            api_logger.error(f"[SendLocationTool] 获取企业微信实例失败: {str(e)}", exc_info=True)
            return None

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters
        title = params.get("title")
        address = params.get("address")
        lat_raw = params.get("latitude")
        lon_raw = params.get("longitude")
        recipient_id = params.get("recipient_id")

        loc_id = f"LOC_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        def _err(msg: str) -> Dict[str, Any]:
            return {
                "location_id": loc_id,
                "status": "error",
                "message": msg,
                "title": title,
                "address": address,
                "recipient_id": recipient_id,
            }

        try:
            if not title or not str(title).strip():
                return _err("标题不能为空")
            if not address or not str(address).strip():
                return _err("地址不能为空")
            try:
                latitude = float(lat_raw)
                longitude = float(lon_raw)
            except (TypeError, ValueError):
                return _err("latitude 与 longitude 必须为有效数字")

            if not recipient_id:
                recipient_id = request.group_name or request.group_id
                if not recipient_id:
                    return _err("必须提供 recipient_id，或请求上下文中包含 group_id / group_name")

            config = self._get_wechat_config(request)
            if not config:
                return _err("无法解析企业微信配置，发送定位需要企业微信会话上下文")
            if config.account_type != "official":
                return _err("发送定位消息仅支持企业微信账号")

            instance = self._get_wecom_instance(config)
            if not instance:
                return _err("企业微信实例不存在或未登录")

            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config("wecom_third_party.server_url", "") or ""
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)

            send_result = wecom_service.send_location_message(
                guid=instance.guid,
                title=str(title).strip(),
                address=str(address).strip(),
                latitude=latitude,
                longitude=longitude,
                to_id=recipient_id,
                license_code=instance.license_code,
            )

            if send_result and not send_result.get("pending"):
                msg = "消息发送成功"
            else:
                msg = "消息发送请求已受理（可能超时）"

            return {
                "location_id": loc_id,
                "status": "success",
                "message": msg,
                "title": title,
                "address": address,
                "latitude": latitude,
                "longitude": longitude,
                "recipient_id": recipient_id,
            }
        except Exception as e:
            api_logger.error(f"[SendLocationTool] 发送定位失败: {str(e)}", exc_info=True)
            return {
                "location_id": loc_id,
                "status": "error",
                "message": f"发送定位失败: {str(e)}",
                "title": title,
                "address": address,
                "recipient_id": recipient_id,
            }
