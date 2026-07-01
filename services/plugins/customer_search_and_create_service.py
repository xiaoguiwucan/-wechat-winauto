"""
客户查重服务 - 处理客户查重相关业务
"""
import re
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from schemas.order import CustomerCreate
from services.order_service import OrderService
from config.logging import api_logger


class CustomerSearchAndCreateService:
    """客户查重服务类"""
    
    def __init__(self, db: Session):
        self.db = db
        self.order_service = OrderService(db)
    
    def handleCommand(
        self, 
        context: Dict[str, Any],
        customerExistReply: Optional[str] = None,
        customerNotExistReply: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        处理查重命令
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
            customerExistReply: 客户存在时回复的消息内容（可选）
            customerNotExistReply: 客户不存在时回复的内容（可选）
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = context.get('message_content', '').strip()
            group_name = context.get('group_name')
            sender_name = context.get('sender_name')
            
            if not message_content:
                return {
                    "success": False,
                    "message": "消息内容为空"
                }
            
            # 检查是否包含"查重"
            if "查重" not in message_content:
                return {
                    "success": False,
                    "message": "消息内容不包含'查重'关键字"
                }
            
            # 从消息内容中提取手机号码
            # 匹配11位手机号码（1开头）
            phone_match = re.search(r'1[3-9]\d{9}', message_content)
            if not phone_match:
                return self._send_error_message(
                    group_name, 
                    sender_name, 
                    "未找到有效的手机号码（11位，1开头）"
                )
            
            phone = phone_match.group(0)
            api_logger.info(f"[CustomerSearchAndCreateService] 解析查重指令 - 手机号: {phone}")
            
            # 根据手机号码查询客户
            customer = self.order_service.get_customer_by_phone(phone)
            
            if customer:
                # 客户已存在
                reply_message = customerExistReply if customerExistReply else "该客户已经在系统中！"
                api_logger.info(f"[CustomerSearchAndCreateService] 找到客户: {customer.name} (ID: {customer.id})")
                
                return self._send_success_message(
                    group_name,
                    sender_name,
                    reply_message
                )
            else:
                # 客户不存在，创建新客户
                try:
                    customer_data = CustomerCreate(
                        name=phone,  # 客户名称使用手机号码
                        phone=phone,  # 电话使用手机号码
                        status="active"
                    )
                    new_customer = self.order_service.create_customer(customer_data)
                    api_logger.info(f"[CustomerSearchAndCreateService] 创建新客户: {new_customer.name} (ID: {new_customer.id})")
                    
                    reply_message = customerNotExistReply if customerNotExistReply else "客户不存在，在系统中创建客户！"
                    
                    return self._send_success_message(
                        group_name,
                        sender_name,
                        reply_message
                    )
                except ValueError as e:
                    # 如果创建失败（比如手机号已存在），可能是并发问题，再次查询
                    customer = self.order_service.get_customer_by_phone(phone)
                    if customer:
                        reply_message = customerExistReply if customerExistReply else "该客户已经在系统中！"
                        return self._send_success_message(
                            group_name,
                            sender_name,
                            reply_message
                        )
                    else:
                        api_logger.error(f"[CustomerSearchAndCreateService] 创建客户失败: {str(e)}")
                        return self._send_error_message(
                            group_name,
                            sender_name,
                            f"创建客户失败: {str(e)}"
                        )
                except Exception as e:
                    api_logger.error(f"[CustomerSearchAndCreateService] 创建客户异常: {str(e)}")
                    return self._send_error_message(
                        group_name,
                        sender_name,
                        f"创建客户异常: {str(e)}"
                    )
                
        except Exception as e:
            api_logger.error(f"[CustomerSearchAndCreateService] handleCommand 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CustomerSearchAndCreateService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _send_success_message(
        self, 
        group_name: Optional[str], 
        sender_name: Optional[str], 
        message_text: str
    ) -> Dict[str, Any]:
        """发送成功消息"""
        try:
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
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
                api_logger.info(f"[CustomerSearchAndCreateService] 消息发送成功到: {group_name}")
                return {
                    "success": True,
                    "message": message_text
                }
            else:
                api_logger.warning(f"[CustomerSearchAndCreateService] 消息发送失败: {send_result.error}")
                return {
                    "success": False,
                    "message": f"发送消息失败: {send_result.error}"
                }
        except Exception as e:
            api_logger.error(f"[CustomerSearchAndCreateService] 发送消息异常: {str(e)}")
            return {
                "success": False,
                "message": f"发送消息异常: {str(e)}"
            }
    
    def _send_error_message(
        self, 
        group_name: Optional[str], 
        sender_name: Optional[str], 
        error_msg: str
    ) -> Dict[str, Any]:
        """发送错误消息"""
        try:
            if not group_name:
                return {
                    "success": False,
                    "message": error_msg
                }
            
            from core.wechat_manager import get_wechat_service
            wechat_service = get_wechat_service()
            message_send = MessageSend(
                chat_id=group_name,
                content=error_msg,
                message_type=MessageType.TEXT,
                at_users=[sender_name] if sender_name else None
            )
            send_result = wechat_service.send_message(message_send)
            if send_result.success:
                api_logger.info(f"[CustomerSearchAndCreateService] 错误消息发送成功到: {group_name}")
            else:
                api_logger.warning(f"[CustomerSearchAndCreateService] 错误消息发送失败: {send_result.error}")
            
            return {
                "success": False,
                "message": error_msg
            }
        except Exception as e:
            api_logger.error(f"[CustomerSearchAndCreateService] 发送错误消息异常: {str(e)}")
            return {
                "success": False,
                "message": error_msg
            }

