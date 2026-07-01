"""
查询订单工具
"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger


class QueryOrderTool(BaseTool):
    """查询订单工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        return "query_order"
    
    def get_description(self) -> str:
        return "查询订单信息"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            "order_id": {"type": "string", "required": False, "description": "订单ID或订单号"},
            "customer_phone": {"type": "string", "required": False, "description": "客户手机号"},
            "customer_name": {"type": "string", "required": False, "description": "客户姓名"},
            "status": {"type": "string", "required": False, "description": "订单状态"},
            "start_date": {"type": "string", "required": False, "description": "开始日期"},
            "end_date": {"type": "string", "required": False, "description": "结束日期"},
            "limit": {"type": "integer", "required": False, "description": "返回数量限制"}
        }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行查询订单"""
        params = tool_call.parameters
        
        try:
            # 构建查询条件
            query_conditions = {}
            if params.get("order_id"):
                query_conditions["order_id"] = params.get("order_id")
            if params.get("customer_phone"):
                query_conditions["customer_phone"] = params.get("customer_phone")
            if params.get("customer_name"):
                query_conditions["customer_name"] = params.get("customer_name")
            if params.get("status"):
                query_conditions["status"] = params.get("status")
            if params.get("start_date"):
                query_conditions["start_date"] = params.get("start_date")
            if params.get("end_date"):
                query_conditions["end_date"] = params.get("end_date")
            
            api_logger.info(f"[QueryOrderTool] 查询订单 - 条件: {query_conditions}")
            
            # TODO: 实际查询数据库
            mock_orders = [
                {
                    "order_id": "ORD_20240101120000",
                    "order_number": "ORD_20240101120000",
                    "customer_name": "张三",
                    "customer_phone": "13800138000",
                    "status": "pending",
                    "total_amount": 299.00,
                    "created_at": "2024-01-01T12:00:00"
                }
            ]
            
            return {
                "status": "success",
                "message": "订单查询成功",
                "orders": mock_orders,
                "total_count": len(mock_orders)
            }
            
        except Exception as e:
            api_logger.error(f"[QueryOrderTool] 订单查询失败: {str(e)}")
            return {
                "status": "error",
                "message": f"订单查询失败: {str(e)}"
            }

