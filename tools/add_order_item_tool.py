"""
添加订单条目工具
"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger


class AddOrderItemTool(BaseTool):
    """添加订单条目工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        return "add_order_item"
    
    def get_description(self) -> str:
        return "向现有订单添加商品条目"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.ORDER
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            "order_id": {"type": "string", "required": True, "description": "订单ID或订单号"},
            "order_item": {
                "type": "object",
                "required": True,
                "description": "订单条目信息",
                "properties": {
                    "product_id": {"type": "string", "required": False, "description": "产品ID"},
                    "product_name": {"type": "string", "required": True, "description": "产品名称"},
                    "product_sku": {"type": "string", "required": False, "description": "产品SKU"},
                    "quantity": {"type": "integer", "required": True, "description": "数量"},
                    "unit_price": {"type": "number", "required": True, "description": "单价"},
                    "specifications": {"type": "object", "required": False, "description": "产品规格"},
                    "material": {"type": "string", "required": False, "description": "材质"},
                    "color": {"type": "string", "required": False, "description": "颜色"},
                    "size": {"type": "string", "required": False, "description": "尺寸"},
                    "notes": {"type": "string", "required": False, "description": "条目备注"}
                }
            }
        }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行添加订单条目"""
        params = tool_call.parameters
        order_id = params.get("order_id")
        order_item = params.get("order_item")
        
        try:
            api_logger.info(f"[AddOrderItemTool] 向订单 {order_id} 添加商品: {order_item.get('product_name')}")
            
            # TODO: 实际添加订单条目到数据库
            
            return {
                "order_id": order_id,
                "status": "success",
                "message": "订单条目添加成功",
                "item": order_item
            }
            
        except Exception as e:
            api_logger.error(f"[AddOrderItemTool] 添加订单条目失败: {str(e)}")
            return {
                "order_id": order_id,
                "status": "error",
                "message": f"添加订单条目失败: {str(e)}"
            }

