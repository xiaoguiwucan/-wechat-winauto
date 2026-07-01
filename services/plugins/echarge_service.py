"""
充电服务 - 处理充电订单相关业务
"""
import queue
import threading
import re
import time
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from decimal import Decimal

from schemas.wechat import MessageSend, MessageType
from schemas.order import OrderCreate, OrderItemCreate
from services.order_service import OrderService
from config.logging import api_logger


class EChargeService:
    """充电服务类"""
    
    def __init__(self, db: Session):
        self.db = db
        self.order_service = OrderService(db)
        
        # 任务队列，每个元素是一个包含聊天信息的Dict
        self.task_queue = queue.Queue()
        
        # 当前正在处理的context
        self.current_context: Optional[Dict[str, Any]] = None
        
        # 当前正在处理的context开始时间（用于超时判断）
        self.current_context_start_time: Optional[float] = None
        
        # 处理线程锁
        self._lock = threading.Lock()
        self._processing = False
        self._worker_thread: Optional[threading.Thread] = None

    def _normalize_message_lines(self, text: str) -> str:
        """将 \\r\\n / \\r 统一为 \\n，便于按行解析。"""
        if not text:
            return ""
        return text.replace("\r\n", "\n").replace("\r", "\n")

    def _strip_trailing_brackets(self, value: str) -> str:
        """去掉行尾 [表情] 等片段，如 10.76[爱心]、已完成[OK]。"""
        if not value:
            return ""
        return re.sub(r"\[[^\]]*\]\s*$", "", value).strip()
    
    def forwardQrcodeRequest(
        self, 
        context: Dict[str, Any],
        targetChat: str,
        replyContent: str
    ) -> Dict[str, Any]:
        """
        转发二维码请求
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
            targetChat: 目标聊天群组或私聊名称
            replyContent: 回复内容
        
        Returns:
            处理结果Dict
        """
        try:
            sender_name = context.get('sender_name')
            group_name = context.get('group_name')
            if not sender_name:
                return {
                    "success": False,
                    "message": "context中缺少sender_name"
                }
            
            # 1. 将context放入队列
            self.task_queue.put({
                'context': context,
                'target_chat': targetChat
            })
            api_logger.info(f"[EChargeService] 已将context放入队列，sender: {sender_name}, target: {targetChat}")
            
            # 2. 启动任务处理进程来处理任务队列
            self._start_processing()

            # 3. 给 sender_name 发消息 replyContent
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=sender_name,
                    content=replyContent,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if not send_result.success:
                    api_logger.warning(f"[EChargeService] 发送回复消息失败: {send_result.error}")
            except Exception as e:
                api_logger.error(f"[EChargeService] 发送回复消息异常: {str(e)}")

            
            return {
                "success": True,
                "message": "请求已加入队列"
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] forwardQrcodeRequest 异常: {str(e)}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def startCharge(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        启动充电订单处理
        
        Args:
            context: 包含聊天信息的Dict，其中message_content格式为（各行可为 \\n、\\r\\n 或 \\r 分隔）：
                正在启动
                预付:80
                [中国石化京教充电站]
                订单ID:4132
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = self._normalize_message_lines(context.get('message_content', ''))
            
            # 1. 从message_content中解析订单号和预付款
            order_id_match = re.search(r'订单ID[：:]\s*(\d+)', message_content)
            prepay_match = re.search(r'预付[：:]\s*(\d+(?:\.\d+)?)', message_content)
            # 匹配不包含"正在启动"、"预付"、"订单"的行，作为充电站信息所在行
            station_match = re.search(r'^(?!.*(?:正在启动|预付|订单)).+$', message_content, re.MULTILINE)
            
            if not order_id_match:
                return {
                    "success": False,
                    "message": "无法从message_content中解析订单ID"
                }
            
            order_id = order_id_match.group(1)
            prepay_amount = Decimal('0')
            if prepay_match:
                try:
                    prepay_amount = Decimal(prepay_match.group(1))
                except Exception as e:
                    api_logger.warning(f"[EChargeService] 解析预付款失败: {str(e)}")
            # 从匹配到的行中提取站点名称（优先提取方括号内内容，否则使用整行）
            station_name = None
            if station_match:
                station_line = station_match.group(0).strip()
                bracket_match = re.search(r'\[(.+?)\]', station_line)
                station_name = bracket_match.group(1).strip() if bracket_match else station_line
            
            # 2. 从currentContext里获取sender_name
            if not self.current_context:
                return {
                    "success": False,
                    "message": "当前没有正在处理的context"
                }
            
            sender_name = self.current_context.get('sender_name')
            if not sender_name:
                return {
                    "success": False,
                    "message": "currentContext中缺少sender_name"
                }
            
            # 3. 创建订单
            # sender_name作为客户名，订单ID作为商品条目名，预付款值作为商品金额
            try:
                # 查找或创建客户
                customer = self.order_service.find_or_create_customer(
                    customer_info={
                        "name": sender_name,
                        "wechat_id": self.current_context.get('sender_id')
                    },
                    user_id=self.current_context.get('user_id')
                )
                
                # 创建订单条目
                order_item = OrderItemCreate(
                    product_name=f"充电订单-{order_id}",
                    quantity=1,
                    unit_price=prepay_amount,
                    total_price=prepay_amount
                )
                
                # 创建订单
                order_create = OrderCreate(
                    customer_id=customer.id,
                    order_items=[order_item],
                    subtotal=prepay_amount,
                    tax_amount=Decimal('0'),
                    discount_amount=Decimal('0'),
                    shipping_cost=Decimal('0'),
                    total_amount=prepay_amount,
                    paid_amount=prepay_amount,  # 预付款已支付
                    source="echarge_charging"
                )
                
                order = self.order_service.create_order(order_create)
                api_logger.info(f"[EChargeService] 充电订单创建成功: {order.order_number}, 订单ID: {order_id}")
                
            except Exception as e:
                api_logger.error(f"[EChargeService] 创建订单失败: {str(e)}")
                return {
                    "success": False,
                    "message": f"创建订单失败: {str(e)}"
                }
            
            # 4. 给sender_name发送消息
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                reply_message = f"正在启动\n订单ID：{order_id}"
                if station_name:
                    reply_message += f"\n[{station_name}]"
                message_send = MessageSend(
                    chat_id=sender_name,
                    content=reply_message,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if not send_result.success:
                    api_logger.warning(f"[EChargeService] 发送启动消息失败: {send_result.error}")
            except Exception as e:
                api_logger.error(f"[EChargeService] 发送启动消息异常: {str(e)}")
            
            # 5. 把当前currentContext设置为空，启动任务处理进程继续下一个处理
            self.current_context = None
            self.current_context_start_time = None
            self._start_processing()
            
            return {
                "success": True,
                "message": "充电订单处理成功",
                "order_number": order.order_number,
                "order_id": order_id
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] startCharge 异常: {str(e)}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def stopCharge(
        self,
        context: Dict[str, Any],
        targetChat: str
    ) -> Dict[str, Any]:
        """
        停止充电并转发消息
        
        Args:
            context: 包含聊天信息的Dict，其中message_content格式为：
                停止充电-0827
                (后面的数字是订单ID)
            targetChat: 目标聊天群组或私聊名称
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = self._normalize_message_lines(context.get('message_content', '')).strip()
            
            # 从message_content中解析订单ID
            # 格式：停止充电-0827，后面的数字是订单ID
            match = re.search(r'停止充电[-：:]\s*(\d+)', message_content)
            if not match:
                return {
                    "success": False,
                    "message": "无法从message_content中解析订单ID，格式应为：停止充电-0827"
                }
            
            order_id = match.group(1)
            api_logger.info(f"[EChargeService] 解析到停止充电订单ID: {order_id}")
            
            # 将消息内容转发到targetChat
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=targetChat,
                    content=message_content,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if send_result.success:
                    api_logger.info(f"[EChargeService] 停止充电消息转发成功到: {targetChat}, 订单ID: {order_id}")
                else:
                    api_logger.warning(f"[EChargeService] 停止充电消息转发失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"转发消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[EChargeService] 转发停止充电消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"转发消息异常: {str(e)}"
                }
            
            return {
                "success": True,
                "message": "停止充电消息转发成功",
                "order_id": order_id,
                "target_chat": targetChat
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] stopCharge 异常: {str(e)}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def changeNotAvailable(
        self,
        context: Dict[str, Any],
        replyContent: str = ""
    ) -> Dict[str, Any]:
        """
        处理充电桩不可用的情况
        
        Args:
            context: 包含聊天信息的Dict（此参数用于保持接口一致性，实际使用currentContext）
            replyContent: 回复内容，如果为空则使用默认内容
        
        Returns:
            处理结果Dict
        """
        try:
            # 1. 从currentContext获取当前处理的用户
            if not self.current_context:
                return {
                    "success": False,
                    "message": "当前没有正在处理的context"
                }
            
            sender_name = self.current_context.get('sender_name')
            if not sender_name:
                return {
                    "success": False,
                    "message": "currentContext中缺少sender_name"
                }
            
            # 2. 把当前处理的context从队列里移出（清空currentContext）
            self.current_context = None
            self.current_context_start_time = None
            api_logger.info(f"[EChargeService] 已移除当前处理的context，用户: {sender_name}")
            
            # 3. 回复当前处理的用户replyContent
            # 如果replyContent为空，使用默认内容
            if not replyContent or not replyContent.strip():
                replyContent = "该充电桩不可用\n当前支持：星星充电，云快充，小桔，蔚来，极氪，中石化！部分站不支持。"
            
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=sender_name,
                    content=replyContent,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if send_result.success:
                    api_logger.info(f"[EChargeService] 不可用消息发送成功给: {sender_name}")
                else:
                    api_logger.warning(f"[EChargeService] 不可用消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送回复消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[EChargeService] 发送不可用消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送回复消息异常: {str(e)}"
                }
            
            # 4. 启动任务处理进程处理下一个请求
            self._start_processing()
            
            return {
                "success": True,
                "message": "充电桩不可用消息已发送，已启动下一个任务处理",
                "user": sender_name
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] changeNotAvailable 异常: {str(e)}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def chargeSettle(
        self,
        context: Dict[str, Any],
        replyContent: str = "",
        discountRate: float = 1.0
    ) -> Dict[str, Any]:
        """
        充电结算处理
        
        Args:
            context: 包含聊天信息的Dict，其中message_content格式为（逻辑多行，换行可为 \\n、\\r\\n 或 \\r）。
                新版示例：
                订单ID:01303
                立来电快充（240KW超充充电站）
                金额:10.76[爱心]
                8折:8.608[爱心]
                start:2026-04-29 03:46:28
                end:2026-04-29 03:59:48
                状态:已完成[OK]
                已退回:41.392[爱心]
                当前余额:2775.216[爱心]
                [自动回复]
                仍支持旧版字段：充电金额、开始充电时间、结束充电时间。
            replyContent: 回复内容模板，如果为空则使用默认格式
            discountRate: 折扣率，比如0.9表示9折
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = self._normalize_message_lines(context.get('message_content', ''))
            
            # 1. 从message_content中解析信息
            # 订单ID
            order_id_match = re.search(r'订单ID[：:]\s*(\d+)', message_content)
            if not order_id_match:
                return {
                    "success": False,
                    "message": "无法从message_content中解析订单ID"
                }
            order_id = order_id_match.group(1)
            
            # 充电站名称（订单ID后的第一行）
            station_match = re.search(r'订单ID[：:]\s*\d+\s*\n([^\n]+)', message_content)
            charge_station = station_match.group(1).strip() if station_match else "未知充电站"
            
            # 充电金额（兼容「充电金额」与「金额」；数值后的 [表情] 不影响 ([\d.]+)）
            charge_amount_match = re.search(
                r'(?:充电金额|金额)[：:]\s*([\d.]+)', message_content
            )
            if not charge_amount_match:
                return {
                    "success": False,
                    "message": "无法从message_content中解析金额（充电金额/金额）"
                }
            charge_amount = Decimal(charge_amount_match.group(1))
            
            # 开始充电时间（兼容中文标签与 start）
            begin_time_match = re.search(
                r'(?i)(?:开始充电时间|start)\s*[：:]\s*([^\n]+)', message_content
            )
            change_begin_time = (
                self._strip_trailing_brackets(begin_time_match.group(1).strip())
                if begin_time_match
                else ""
            )
            
            # 结束充电时间（兼容中文标签与 end）
            end_time_match = re.search(
                r'(?i)(?:结束充电时间|end)\s*[：:]\s*([^\n]+)', message_content
            )
            change_end_time = (
                self._strip_trailing_brackets(end_time_match.group(1).strip())
                if end_time_match
                else ""
            )
            
            # 计算折后金额
            charge_actual_amount = charge_amount * Decimal(str(discountRate))
            
            api_logger.info(f"[EChargeService] 解析充电结算信息 - 订单ID: {order_id}, 充电金额: {charge_amount}, 折后金额: {charge_actual_amount}")
            
            # 2. 根据订单ID查找客户
            customer_result = self._find_customer_by_order_id(order_id)
            if not customer_result["success"]:
                return customer_result
            
            customer_name = customer_result["customer_name"]
            
            # 3. 构建回复消息
            if not replyContent or not replyContent.strip():
                # 使用默认格式
                message_text = f"""订单ID:{order_id}
{charge_station}
充电金额:{charge_amount}
开始充电时间:{change_begin_time}
结束充电时间:{change_end_time}
折后金额：{charge_actual_amount:.2f}"""
            else:
                # 替换占位符
                message_text = replyContent
                message_text = message_text.replace("{_order_id_}", order_id)
                message_text = message_text.replace("{_charge_station_}", charge_station)
                message_text = message_text.replace("{_charge_amount_}", str(charge_amount))
                message_text = message_text.replace("{_change_begin_time}", change_begin_time)
                message_text = message_text.replace("{_change_end_time}", change_end_time)
                message_text = message_text.replace("{_charge_actual_account_}", f"{charge_actual_amount:.2f}")
            
            # 4. 发送消息给客户
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=customer_name,
                    content=message_text,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if send_result.success:
                    api_logger.info(f"[EChargeService] 充电结算消息发送成功给: {customer_name}")
                else:
                    api_logger.warning(f"[EChargeService] 充电结算消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[EChargeService] 发送充电结算消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
            
            return {
                "success": True,
                "message": "充电结算消息发送成功",
                "order_id": order_id,
                "customer_name": customer_name,
                "charge_amount": float(charge_amount),
                "discount_amount": float(charge_actual_amount)
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] chargeSettle 异常: {str(e)}")
            import traceback
            api_logger.error(f"[EChargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def chargeStatus(self, context: Dict[str, Any], returnLines: int = 3, removeContent: str = None) -> Dict[str, Any]:
        """
        充电状态通知处理
        
        Args:
            context: 包含聊天信息的Dict，其中message_content格式为（各行可为 \\n、\\r\\n 或 \\r 分隔）：
                订单ID:7746
                中国石化红资充电站
                状态:开始充电异常或中断
                已退回:80
                当前余额:549.696
                [苏苏回复]
            returnLines: 返回原内容的前几行的行数，缺省为3
            removeContent: 需要从原内容里删掉的字符串，缺省为None
        
        Returns:
            处理结果Dict
        """
        try:
            from models.order import OrderItem, Order, Customer
            
            message_content = self._normalize_message_lines(context.get('message_content', ''))
            
            # 1. 解析订单ID
            order_id_match = re.search(r'订单ID[：:]\s*(\d+)', message_content)
            if not order_id_match:
                return {
                    "success": False,
                    "message": "无法从message_content中解析订单ID"
                }
            order_id = order_id_match.group(1)
            
            api_logger.info(f"[EChargeService] 解析充电状态信息 - 订单ID: {order_id}")
            
            # 2. 根据订单ID查找客户
            customer_result = self._find_customer_by_order_id(order_id)
            if not customer_result["success"]:
                return customer_result
            
            customer_name = customer_result["customer_name"]
            
            # 3. 提取消息的前returnLines行
            lines = message_content.split('\n')
            # 过滤空行，只取前returnLines个非空行
            non_empty_lines = [line.strip() for line in lines if line.strip()]
            if len(non_empty_lines) >= returnLines:
                message_text = '\n'.join(non_empty_lines[:returnLines])
            else:
                # 如果不够returnLines行，就用所有非空行
                message_text = '\n'.join(non_empty_lines)
                api_logger.warning(f"[EChargeService] 消息内容少于{returnLines}行，使用所有行: {message_text}")
            
            if not message_text:
                return {
                    "success": False,
                    "message": "无法提取消息内容"
                }
            
            # 4. 如果提供了removeContent，从message_text中删除
            if removeContent:
                message_text = message_text.replace(removeContent, '')
            
            # 5. 发送消息给客户
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                message_send = MessageSend(
                    chat_id=customer_name,
                    content=message_text,
                    message_type=MessageType.TEXT
                )
                send_result = wechat_service.send_message(message_send)
                if send_result.success:
                    api_logger.info(f"[EChargeService] 充电状态消息发送成功给: {customer_name}")
                else:
                    api_logger.warning(f"[EChargeService] 充电状态消息发送失败: {send_result.error}")
                    return {
                        "success": False,
                        "message": f"发送消息失败: {send_result.error}"
                    }
            except Exception as e:
                api_logger.error(f"[EChargeService] 发送充电状态消息异常: {str(e)}")
                return {
                    "success": False,
                    "message": f"发送消息异常: {str(e)}"
                }
            
            return {
                "success": True,
                "message": "充电状态消息发送成功",
                "order_id": order_id,
                "customer_name": customer_name,
                "status_message": message_text
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] chargeStatus 异常: {str(e)}")
            import traceback
            api_logger.error(f"[EChargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _find_customer_by_order_id(self, order_id: str) -> Dict[str, Any]:
        """
        根据订单ID查找客户信息
        
        Args:
            order_id: 订单ID
        
        Returns:
            包含success标识和customer_name的Dict，失败时包含error信息
        """
        try:
            from models.order import OrderItem, Order, Customer
            
            # 在OrderItem表中查找product_name包含订单ID的条目
            # 订单条目名称格式：充电订单-{订单ID}
            search_pattern = f"充电订单-{order_id}"
            order_item = self.db.query(OrderItem).filter(
                OrderItem.product_name.like(f"%{search_pattern}%")
            ).first()
            
            if not order_item:
                # 如果找不到，尝试直接查找订单ID
                order_item = self.db.query(OrderItem).filter(
                    OrderItem.product_name.like(f"%{order_id}%")
                ).first()
            
            if not order_item:
                return {
                    "success": False,
                    "message": f"未找到包含订单ID {order_id} 的订单"
                }
            
            # 获取订单
            order = self.db.query(Order).filter(Order.id == order_item.order_id).first()
            if not order:
                return {
                    "success": False,
                    "message": f"未找到订单ID {order_item.order_id} 对应的订单"
                }
            
            # 获取客户信息
            customer = self.db.query(Customer).filter(Customer.id == order.customer_id).first()
            if not customer:
                return {
                    "success": False,
                    "message": f"未找到客户ID {order.customer_id} 对应的客户"
                }
            
            customer_name = customer.name
            api_logger.info(f"[EChargeService] 找到订单客户: {customer_name} (订单ID: {order_id})")
            
            return {
                "success": True,
                "customer_name": customer_name,
                "customer": customer,
                "order": order,
                "order_item": order_item
            }
            
        except Exception as e:
            api_logger.error(f"[EChargeService] _find_customer_by_order_id 异常: {str(e)}")
            import traceback
            api_logger.error(f"[EChargeService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"查找客户失败: {str(e)}"
            }
    
    def _start_processing(self):
        """启动任务处理线程"""
        with self._lock:
            # 检查线程是否还在运行
            if self._worker_thread is not None and self._worker_thread.is_alive():
                # 线程已经在运行，不需要启动新线程
                return
            
            # 启动新线程
            self._processing = True
            self._worker_thread = threading.Thread(
                target=self._process_queue,
                name="EChargeQueueProcessor",
                daemon=True
            )
            self._worker_thread.start()
            api_logger.info("[EChargeService] 任务处理线程已启动")
    
    def _process_queue(self):
        """处理任务队列"""
        api_logger.info("[EChargeService] 开始处理任务队列")
        
        while True:
            try:
                # 如果当前有context正在处理，等待处理完成
                if self.current_context is not None:
                    api_logger.warning(f"[EChargeService] _process_queue current_context不为空")
                    # 检查是否超时（超过20秒）
                    if self.current_context_start_time is not None:
                        elapsed_time = time.time() - self.current_context_start_time
                        if elapsed_time > 20:
                            api_logger.warning(f"[EChargeService] current_context处理超时（{elapsed_time:.2f}秒），强制开始处理新任务")
                            self.current_context = None
                            self.current_context_start_time = None
                            continue
                    # 未超时，等待3s后重试
                    api_logger.warning(f"[EChargeService] _process_queue current_context不为空，等待3s后重试")
                    threading.Event().wait(3)  # 等待3s后重试
                    continue
                
                # 从队列中取出任务
                try:
                    task = self.task_queue.get(timeout=1)  # 1秒超时
                except queue.Empty:
                    # 队列为空，如果长时间没有任务，可以退出
                    # 这里保持运行，等待新任务
                    continue
                
                context = task['context']
                target_chat = task['target_chat']
                
                # 设置当前正在处理的context
                self.current_context = context
                api_logger.info(f"[EChargeService] 开始处理context，sender: {context.get('sender_name')}")
                
                # 获取图片路径
                image_path = context.get('message_content', '').strip()
                if not image_path:
                    api_logger.warning(f"[EChargeService] context的message_content为空")
                    self.current_context = None
                    self.current_context_start_time = None
                    continue
                
                # 发送图片到targetChat
                try:
                    from core.wechat_manager import get_wechat_service
                    wechat_service = get_wechat_service()
                    message_send = MessageSend(
                        chat_id=target_chat,
                        content=image_path,
                        message_type=MessageType.IMAGE
                    )
                    send_result = wechat_service.send_message(message_send)
                    if send_result.success:
                        api_logger.info(f"[EChargeService] 图片发送成功到: {target_chat}")
                        # 图片发送成功后，设置开始处理时间
                        self.current_context_start_time = time.time()
                    else:
                        self.current_context_start_time = time.time()
                        api_logger.warning(f"[EChargeService] 图片发送失败: {send_result.error}")
                except Exception as e:
                    api_logger.error(f"[EChargeService] 发送图片异常: {str(e)}")
                
                # 注意：这里不设置current_context为None，因为需要等待startCharge调用
                # current_context会在startCharge中被清空
                
                # 标记任务完成
                self.task_queue.task_done()
                
            except Exception as e:
                api_logger.error(f"[EChargeService] 处理队列任务异常: {str(e)}")
                # 发生异常时，清空current_context以避免阻塞
                self.current_context = None
                self.current_context_start_time = None
        
        # 处理结束
        with self._lock:
            self._processing = False
            api_logger.info("[EChargeService] 任务处理线程已结束")

