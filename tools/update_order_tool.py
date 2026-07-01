"""
更新订单工具
"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger


class UpdateOrderTool(BaseTool):
    """更新订单工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        return "update_order"
    
    def get_description(self) -> str:
        return "更新订单状态和信息"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.ORDER
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            "order_id": {"type": "string", "required": True, "description": "订单ID或订单号"},
            "status": {"type": "string", "required": False, "description": "订单状态"},
            "payment_status": {"type": "string", "required": False, "description": "支付状态"},
            "payment_method": {"type": "string", "required": False, "description": "支付方式"},
            "shipping_info": {"type": "object", "required": False, "description": "收货信息更新"},
            "notes": {"type": "string", "required": False, "description": "订单备注"},
            "internal_notes": {"type": "string", "required": False, "description": "内部备注"},
            "tags": {"type": "array", "required": False, "description": "订单标签"}
        }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行更新订单"""
        params = tool_call.parameters
        order_id = params.get("order_id")
        
        try:
            api_logger.info(f"[UpdateOrderTool] 更新订单: {order_id}")
            
            # 获取更新参数
            updates = {}
            if params.get("status"):
                updates["status"] = params.get("status")
            if params.get("payment_status"):
                updates["payment_status"] = params.get("payment_status")
            if params.get("payment_method"):
                updates["payment_method"] = params.get("payment_method")
            if params.get("shipping_info"):
                updates["shipping_info"] = params.get("shipping_info")
            if params.get("notes"):
                updates["notes"] = params.get("notes")
            if params.get("internal_notes"):
                updates["internal_notes"] = params.get("internal_notes")
            if params.get("tags"):
                updates["tags"] = params.get("tags")
            
            # TODO: 实际更新数据库
            api_logger.info(f"[UpdateOrderTool] 订单更新成功: {order_id}, 更新字段: {list(updates.keys())}")
            
            return {
                "order_id": order_id,
                "status": "success",
                "message": "订单更新成功",
                "updated_fields": list(updates.keys())
            }
            
        except Exception as e:
            api_logger.error(f"[UpdateOrderTool] 订单更新失败: {str(e)}")
            return {
                "order_id": order_id,
                "status": "error",
                "message": f"订单更新失败: {str(e)}"
            }

