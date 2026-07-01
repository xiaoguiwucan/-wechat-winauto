"""
卡密充值服务 - 处理卡密充值相关业务
"""
import re
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
from sqlalchemy import func
from decimal import Decimal
from datetime import datetime, date

from schemas.wechat import MessageSend, MessageType
from services.order_service import OrderService
from models.order import Order, OrderItem, OrderStatus, Customer
from models.product import Product
from config.logging import api_logger


class CardRechargeService:
    """卡密充值服务类"""
    
    def __init__(self, db: Session):
        self.db = db
        self.order_service = OrderService(db)
    
    def handleCommand(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理命令
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = context.get('message_content', '').strip()
            
            if not message_content:
                return {
                    "success": False,
                    "message": "消息内容为空"
                }
            
            # 判断指令类型
            if message_content == "库存":
                return self._handle_inventory(context)
            elif message_content.startswith("取号"):
                return self._handle_pick_number(context)
            elif message_content.startswith("撤销") or message_content.startswith("回收"):
                return self._handle_revoke(context)
            elif message_content.startswith("作废"):
                return self._handle_cancel(context)
            else:
                return {
                    "success": False,
                    "message": f"未知指令: {message_content}"
                }
                
        except Exception as e:
            api_logger.error(f"[CardRechargeService] handleCommand 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CardRechargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _handle_inventory(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理库存指令
        
        获取待处理订单，按product_name分组，计算每种商品的数量
        """
        try:
            group_name = context.get('group_name')
            sender_name = context.get('sender_name')
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 1. 获取所有待处理订单
            pending_orders = self.db.query(Order).filter(
                Order.status == OrderStatus.PENDING
            ).all()
            
            if not pending_orders:
                # 没有待处理订单
                message_text = f"@{sender_name}\n暂无待处理订单"
            else:
                # 2. 获取所有待处理订单的订单条目
                order_ids = [order.id for order in pending_orders]
                order_items = self.db.query(OrderItem).filter(
                    OrderItem.order_id.in_(order_ids)
                ).all()
                
                # 3. 按product_name分组，计算数量
                # product_name对应Product表的model，需要根据model找到对应的Product
                product_groups = {}  # {product_name: {'product': Product, 'count': int}}
                
                # 先收集所有唯一的product_name（即Product的model）
                unique_product_models = list(set(item.product_name for item in order_items))
                
                # 批量查询所有Product，构建缓存字典
                products_by_model = {}
                if unique_product_models:
                    products = self.db.query(Product).filter(
                        Product.model.in_(unique_product_models)
                    ).all()
                    products_by_model = {product.model: product for product in products}
                
                # 使用缓存进行分组和计数
                for item in order_items:
                    product_name = item.product_name
                    
                    # 从缓存中获取Product（如果不存在则为None）
                    product = products_by_model.get(product_name)
                    
                    if product_name not in product_groups:
                        product_groups[product_name] = {
                            'product': product,
                            'count': 0
                        }
                    
                    product_groups[product_name]['count'] += item.quantity
                
                # 4. 构建消息内容
                lines = []
                
                for product_name, group_info in sorted(product_groups.items()):
                    product = group_info['product']
                    count = group_info['count']
                    
                    if product:
                        product_display_name = product.name
                        product_description = product.description or ""
                        product_price = product.price or Decimal('0')
                    else:
                        product_display_name = product_name
                        product_description = ""
                        product_price = Decimal('0')
                    
                    line = f"{product_display_name}--{product_description}-{product_price}元 : {count}"
                    lines.append(line)
                
                message_text = "\n".join(lines)
            
            # 5. 发送消息到群组
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=group_name,
                    content=message_text,
                    message_type=MessageType.TEXT,
                    at_users=[sender_name] if sender_name else None
                )
                send_result = wechat_service.send_message(message_send)
                if send_result.success:
                    api_logger.info(f"[CardRechargeService] 库存消息发送成功到: {group_name}")
                    return {
                        "success": True,
                        "message": "库存消息发送成功"
                    }
                else:
                    api_logger.warning(f"[CardRechargeService] 库存消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[CardRechargeService] 发送库存消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
                
        except Exception as e:
            api_logger.error(f"[CardRechargeService] _handle_inventory 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CardRechargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理库存指令失败: {str(e)}"
            }
    
    def _handle_pick_number(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理取号指令
        
        格式：取号 产品名称 数量
        例如：取号腾讯年卡 5
        """
        try:
            message_content = context.get('message_content', '').strip()
            sender_name = context.get('sender_name')
            group_name = context.get('group_name')
            user_id = context.get('user_id')
            
            if not sender_name:
                return {
                    "success": False,
                    "message": "缺少发送人名称"
                }
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 1. 解析指令：取号 产品名称 数量
            # 匹配格式：取号产品名称数量 或 取号 产品名称 数量（数量从后往前解析）
            if not message_content.startswith('取号'):
                return self._send_error_message(group_name, sender_name, "取号指令格式错误，应以'取号'开头")
            
            # 去掉"取号"前缀和可能的空格
            content = message_content[2:].strip()
            
            # 从后往前匹配数字作为数量
            # 匹配末尾的连续数字
            match = re.search(r'(\d+)\s*$', content)
            if not match:
                return self._send_error_message(group_name, sender_name, "取号指令格式错误，应为：取号 产品名称 数量（数量从后往前解析）")
            
            quantity = int(match.group(1))
            # 获取数量前面的部分作为产品名称
            product_name = content[:match.start()].strip()
            
            if not product_name:
                return self._send_error_message(group_name, sender_name, "取号指令格式错误，缺少产品名称")
            
            api_logger.info(f"[CardRechargeService] 解析取号指令 - 产品: {product_name}, 数量: {quantity}")
            
            # 2. 查找符合条件的订单条目
            # 条件：order item的product_name对应Product表的model，Product表的name等于product_name
            # 订单状态为pending
            
            # 先找到对应的Product
            product = self.db.query(Product).filter(
                Product.name == product_name
            ).first()
            
            if not product:
                # 商品不存在
                return self._send_error_message(group_name, sender_name, "库存数量不足或商品名称不对")
            
            # 根据Product的model找到对应的订单条目
            pending_orders = self.db.query(Order).filter(
                Order.status == OrderStatus.PENDING
            ).all()
            
            order_ids = [order.id for order in pending_orders]
            available_items = self.db.query(OrderItem).filter(
                OrderItem.order_id.in_(order_ids),
                OrderItem.product_name == product.model
            ).limit(quantity).all()
            
            if len(available_items) < quantity:
                # 库存不足
                return self._send_error_message(group_name, sender_name, "库存数量不足或商品名称不对")
            
            # 3. 查找或创建客户（根据发送人名称）
            try:
                customer = self.order_service.find_or_create_customer(
                    customer_info={
                        "name": sender_name,
                        "wechat_id": context.get('sender_id')
                    },
                    user_id=user_id
                )
            except Exception as e:
                api_logger.error(f"[CardRechargeService] 查找或创建客户失败: {str(e)}")
                return {
                    "success": False,
                    "message": f"查找或创建客户失败: {str(e)}"
                }
            
            # 4. 构建回复消息（先发送消息，再更新数据库）
            lines = [f" 取号成功"]
            
            for item in available_items:
                note = item.notes or ""
                lines.append(f"{note} {product.name}")
            
            lines.append(f"单价：{product.price or 0}元")
            lines.append("\n今日统计")
            lines.append(str(date.today()))
            
            # 计算今日统计
            today_start = datetime.combine(date.today(), datetime.min.time())
            today_items_count = self._get_today_items_count(customer.id, today_start)
            total_today_count = today_items_count + quantity
            
            lines.append(f"今日统计共取号 {total_today_count}")
            
            # 获取今日所有取号按Product group的名字、单价和数量列表
            today_stats = self._get_today_stats(customer.id, today_start)
            
            # 加上当前要取的
            found = False
            for stat in today_stats:
                if stat['product_name'] == product.name:
                    stat['quantity'] += quantity
                    found = True
                    break
            
            if not found:
                # 如果当前产品不在统计中，添加
                today_stats.append({
                    'product_name': product.name,
                    'price': product.price or Decimal('0'),
                    'quantity': quantity
                })
            
            for stat in today_stats:
                price_str = str(int(stat['price'])) if stat['price'] == int(stat['price']) else f"{stat['price']:.2f}"
                lines.append(f"{stat['product_name']}：单价 {price_str}元 数量 {stat['quantity']}")
            
            message_text = "\n".join(lines)
            
            # 5. 先发送消息
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=group_name,
                    content=message_text,
                    message_type=MessageType.TEXT,
                    at_users=[sender_name] if sender_name else None
                )
                send_result = wechat_service.send_message(message_send)
                if not send_result.success:
                    api_logger.warning(f"[CardRechargeService] 取号成功消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[CardRechargeService] 发送取号成功消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
            
            # 6. 更新数据库（发送成功后再更新）
            try:
                # 获取所有需要更新的订单ID（去重）
                order_ids_to_update = list(set(item.order_id for item in available_items))
                
                # 更新订单状态为处理中
                for order_id in order_ids_to_update:
                    order = self.db.query(Order).filter(Order.id == order_id).first()
                    if order:
                        order.status = OrderStatus.PROCESSING
                        order.customer_id = customer.id
                        # 确保 updated_at 会被更新（BaseModel 的 onupdate 应该会自动处理）
                
                self.db.commit()
                api_logger.info(f"[CardRechargeService] 取号成功，已更新 {len(available_items)} 个订单条目，涉及 {len(order_ids_to_update)} 个订单")
                
                return {
                    "success": True,
                    "message": "取号成功",
                    "product_name": product_name,
                    "quantity": quantity,
                    "items_updated": len(available_items)
                }
            except Exception as e:
                self.db.rollback()
                api_logger.error(f"[CardRechargeService] 更新数据库失败: {str(e)}")
                return {
                    "success": False,
                    "message": f"更新数据库失败: {str(e)}"
                }
                
        except Exception as e:
            api_logger.error(f"[CardRechargeService] _handle_pick_number 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CardRechargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理取号指令失败: {str(e)}"
            }
    
    def _send_error_message(self, group_name: str, sender_name: str, error_msg: str) -> Dict[str, Any]:
        """发送错误消息"""
        try:
            from core.wechat_manager import get_wechat_service
            wechat_service = get_wechat_service()
            message_text = f"{error_msg}"
            message_send = MessageSend(
                chat_id=group_name,
                content=message_text,
                message_type=MessageType.TEXT,
                at_users=[sender_name] if sender_name else None
            )
            send_result = wechat_service.send_message(message_send)
            if send_result.success:
                api_logger.info(f"[CardRechargeService] 错误消息发送成功到: {group_name}")
            else:
                api_logger.warning(f"[CardRechargeService] 错误消息发送失败: {send_result.error}")
            
            return {
                "success": False,
                "message": error_msg
            }
        except Exception as e:
            api_logger.error(f"[CardRechargeService] 发送错误消息异常: {str(e)}")
            return {
                "success": False,
                "message": error_msg
            }
    
    def _get_today_items_count(self, customer_id: int, today_start: datetime) -> int:
        """获取今日已取号的订单条目数量"""
        try:
            # 查询今日该客户的所有处理中订单的订单条目数量
            # 使用订单的更新时间和客户ID来筛选
            orders = self.db.query(Order).filter(
                Order.customer_id == customer_id,
                Order.status == OrderStatus.PROCESSING,
                Order.updated_at >= today_start
            ).all()
            
            if not orders:
                return 0
            
            order_ids = [order.id for order in orders]
            count = self.db.query(func.sum(OrderItem.quantity)).filter(
                OrderItem.order_id.in_(order_ids)
            ).scalar()
            
            return count or 0
        except Exception as e:
            api_logger.error(f"[CardRechargeService] 获取今日条目数量失败: {str(e)}")
            return 0
    
    def _get_today_stats(self, customer_id: int, today_start: datetime) -> List[Dict[str, Any]]:
        """获取今日统计信息（按产品分组）"""
        try:
            # 查询今日该客户的所有处理中订单
            # 使用订单的更新时间和客户ID来筛选
            orders = self.db.query(Order).filter(
                Order.customer_id == customer_id,
                Order.status == OrderStatus.PROCESSING,
                Order.updated_at >= today_start
            ).all()
            
            if not orders:
                return []
            
            order_ids = [order.id for order in orders]
            order_items = self.db.query(OrderItem).filter(
                OrderItem.order_id.in_(order_ids)
            ).all()
            
            # 按产品分组统计
            stats_dict = {}  # {product_name: {'price': Decimal, 'quantity': int}}
            
            # 先收集所有唯一的product_name（即Product的model）
            unique_product_models = list(set(item.product_name for item in order_items))
            
            # 批量查询所有Product，构建缓存字典
            products_by_model = {}
            if unique_product_models:
                products = self.db.query(Product).filter(
                    Product.model.in_(unique_product_models)
                ).all()
                products_by_model = {product.model: product for product in products}
            
            # 使用缓存进行分组和统计
            for item in order_items:
                # 从缓存中获取Product（如果不存在则为None）
                product = products_by_model.get(item.product_name)
                
                if product:
                    product_name = product.name
                    product_price = product.price or Decimal('0')
                else:
                    product_name = item.product_name
                    product_price = Decimal('0')
                
                if product_name not in stats_dict:
                    stats_dict[product_name] = {
                        'price': product_price,
                        'quantity': 0
                    }
                
                stats_dict[product_name]['quantity'] += item.quantity
            
            # 转换为列表
            stats = [
                {
                    'product_name': name,
                    'price': info['price'],
                    'quantity': info['quantity']
                }
                for name, info in stats_dict.items()
            ]
            
            return stats
        except Exception as e:
            api_logger.error(f"[CardRechargeService] 获取今日统计失败: {str(e)}")
            return []
    
    def _handle_revoke(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理撤销/回收指令
        
        格式：撤销 号码 产品名 或 回收 号码 产品名
        例如：回收13601288504腾讯黄金年卡、撤销123456789腾讯黄金年卡
        号码可以是手机号、QQ号或其他连续数字（至少5位）
        """
        try:
            message_content = context.get('message_content', '').strip()
            sender_name = context.get('sender_name')
            group_name = context.get('group_name')
            
            if not sender_name:
                return {
                    "success": False,
                    "message": "缺少发送人名称"
                }
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 1. 解析指令：撤销/回收 号码 产品名
            # 去掉"撤销"或"回收"前缀和可能的空格
            if message_content.startswith('撤销'):
                content = message_content[2:].strip()
            elif message_content.startswith('回收'):
                content = message_content[2:].strip()
            else:
                return self._send_error_message(group_name, sender_name, "撤销/回收指令格式错误，应以'撤销'或'回收'开头")
            
            if not content:
                return self._send_error_message(group_name, sender_name, "撤销/回收指令格式错误，缺少号码和产品名")
            
            # 2. 从内容中提取号码（连续数字，至少5位，支持手机号、QQ号等）
            # 匹配第一个至少5位的连续数字作为号码
            phone_match = re.search(r'(\d{5,})', content)
            if not phone_match:
                return self._send_error_message(group_name, sender_name, "撤销/回收指令格式错误，未找到有效的号码（至少5位连续数字）")
            
            phone = phone_match.group(1)
            phone_start = phone_match.start()
            phone_end = phone_match.end()
            
            # 3. 提取产品名（号码前后的内容，去掉空格）
            # 产品名可能是号码前面或后面的内容
            before_phone = content[:phone_start].strip()
            after_phone = content[phone_end:].strip()
            
            # 产品名应该是号码前面或后面的非空内容
            product_name = before_phone if before_phone else after_phone
            
            if not product_name:
                return self._send_error_message(group_name, sender_name, "撤销/回收指令格式错误，缺少产品名")
            
            api_logger.info(f"[CardRechargeService] 解析撤销/回收指令 - 号码: {phone}, 产品名: {product_name}")
            
            # 4. 查找匹配的订单条目
            # 在 OrderItem 的 notes 字段中查找包含该号码的记录
            # 并且该 OrderItem 的 product_name（对应 Product.model）对应的 Product.name 与指令中的产品名一致
            # 同时确保对应的订单状态为处理中（PROCESSING）
            
            # 使用关联查询，确保订单状态为处理中
            all_order_items = self.db.query(OrderItem).join(
                Order, OrderItem.order_id == Order.id
            ).filter(
                OrderItem.notes.contains(phone),
                Order.status == OrderStatus.PROCESSING
            ).all()
            
            if not all_order_items:
                return self._send_error_message(group_name, sender_name, f"未找到号码为 {phone} 且状态为处理中的订单")
            
            # 5. 验证产品名是否匹配
            # 收集所有相关的 product_name（即 Product.model）
            unique_product_models = list(set(item.product_name for item in all_order_items))
            
            # 批量查询所有Product，构建缓存字典
            products_by_model = {}
            if unique_product_models:
                products = self.db.query(Product).filter(
                    Product.model.in_(unique_product_models)
                ).all()
                products_by_model = {product.model: product for product in products}
            
            # 查找匹配的 OrderItem（product_name 对应的 Product.name 与指令中的产品名一致）
            matched_item = None
            matched_product = None
            
            for item in all_order_items:
                product = products_by_model.get(item.product_name)
                if product and product.name == product_name:
                    matched_item = item
                    matched_product = product
                    break
            
            if not matched_item:
                return self._send_error_message(group_name, sender_name, f"未找到号码为 {phone} 且产品名为 {product_name} 的处理中订单")
            
            # 6. 获取对应的订单（已经在查询时关联了，可以直接通过 relationship 访问）
            order = matched_item.order
            if not order:
                return self._send_error_message(group_name, sender_name, "订单不存在")
            
            # 7. 获取默认客户
            default_customer = self.order_service.get_or_create_default_customer()
            
            # 8. 先发送回收成功消息
            message_text = f"回收成功\n{product_name}\n{phone}"
            
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=group_name,
                    content=message_text,
                    message_type=MessageType.TEXT,
                    at_users=[sender_name] if sender_name else None
                )
                send_result = wechat_service.send_message(message_send)
                if not send_result.success:
                    api_logger.warning(f"[CardRechargeService] 回收成功消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[CardRechargeService] 发送回收成功消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
            
            # 9. 更新订单状态和客户ID（发送成功后再更新）
            try:
                order.status = OrderStatus.PENDING
                order.customer_id = default_customer.id
                
                self.db.commit()
                api_logger.info(f"[CardRechargeService] 回收成功，已更新订单 {order.id}，状态改为待处理，客户ID改为默认客户 {default_customer.id}")
                
                return {
                    "success": True,
                    "message": "回收成功",
                    "phone": phone,
                    "product_name": product_name,
                    "order_id": order.id
                }
            except Exception as e:
                self.db.rollback()
                api_logger.error(f"[CardRechargeService] 更新数据库失败: {str(e)}")
                return {
                    "success": False,
                    "message": f"更新数据库失败: {str(e)}"
                }
                
        except Exception as e:
            api_logger.error(f"[CardRechargeService] _handle_revoke 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CardRechargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理撤销/回收指令失败: {str(e)}"
            }
    
    def _handle_cancel(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理作废指令
        
        格式：作废 号码 产品名
        例如：作废13601288504腾讯黄金年卡、作废123456789腾讯黄金年卡
        号码可以是手机号、QQ号或其他连续数字（至少5位）
        """
        try:
            message_content = context.get('message_content', '').strip()
            sender_name = context.get('sender_name')
            group_name = context.get('group_name')
            
            if not sender_name:
                return {
                    "success": False,
                    "message": "缺少发送人名称"
                }
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 1. 解析指令：作废 号码 产品名
            # 去掉"作废"前缀和可能的空格
            if not message_content.startswith('作废'):
                return self._send_error_message(group_name, sender_name, "作废指令格式错误，应以'作废'开头")
            
            content = message_content[2:].strip()
            
            if not content:
                return self._send_error_message(group_name, sender_name, "作废指令格式错误，缺少号码和产品名")
            
            # 2. 从内容中提取号码（连续数字，至少5位，支持手机号、QQ号等）
            # 匹配第一个至少5位的连续数字作为号码
            phone_match = re.search(r'(\d{5,})', content)
            if not phone_match:
                return self._send_error_message(group_name, sender_name, "作废指令格式错误，未找到有效的号码（至少5位连续数字）")
            
            phone = phone_match.group(1)
            phone_start = phone_match.start()
            phone_end = phone_match.end()
            
            # 3. 提取产品名（号码前后的内容，去掉空格）
            # 产品名可能是号码前面或后面的内容
            before_phone = content[:phone_start].strip()
            after_phone = content[phone_end:].strip()
            
            # 产品名应该是号码前面或后面的非空内容
            product_name = before_phone if before_phone else after_phone
            
            if not product_name:
                return self._send_error_message(group_name, sender_name, "作废指令格式错误，缺少产品名")
            
            api_logger.info(f"[CardRechargeService] 解析作废指令 - 号码: {phone}, 产品名: {product_name}")
            
            # 4. 查找匹配的订单条目
            # 在 OrderItem 的 notes 字段中查找包含该号码的记录
            # 并且该 OrderItem 的 product_name（对应 Product.model）对应的 Product.name 与指令中的产品名一致
            # 同时确保对应的订单状态为处理中（PROCESSING）
            
            # 使用关联查询，确保订单状态为处理中
            all_order_items = self.db.query(OrderItem).join(
                Order, OrderItem.order_id == Order.id
            ).filter(
                OrderItem.notes.contains(phone),
                Order.status == OrderStatus.PROCESSING
            ).all()
            
            if not all_order_items:
                return self._send_error_message(group_name, sender_name, f"未找到号码为 {phone} 且状态为处理中的订单")
            
            # 5. 验证产品名是否匹配
            # 收集所有相关的 product_name（即 Product.model）
            unique_product_models = list(set(item.product_name for item in all_order_items))
            
            # 批量查询所有Product，构建缓存字典
            products_by_model = {}
            if unique_product_models:
                products = self.db.query(Product).filter(
                    Product.model.in_(unique_product_models)
                ).all()
                products_by_model = {product.model: product for product in products}
            
            # 查找匹配的 OrderItem（product_name 对应的 Product.name 与指令中的产品名一致）
            matched_item = None
            matched_product = None
            
            for item in all_order_items:
                product = products_by_model.get(item.product_name)
                if product and product.name == product_name:
                    matched_item = item
                    matched_product = product
                    break
            
            if not matched_item:
                return self._send_error_message(group_name, sender_name, f"未找到号码为 {phone} 且产品名为 {product_name} 的处理中订单")
            
            # 6. 获取对应的订单（已经在查询时关联了，可以直接通过 relationship 访问）
            order = matched_item.order
            if not order:
                return self._send_error_message(group_name, sender_name, "订单不存在")
            
            # 7. 先发送作废成功消息
            message_text = f"作废成功\n{product_name}\n{phone}"
            
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=group_name,
                    content=message_text,
                    message_type=MessageType.TEXT,
                    at_users=[sender_name] if sender_name else None
                )
                send_result = wechat_service.send_message(message_send)
                if not send_result.success:
                    api_logger.warning(f"[CardRechargeService] 作废成功消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[CardRechargeService] 发送作废成功消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
            
            # 8. 更新订单状态为已取消（发送成功后再更新）
            try:
                order.status = OrderStatus.CANCELLED
                
                self.db.commit()
                api_logger.info(f"[CardRechargeService] 作废成功，已更新订单 {order.id}，状态改为已取消")
                
                return {
                    "success": True,
                    "message": "作废成功",
                    "phone": phone,
                    "product_name": product_name,
                    "order_id": order.id
                }
            except Exception as e:
                self.db.rollback()
                api_logger.error(f"[CardRechargeService] 更新数据库失败: {str(e)}")
                return {
                    "success": False,
                    "message": f"更新数据库失败: {str(e)}"
                }
                
        except Exception as e:
            api_logger.error(f"[CardRechargeService] _handle_cancel 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CardRechargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理作废指令失败: {str(e)}"
            }

