"""
发送通知工具
"""
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.wechat import MessageSend, MessageType
from core.wechat_manager import get_wechat_service
from config.logging import api_logger
from models.wechat_group import WeChatConfig
from models.wecom_third_party import WeComThirdPartyInstance
from utils.wechat_config_resolver import resolve_wechat_config
from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager


class SendNotificationTool(BaseTool):
    """发送通知工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        return "send_notification"
    
    def get_description(self) -> str:
        return "发送通知消息"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.NOTIFICATION
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            "message": {"type": "string", "required": True, "description": "通知内容"},
            "recipient_type": {"type": "string", "required": True, "description": "接收者类型:wechat,email"},
            "recipient_id": {"type": "string", "required": False, "description": "接收者昵称或者群组/私聊名称"}
        }
    
    def _get_wecom_instance(self, config: WeChatConfig) -> Optional[WeComThirdPartyInstance]:
        """从 WeChatConfig 获取企业微信实例信息"""
        try:
            if not config.wxid:
                api_logger.warning(f"[SendNotificationTool] 配置缺少 wxid: config_id={config.id}")
                return None
            
            # 通过 wxid 匹配 wecom_user_id 查找实例
            instance = self.db.query(WeComThirdPartyInstance).filter(
                WeComThirdPartyInstance.wecom_user_id == config.wxid,
                WeComThirdPartyInstance.status == 2  # 已登录成功
            ).first()
            
            if instance:
                api_logger.debug(f"[SendNotificationTool] 找到企业微信实例: guid={instance.guid}, status={instance.status}")
                return instance
            else:
                api_logger.warning(f"[SendNotificationTool] 未找到已登录的企业微信实例: wxid={config.wxid}")
                return None
                
        except Exception as e:
            api_logger.error(f"[SendNotificationTool] 获取企业微信实例失败: {str(e)}", exc_info=True)
            return None
    
    def _send_to_personal_wechat(
        self, 
        recipient_id: str, 
        message: str
    ) -> Dict[str, Any]:
        """发送到个人微信"""
        try:
            wechat_service = get_wechat_service()
            
            message_send = MessageSend(
                chat_id=recipient_id,
                content=message,
                message_type=MessageType.TEXT
            )
            
            send_result = wechat_service.send_message(message_send)
            
            if send_result.success:
                api_logger.info(f"[SendNotificationTool] 个人微信消息发送成功: {recipient_id}")
                return {
                    "status": "success",
                    "message": "微信消息发送成功",
                    "message_id": send_result.message_id
                }
            else:
                api_logger.error(f"[SendNotificationTool] 个人微信消息发送失败: {send_result.error}")
                return {
                    "status": "error",
                    "message": f"微信消息发送失败: {send_result.error}"
                }
                
        except RuntimeError as e:
            api_logger.error(f"[SendNotificationTool] 微信服务未初始化: {str(e)}")
            return {
                "status": "error",
                "message": f"微信服务未初始化: {str(e)}"
            }
        except Exception as e:
            api_logger.error(f"[SendNotificationTool] 发送个人微信消息时出错: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "message": f"发送消息时出错: {str(e)}"
            }
    
    def _send_to_enterprise_wechat(
        self,
        recipient_id: str,
        message: str,
        instance: WeComThirdPartyInstance,
        config: WeChatConfig
    ) -> Dict[str, Any]:
        """发送到企业微信"""
        try:
            # 从配置中获取服务器地址
            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config('wecom_third_party.server_url', '')
            if not server_url:
                api_logger.warning("[SendNotificationTool] 企业微信第三方API服务器地址未配置")
                server_url = ''  # 使用空字符串作为默认值
            
            # 获取企业微信服务实例
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)
            
            # 发送文本消息
            api_logger.info(f"[SendNotificationTool] 开始发送企业微信文本消息: {recipient_id}")
            send_result = wecom_service.send_text_message(
                guid=instance.guid,
                content=message,
                to_id=recipient_id,
                license_code=instance.license_code
            )
            
            # 检查发送结果
            if send_result and not send_result.get("pending"):
                api_logger.info(f"[SendNotificationTool] 企业微信消息发送成功: {recipient_id}")
                return {
                    "status": "success",
                    "message": "消息发送成功"
                }
            else:
                api_logger.warning(f"[SendNotificationTool] 企业微信消息发送可能超时: {recipient_id}")
                return {
                    "status": "success",
                    "message": "消息发送请求已受理（可能超时）"
                }
                
        except Exception as e:
            api_logger.error(f"[SendNotificationTool] 发送企业微信消息时出错: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "message": f"发送消息时出错: {str(e)}"
            }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行发送通知"""
        params = tool_call.parameters
        message = params.get("message")
        recipient_type = params.get("recipient_type")
        recipient_id = params.get("recipient_id")
        
        api_logger.info(f"[SendNotificationTool] 发送通知 - 类型: {recipient_type}, 接收者: {recipient_id}, 消息: {message[:50] if message else 'None'}...")
        
        try:
            # 处理微信消息
            if recipient_type == "wechat":
                if not message:
                    raise ValueError("消息内容不能为空")
                
                # 如果没有提供 recipient_id，使用当前 group
                if not recipient_id:
                    recipient_id = request.group_name or request.group_id
                    if not recipient_id:
                        raise ValueError("发送微信消息时必须提供 recipient_id，或者确保 request 中包含 group_id 或 group_name")
                    api_logger.info(f"[SendNotificationTool] 使用当前群组作为接收者: {recipient_id}")
                
                # 获取微信配置
                api_logger.info(f"[SendNotificationTool] 开始获取微信配置 - config_id: {request.config_id}, group_id: {request.group_id}, group_name: {request.group_name}")
                config = resolve_wechat_config(self.db, request)
                if not config:
                    api_logger.warning(f"[SendNotificationTool] 无法获取微信配置，尝试使用个人微信服务")
                    # 如果无法获取配置，默认使用个人微信服务（向后兼容）
                    result = self._send_to_personal_wechat(recipient_id, message)
                else:
                    api_logger.info(f"[SendNotificationTool] 成功获取微信配置 - config_id: {config.id}, account_type: {config.account_type}, wxid: {config.wxid}")
                    # 根据账号类型选择发送方式
                    if config.account_type == "official":
                        # 企业微信
                        api_logger.info(f"[SendNotificationTool] 检测到企业微信配置: config_id={config.id}")
                        instance = self._get_wecom_instance(config)
                        if not instance:
                            api_logger.error(f"[SendNotificationTool] 企业微信实例不存在或未登录 - config_id: {config.id}, wxid: {config.wxid}")
                            return {
                                "notification_id": f"NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                                "status": "error",
                                "message": "企业微信实例不存在或未登录",
                                "recipient_type": "wechat",
                                "recipient_id": recipient_id
                            }
                        
                        api_logger.info(f"[SendNotificationTool] 找到企业微信实例 - guid: {instance.guid}, status: {instance.status}")
                        result = self._send_to_enterprise_wechat(
                            recipient_id, message, instance, config
                        )
                    else:
                        # 个人微信
                        api_logger.info(f"[SendNotificationTool] 检测到个人微信配置: config_id={config.id}, account_type={config.account_type}")
                        result = self._send_to_personal_wechat(recipient_id, message)
                
                # 构建返回结果
                return {
                    "notification_id": f"NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                    "status": result.get("status", "error"),
                    "message": result.get("message", "未知错误"),
                    "recipient_type": "wechat",
                    "recipient_id": recipient_id
                }
            
            # 处理其他类型的通知（邮件、短信等）
            elif recipient_type == "email":
                # TODO: 实现邮件发送逻辑
                api_logger.info(f"[SendNotificationTool] 邮件发送功能尚未实现")
                return {
                    "notification_id": f"NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                    "status": "success",
                    "message": "邮件发送功能尚未实现",
                    "recipient_type": "email",
                    "recipient_id": recipient_id
                }
            else:
                # 不支持的通知类型
                api_logger.warning(f"[SendNotificationTool] 不支持的通知类型: {recipient_type}")
                return {
                    "notification_id": f"NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                    "status": "error",
                    "message": f"不支持的通知类型: {recipient_type}",
                    "recipient_type": recipient_type,
                    "recipient_id": recipient_id
                }
                
        except Exception as e:
            api_logger.error(f"[SendNotificationTool] 发送通知失败: {str(e)}")
            return {
                "notification_id": f"NOTIF_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                "status": "error",
                "message": f"发送通知失败: {str(e)}",
                "recipient_type": recipient_type,
                "recipient_id": recipient_id
            }

