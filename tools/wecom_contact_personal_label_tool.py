"""
企业微信第三方：为当前会话客户添加或删除个人标签
"""
from typing import Dict, Any, Optional

from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger
from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager
from tools.wecom_tool_helpers import (
    get_wechat_config,
    get_wecom_instance,
    resolve_contact_user_id,
)


class WeComContactPersonalLabelTool(BaseTool):
    """企业微信第三方：按名称为客户增删个人标签"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "wecom_contact_personal_label"

    def get_description(self) -> str:
        return (
            "企业微信第三方：为当前聊天的客户按名称添加或删除个人标签；"
            "无对应标签时添加会自动创建该个人标签后再打上。"
        )

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_timeout(self) -> int:
        return 120

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "tag_name": {
                "type": "string",
                "required": True,
                "description": "个人标签名称",
            },
            "action": {
                "type": "string",
                "required": True,
                "description": '操作："add" 添加，"remove" 删除',
            },
        }

    def _normalize_action(self, raw: Any) -> Optional[str]:
        if raw is None:
            return None
        s = str(raw).strip().lower()
        if s in ("add", "create", "1"):
            return "add"
        if s in ("remove", "delete", "del", "2"):
            return "remove"
        return None

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        params = tool_call.parameters or {}
        tag_name_raw = params.get("tag_name")
        tag_name = str(tag_name_raw).strip() if tag_name_raw is not None else ""
        action = self._normalize_action(params.get("action"))

        def _err(msg: str, **extra: Any) -> Dict[str, Any]:
            out: Dict[str, Any] = {
                "status": "error",
                "message": msg,
                "tag_name": tag_name,
                "action": action,
            }
            out.update(extra)
            return out

        if not tag_name:
            return _err("tag_name 不能为空")
        if not action:
            return _err('action 须为 "add" 或 "remove"')

        config = get_wechat_config(self.db, request)
        if not config:
            return _err("无法解析企业微信配置，需要企业微信会话上下文")
        if getattr(config, "account_type", None) != "official":
            return _err("该工具仅支持企业微信（official）账号")

        instance = get_wecom_instance(self.db, config)
        if not instance:
            return _err("企业微信实例不存在或未登录")
        owner_id = (instance.wecom_user_id or "").strip()
        if not owner_id:
            return _err("实例缺少 wecom_user_id，无法设置个人标签归属")

        contact_user_id = resolve_contact_user_id(request)
        if not contact_user_id:
            return _err("无法解析当前客户 userId，请确保会话上下文中包含发送人信息")

        config_manager = get_config_manager(self.db)
        server_url = config_manager.get_config("wecom_third_party.server_url", "") or ""
        svc = WeComThirdPartyService(server_url=server_url, db=self.db)
        guid = instance.guid
        license_code = instance.license_code

        try:
            labels = svc.list_personal_labels_full(guid, license_code)
            row = WeComThirdPartyService._find_child_personal_label_by_name(labels, tag_name)

            if action == "remove":
                if not row:
                    return {
                        "status": "success",
                        "message": "未找到同名个人标签，跳过删除",
                        "tag_name": tag_name,
                        "action": action,
                        "skipped": True,
                    }
                label_id = str(row.get("labelId") or "").strip()
                super_id = str(row.get("groupId") or "").strip()
                if not label_id or not super_id:
                    return _err("标签数据不完整，无法删除")
                svc.contact_edit_label(
                    guid,
                    license_code,
                    2,
                    [
                        {
                            "labelIdList": [label_id],
                            "labelSuperIdList": [super_id],
                            "labelOwnerList": [owner_id],
                            "userId": contact_user_id,
                        }
                    ],
                )
                return {
                    "status": "success",
                    "message": "已请求从客户移除该个人标签",
                    "tag_name": tag_name,
                    "action": action,
                    "contact_user_id": contact_user_id,
                }

            add_result = svc.add_personal_label_by_name(
                guid=guid,
                license_code=license_code,
                owner_id=owner_id,
                user_id=contact_user_id,
                tag_name=tag_name,
            )
            if not add_result.get("success"):
                return _err(add_result.get("message") or "为客户添加个人标签失败")
            return {
                "status": "success",
                "message": "已请求为客户添加该个人标签",
                "tag_name": tag_name,
                "action": action,
                "contact_user_id": contact_user_id,
            }
        except Exception as e:
            api_logger.error(
                f"[WeComContactPersonalLabelTool] 执行失败: {e}", exc_info=True
            )
            return _err(f"操作失败: {e}")
