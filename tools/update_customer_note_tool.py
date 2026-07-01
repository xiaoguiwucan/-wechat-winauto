"""
更新客户备注工具
"""
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.order import CustomerCreate, CustomerUpdate
from services.order_service import OrderService
from config.logging import api_logger


class UpdateCustomerNoteTool(BaseTool):
    """更新客户备注工具"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "update_customer_note"

    def get_description(self) -> str:
        return "根据用户信息（用户名或客户ID）更新客户备注；不传用户信息时使用当前发送人。传入新备注内容即可。"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "user_info": {
                "type": "string",
                "required": False,
                "description": "客户用户名或客户ID，不传则使用当前发送人",
            },
            "note": {
                "type": "string",
                "required": True,
                "description": "新的备注内容",
            },
        }

    async def execute(
        self, tool_call: ToolCall, request: ToolExecutionRequest
    ) -> Dict[str, Any]:
        """执行更新客户备注"""
        params = tool_call.parameters
        note = (params.get("note") or "").strip()
        if not note:
            return {"status": "error", "message": "备注不能为空"}

        order_service = OrderService(self.db)
        customer = None
        user_info_raw = params.get("user_info")
        user_info = (user_info_raw or "").strip() if user_info_raw is not None else ""

        # 用于未找到时创建客户的名称与 wechat_id
        create_name: Optional[str] = None
        create_wechat_id: Optional[str] = None

        if user_info:
            # 先尝试按整数解析为 customer_id
            customer_id = None
            try:
                customer_id = int(user_info)
                customer = order_service.get_customer(customer_id)
            except (TypeError, ValueError):
                pass
            if customer is None and (customer_id is None or not str(user_info).isdigit()):
                # 按用户名查（非数字或按 id 未找到时）
                customer = order_service.customer_repo.find_customer_by_identifiers(
                    name=user_info,
                    wechat_id=user_info,
                )
            if customer is None:
                create_name = user_info if not str(user_info).isdigit() else f"客户{user_info}"
                create_wechat_id = user_info if str(user_info).isdigit() else None
        else:
            # 使用发送人信息
            context = request.context or {}
            user_info_dict = context.get("user_info") or {}
            sender_name = context.get("sender_name") or user_info_dict.get("name")
            sender_id = (
                context.get("sender_id")
                or user_info_dict.get("id")
                or request.user_id
            )
            if not sender_name and not sender_id:
                api_logger.warning(
                    "[UpdateCustomerNoteTool] 未提供 user_info 且无法从 request 解析发送人"
                )
                return {
                    "status": "error",
                    "message": "未提供用户信息且无法从当前会话解析发送人，请传入 user_info 或确保 request 中包含 sender_name/sender_id 或 user_info",
                }
            customer = order_service.customer_repo.find_customer_by_identifiers(
                name=sender_name,
                wechat_id=sender_id,
            )
            if customer is None:
                create_name = sender_name or sender_id or "未知客户"
                create_wechat_id = sender_id

        if not customer:
            # 未找到则创建客户并设置备注
            try:
                customer_data = CustomerCreate(
                    name=create_name or "未知客户",
                    wechat_id=create_wechat_id,
                    notes=note,
                )
                customer = order_service.create_customer(customer_data)
                api_logger.info(
                    f"[UpdateCustomerNoteTool] 已创建客户并设置备注: id={customer.id}, name={customer.name}"
                )
                return {
                    "status": "success",
                    "message": "已创建客户并设置备注",
                    "customer_id": customer.id,
                    "customer_name": customer.name,
                }
            except ValueError as e:
                api_logger.warning(f"[UpdateCustomerNoteTool] 创建客户失败(业务校验): {e}")
                return {"status": "error", "message": f"创建客户失败: {str(e)}"}
            except Exception as e:
                api_logger.error(
                    f"[UpdateCustomerNoteTool] 创建客户失败: {e}",
                    exc_info=True,
                )
                return {"status": "error", "message": f"创建客户失败: {str(e)}"}

        try:
            updated = order_service.update_customer(
                customer.id, CustomerUpdate(notes=note)
            )
        except Exception as e:
            api_logger.error(
                f"[UpdateCustomerNoteTool] 更新客户备注失败: {e}",
                exc_info=True,
            )
            return {"status": "error", "message": f"更新客户备注失败: {str(e)}"}

        if not updated:
            return {"status": "error", "message": "更新客户备注失败"}

        return {
            "status": "success",
            "message": "备注已更新",
            "customer_id": customer.id,
            "customer_name": customer.name,
        }
