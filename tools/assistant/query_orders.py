"""助手工具：查询订单列表"""
from typing import Dict, Any
from datetime import datetime
from decimal import Decimal
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.order import OrderSearchRequest, OrderStatus, PaymentStatus, PaymentMethod
from services.order_service import OrderService
from config.logging import api_logger


class AssistantQueryOrdersTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_query_orders"

    def get_description(self) -> str:
        return "搜索订单列表。支持 keyword, customer_id, status, start_date/end_date(ISO), 分页"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword": {"type": "string", "required": False, "description": "搜索关键词"},
            "customer_id": {"type": "integer", "required": False, "description": "客户ID"},
            "status": {"type": "string", "required": False, "description": "订单状态"},
            "payment_status": {"type": "string", "required": False, "description": "支付状态"},
            "start_date": {"type": "string", "required": False, "description": "开始日期 ISO"},
            "end_date": {"type": "string", "required": False, "description": "结束日期 ISO"},
            "page": {"type": "integer", "required": False, "description": "页码"},
            "page_size": {"type": "integer", "required": False, "description": "每页条数"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        page = int(p.get("page") or 1)
        page_size = min(int(p.get("page_size") or 20), 50)
        start_date = end_date = None
        if p.get("start_date"):
            try:
                start_date = datetime.fromisoformat(str(p["start_date"]).replace("Z", "+00:00"))
            except Exception:
                pass
        if p.get("end_date"):
            try:
                end_date = datetime.fromisoformat(str(p["end_date"]).replace("Z", "+00:00"))
            except Exception:
                pass
        status_enum = None
        if p.get("status"):
            try:
                status_enum = OrderStatus(str(p["status"]).strip().lower())
            except ValueError:
                pass
        payment_enum = None
        if p.get("payment_status"):
            try:
                payment_enum = PaymentStatus(str(p["payment_status"]).strip().lower())
            except ValueError:
                pass
        customer_id = p.get("customer_id")
        if customer_id is not None:
            customer_id = int(customer_id)
        req = OrderSearchRequest(
            keyword=(p.get("keyword") or "").strip() or None,
            customer_id=customer_id,
            status=status_enum,
            payment_status=payment_enum,
            start_date=start_date,
            end_date=end_date,
        )
        svc = OrderService(self.db)
        orders, total = svc.search_orders(req, page=page, page_size=page_size)
        items = []
        for o in orders:
            items.append({
                "id": o.id,
                "order_number": o.order_number,
                "customer_id": o.customer_id,
                "status": o.status,
                "payment_status": o.payment_status,
                "total_amount": str(o.total_amount) if o.total_amount is not None else None,
                "order_date": o.order_date.isoformat() if hasattr(o.order_date, "isoformat") else str(o.order_date),
            })
        return {"total": total, "page": page, "page_size": page_size, "orders": items}
