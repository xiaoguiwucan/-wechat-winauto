"""
创建订单工具
"""
from typing import Dict, Any
from datetime import datetime
from decimal import Decimal
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.order import OrderCreate, OrderItemCreate
from schemas.wechat import MessageSend, MessageType
from services.order_service import OrderService
from core.wechat_manager import get_wechat_service
from config.logging import api_logger


class CreateOrderTool(BaseTool):
    """创建订单工具"""
    
    def __init__(self, db: Session):
        self.db = db
        self.order_service = OrderService(db)
    
    def get_name(self) -> str:
        return "create_order"
    
    def get_description(self) -> str:
        return "创建新订单"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.ORDER
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            # 客户信息
            "customer_info": {
                "type": "object",
                "required": True,
                "description": "客户信息",
                "properties": {
                    "name": {"type": "string", "required": True, "description": "客户姓名"},
                    "phone": {"type": "string", "required": True, "description": "手机号码"},
                    "email": {"type": "string", "required": False, "description": "邮箱地址"},
                    "company": {"type": "string", "required": False, "description": "公司名称"},
                    "address": {"type": "string", "required": False, "description": "详细地址"},
                    "city": {"type": "string", "required": False, "description": "城市"},
                    "province": {"type": "string", "required": False, "description": "省份"},
                    "wechat_id": {"type": "string", "required": False, "description": "微信号"}
                }
            },
            # 订单商品条目
            "order_items": {
                "type": "array",
                "required": True,
                "description": "订单商品条目列表",
                "items": {
                    "type": "object",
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
            },
            # 收货信息
            "shipping_info": {
                "type": "object",
                "required": False,
                "description": "收货信息",
                "properties": {
                    "shipping_name": {"type": "string", "required": False, "description": "收货人姓名"},
                    "shipping_phone": {"type": "string", "required": False, "description": "收货人电话"},
                    "shipping_address": {"type": "string", "required": False, "description": "收货地址"},
                    "shipping_city": {"type": "string", "required": False, "description": "收货城市"},
                    "shipping_province": {"type": "string", "required": False, "description": "收货省份"},
                    "shipping_postal_code": {"type": "string", "required": False, "description": "收货邮编"}
                }
            },
            # 订单其他信息
            "order_info": {
                "type": "object",
                "required": False,
                "description": "订单其他信息",
                "properties": {
                    "payment_method": {"type": "string", "required": False, "description": "支付方式"},
                    "shipping_cost": {"type": "number", "required": False, "description": "运费"},
                    "tax_amount": {"type": "number", "required": False, "description": "税费"},
                    "discount_amount": {"type": "number", "required": False, "description": "折扣金额"},
                    "notes": {"type": "string", "required": False, "description": "订单备注"},
                    "priority": {"type": "integer", "required": False, "description": "优先级"},
                    "expected_delivery_date": {"type": "string", "required": False, "description": "预计送达日期"}
                }
            }
        }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行创建订单"""
        params = tool_call.parameters
        
        try:
            # 获取参数
            customer_info = params.get("customer_info", {})
            order_items = params.get("order_items", [])
            shipping_info = params.get("shipping_info", {})
            order_info = params.get("order_info", {})
            group_name = request.group_name
            group_id = request.group_id
            user_id = request.user_id
            
            api_logger.info(f"[CreateOrderTool] 创建订单 - 客户: {customer_info.get('name')}, {group_name} {user_id} 商品: {order_items}")
            
            # 计算订单金额
            subtotal = Decimal('0')
            for item in order_items:
                quantity = Decimal(str(item.get("quantity", 0)))
                unit_price = Decimal(str(item.get("unit_price", 0)))
                subtotal += quantity * unit_price
            
            shipping_cost = Decimal(str(order_info.get("shipping_cost", 0)))
            tax_amount = Decimal(str(order_info.get("tax_amount", 0)))
            discount_amount = Decimal(str(order_info.get("discount_amount", 0)))
            total_amount = subtotal + shipping_cost + tax_amount - discount_amount
            
            # 构建订单条目数据
            order_item_creates = []
            for item in order_items:
                quantity = Decimal(str(item.get("quantity", 1)))
                unit_price = Decimal(str(item.get("unit_price", 0)))
                total_price = quantity * unit_price
                
                order_item_creates.append(OrderItemCreate(
                    product_name=item.get("product_name", ""),
                    product_description=item.get("product_description"),
                    specifications=item.get("specifications", {}),
                    material=item.get("material"),
                    color=item.get("color"),
                    size=item.get("size"),
                    quantity=int(quantity),
                    unit_price=unit_price,
                    total_price=total_price,
                    notes=item.get("notes")
                ))
            
            # 查找或创建客户
            customer = self.order_service.find_or_create_customer(
                customer_info=customer_info,
                user_id=user_id
            )
            
            # 创建订单数据
            order_create = OrderCreate(
                customer_id=customer.id,
                order_items=order_item_creates,
                subtotal=subtotal,
                tax_amount=tax_amount,
                discount_amount=discount_amount,
                shipping_cost=shipping_cost,
                total_amount=total_amount,
                paid_amount=Decimal('0'),
                shipping_name=shipping_info.get("shipping_name") or shipping_info.get("name"),
                shipping_phone=shipping_info.get("shipping_phone") or shipping_info.get("phone"),
                shipping_address=shipping_info.get("shipping_address") or shipping_info.get("address"),
                shipping_city=shipping_info.get("shipping_city") or shipping_info.get("city"),
                shipping_province=shipping_info.get("shipping_province") or shipping_info.get("province"),
                shipping_postal_code=shipping_info.get("shipping_postal_code") or shipping_info.get("postal_code"),
                notes=order_info.get("notes"),
                source="tool_calling"
            )
            
            # 调用订单服务创建订单
            order = self.order_service.create_order(order_create)
            api_logger.info(f"[CreateOrderTool] 订单创建成功: {order.order_number}")
            
            # 发送微信群通知
            if group_id:
                try:
                    wechat_service = get_wechat_service()
                    
                    message_content = f"✅ 订单创建成功！\n\n"
                    message_content += f"📋 订单号: {order.order_number}\n"
                    message_content += f"👤 客户: {customer_info.get('name', '未知')}\n"
                    message_content += f"💰 总金额: ¥{total_amount:.2f}\n"
                    message_content += f"📦 商品数量: {len(order_items)}件\n"
                    message_content += f"📅 创建时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                    
                    if order_info.get("notes"):
                        message_content += f"📝 备注: {order_info.get('notes')}"
                    
                    message_send = MessageSend(
                        chat_id=group_name,
                        content=message_content,
                        message_type=MessageType.TEXT
                    )
                    
                    send_result = wechat_service.send_message(message_send)
                    if send_result.success:
                        api_logger.info(f"[CreateOrderTool] 微信群通知发送成功: {group_name}")
                    else:
                        api_logger.warning(f"[CreateOrderTool] 微信群通知发送失败: {send_result.error}")
                        
                except RuntimeError as e:
                    api_logger.warning(f"[CreateOrderTool] 微信服务未初始化，跳过通知: {str(e)}")
                except Exception as e:
                    api_logger.error(f"[CreateOrderTool] 发送微信群通知时出错: {str(e)}")
            
            return {
                "order_id": order.id,
                "order_number": order.order_number,
                "status": "success",
                "message": "订单创建成功",
                "total_amount": float(total_amount),
                "item_count": len(order_items)
            }
            
        except Exception as e:
            api_logger.error(f"[CreateOrderTool] 订单创建失败: {str(e)}")
            return {
                "status": "error",
                "message": f"订单创建失败: {str(e)}"
            }

