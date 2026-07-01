"""
为好友设置备注和标签工具（个人微信 3.9 / 企业微信第三方 API）
"""
from typing import Dict, Any, Optional, List
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from core.wechat_manager import get_wechat_service
from config.logging import api_logger
from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager
from tools.wecom_tool_helpers import (
    get_wechat_config,
    get_wecom_instance,
    resolve_contact_user_id,
)


class SetFriendRemarkTagTool(BaseTool):
    """为已添加好友设置备注和/或单个标签"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "set_friend_remark_tag"

    def get_description(self) -> str:
        return (
            "为好友设置备注和/或单个标签；个人微信可先删除指定标签再添加新标签。"
            "个人微信：需先切换到目标好友聊天，通过客户端 UI 设置；"
            "remove_tags 仅个人微信支持。"
            "企业微信第三方：通过 API 更新当前会话外部联系人的备注，"
            "tags 为追加个人标签（保留已有标签）；需会话上下文含客户 userId。"
        )

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_timeout(self) -> int:
        return 120

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "remark": {
                "type": "string",
                "required": False,
                "description": "好友备注",
            },
            "tags": {
                "type": "string",
                "required": False,
                "description": "单个好友标签",
            },
            "remove_tags": {
                "type": "array",
                "items": {"type": "string"},
                "required": False,
                "description": "要删除的好友标签列表；仅个人微信支持，会先删除再添加 tags",
            },
            "recipient": {
                "type": "string",
                "required": False,
                "description": "好友昵称；个人微信不提供则从当前会话解析；企业微信仅作日志",
            },
        }

    @staticmethod
    def _resolve_recipient(
        params: Dict[str, Any], request: ToolExecutionRequest
    ) -> str:
        recipient = (params.get("recipient") or "").strip()
        if recipient:
            return recipient

        group_name = (request.group_name or "").strip()
        if group_name:
            return group_name

        ctx = request.context or {}
        user_info = ctx.get("user_info") if isinstance(ctx, dict) else None
        if isinstance(user_info, dict):
            name = (user_info.get("name") or "").strip()
            if name:
                return name

        return ""

    @staticmethod
    def _parse_remove_tags(raw: Any) -> List[str]:
        if raw is None:
            return []
        if isinstance(raw, list):
            return [str(t).strip() for t in raw if str(t).strip()]
        if isinstance(raw, str):
            return [t.strip() for t in raw.split(",") if t.strip()]
        text = str(raw).strip()
        return [text] if text else []

    async def _execute_wecom(
        self,
        request: ToolExecutionRequest,
        remark: Optional[str],
        tags: Optional[str],
        recipient: str,
        op_id: str,
    ) -> Dict[str, Any]:
        def _result(status: str, message: str, **extra) -> Dict[str, Any]:
            return {
                "op_id": op_id,
                "status": status,
                "message": message,
                "remark": remark or None,
                "tags": tags or None,
                "recipient": recipient or None,
                **extra,
            }

        config = get_wechat_config(self.db, request)
        if not config:
            return _result("error", "无法解析企业微信配置，需要企业微信会话上下文")
        if getattr(config, "account_type", None) != "official":
            return _result("error", "企业微信分支仅支持 official 账号")

        instance = get_wecom_instance(self.db, config)
        if not instance:
            return _result("error", "企业微信实例不存在或未登录")

        owner_id = (instance.wecom_user_id or "").strip()
        if not owner_id:
            return _result("error", "实例缺少 wecom_user_id，无法更新外部联系人")

        contact_user_id = resolve_contact_user_id(request)
        if not contact_user_id:
            return _result(
                "error",
                "无法解析当前客户 userId，请确保会话上下文中包含 user_info.id 或 sender_id",
            )

        config_manager = get_config_manager(self.db)
        server_url = config_manager.get_config("wecom_third_party.server_url", "") or ""
        svc = WeComThirdPartyService(server_url=server_url, db=self.db)

        api_logger.info(
            f"[SetFriendRemarkTagTool] 企微更新备注/标签 - userId: {contact_user_id}, "
            f"display: {recipient!r}, remark: {remark!r}, tags: {tags!r}"
        )

        result = svc.update_external_contact_remark_and_tag(
            guid=instance.guid,
            license_code=instance.license_code,
            owner_id=owner_id,
            user_id=contact_user_id,
            remark=remark,
            tag_name=tags,
        )
        if result.get("success"):
            return _result(
                "success",
                result.get("message") or "设置成功",
                contact_user_id=contact_user_id,
                pending=result.get("pending"),
            )
        return _result(
            "error",
            result.get("message") or "设置备注和标签失败",
            contact_user_id=contact_user_id,
        )

    async def execute(
        self, tool_call: ToolCall, request: ToolExecutionRequest
    ) -> Dict[str, Any]:
        params = tool_call.parameters
        remark_raw = params.get("remark")
        tags_raw = params.get("tags")
        remark = str(remark_raw).strip() if remark_raw is not None else ""
        tags = str(tags_raw).strip() if tags_raw is not None else ""
        remove_tags = self._parse_remove_tags(params.get("remove_tags"))
        recipient = self._resolve_recipient(params, request)
        op_id = f"REMARK_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        def _result(status: str, message: str, **extra) -> Dict[str, Any]:
            return {
                "op_id": op_id,
                "status": status,
                "message": message,
                "remark": remark or None,
                "tags": tags or None,
                "remove_tags": remove_tags or None,
                "recipient": recipient or None,
                **extra,
            }

        try:
            if not remark and not tags and not remove_tags:
                return _result("error", "remark、tags、remove_tags 至少提供一个")

            config = get_wechat_config(self.db, request)

            if config and config.account_type == "official":
                if remove_tags:
                    return _result(
                        "error", "删除标签暂不支持企业微信，仅个人微信支持"
                    )
                return await self._execute_wecom(
                    request,
                    remark if remark else None,
                    tags if tags else None,
                    recipient,
                    op_id,
                )

            if config and config.account_type == "xianyu":
                return _result("error", "设置好友备注和标签暂不支持闲鱼账号")

            if not recipient:
                return _result(
                    "error",
                    "必须提供 recipient，或请求上下文中包含 group_name / user_info.name",
                )

            api_logger.info(
                f"[SetFriendRemarkTagTool] 设置备注/标签 - 好友: {recipient}, "
                f"remark: {remark!r}, tags: {tags!r}, remove_tags: {remove_tags!r}"
            )

            wechat_service = get_wechat_service()
            send_result = wechat_service.set_friend_remark_and_tags(
                recipient,
                remark or None,
                tags or None,
                remove_tags=remove_tags or None,
            )

            if send_result.get("success"):
                local_catalog_sync = None
                if config and getattr(config, "account_type", None) == "personal":
                    try:
                        local_catalog_sync = wechat_service.sync_friend_tags_to_catalog(
                            config.id,
                            recipient,
                            tags or None,
                            remove_tags or None,
                        )
                        if not local_catalog_sync.get("success"):
                            api_logger.warning(
                                f"[SetFriendRemarkTagTool] 本地目录标签同步失败: "
                                f"{local_catalog_sync.get('message')}"
                            )
                    except Exception as sync_err:
                        api_logger.warning(
                            f"[SetFriendRemarkTagTool] 本地目录标签同步异常: {sync_err}"
                        )
                        local_catalog_sync = {
                            "success": False,
                            "message": str(sync_err),
                        }
                return _result(
                    "success",
                    send_result.get("message") or "设置成功",
                    local_catalog_sync=local_catalog_sync,
                )

            return _result(
                "error",
                send_result.get("message") or "设置备注和标签失败",
            )
        except RuntimeError as e:
            api_logger.error(f"[SetFriendRemarkTagTool] 微信服务未初始化: {str(e)}")
            return _result("error", f"微信服务未初始化: {str(e)}")
        except Exception as e:
            api_logger.error(
                f"[SetFriendRemarkTagTool] 设置备注和标签失败: {str(e)}", exc_info=True
            )
            return _result("error", f"设置备注和标签失败: {str(e)}")
