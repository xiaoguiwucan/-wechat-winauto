"""助手工具：获取订单详情"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from services.order_service import OrderService
from config.logging import api_logger


class AssistantGetOrderDetailTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_get_order_detail"

    def get_description(self) -> str:
        return "根据订单ID或订单号获取订单详情（含客户与订单项）"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "order_id": {"type": "integer", "required": False, "description": "订单ID"},
            "order_number": {"type": "string", "required": False, "description": "订单号（与 order_id 二选一）"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        svc = OrderService(self.db)
        order = None
        if p.get("order_id") is not None:
            order = svc.get_order(int(p["order_id"]))
        elif (p.get("order_number") or "").strip():
            order = svc.get_order_by_number(str(p["order_number"]).strip())
        if not order:
            return {"found": False, "message": "订单不存在"}
        customer = getattr(order, "customer", None)
        items = getattr(order, "order_items", []) or []
        return {
            "found": True,
            "id": order.id,
            "order_number": order.order_number,
            "customer_id": order.customer_id,
            "customer_name": getattr(customer, "name", None) if customer else None,
            "customer_phone": getattr(customer, "phone", None) if customer else None,
            "status": order.status,
            "payment_status": order.payment_status,
            "total_amount": str(order.total_amount) if order.total_amount is not None else None,
            "order_date": order.order_date.isoformat() if hasattr(order.order_date, "isoformat") else str(order.order_date),
            "shipping_name": getattr(order, "shipping_name", None),
            "shipping_phone": getattr(order, "shipping_phone", None),
            "shipping_address": getattr(order, "shipping_address", None),
            "items": [
                {
                    "product_name": getattr(i, "product_name", ""),
                    "quantity": getattr(i, "quantity", 0),
                    "unit_price": str(getattr(i, "unit_price", 0)),
                    "total_price": str(getattr(i, "total_price", 0)),
                }
                for i in items
            ],
        }
