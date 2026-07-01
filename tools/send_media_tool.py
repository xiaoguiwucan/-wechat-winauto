"""
发送图片、视频和文件工具
"""
import os
from typing import Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.wechat import MessageSend, MessageType
from core.wechat_manager import get_wechat_service
from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup
from models.wecom_third_party import WeComThirdPartyInstance
from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager


class SendMediaTool(BaseTool):
    """发送图片、视频和文件工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        return "send_media"
    
    def get_description(self) -> str:
        return "发送图片、视频和文件消息"
    
    def get_tool_type(self) -> ToolType:
        return ToolType.FILE_OPERATION
    
    def get_parameters(self) -> Dict[str, Any]:
        return {
            "media_type": {"type": "string", "required": True, "description": "媒体类型: image(图片)、video(视频) 或 file(文件)"},
            "file_path": {"type": "string", "required": True, "description": "文件路径，相对路径基于 uploads 目录，也支持绝对路径"},
            "recipient_id": {"type": "string", "required": False, "description": "接收者id或者聊天配置ID，如果不提供则默认发送到当前群组"}
        }
    
    def _get_wechat_config(self, request: ToolExecutionRequest) -> Optional[WeChatConfig]:
        """从 config_id 或 group_id 获取 WeChatConfig"""
        try:
            # 优先使用 config_id
            if request.config_id:
                config = self.db.query(WeChatConfig).filter(
                    WeChatConfig.id == request.config_id
                ).first()
                if config:
                    api_logger.debug(f"[SendMediaTool] 通过 config_id 找到配置: {config.id}, account_type: {config.account_type}")
                    return config
            
            # 如果没有 config_id，尝试从 group_id 获取
            if request.group_id:
                group = self.db.query(WeChatGroup).filter(
                    (WeChatGroup.group_id == request.group_id) | (WeChatGroup.group_name == request.group_id),
                    WeChatGroup.status == "active"
                ).first()
                
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(
                        WeChatConfig.id == group.config_id
                    ).first()
                    if config:
                        api_logger.debug(f"[SendMediaTool] 通过 group_id 找到配置: {config.id}, account_type: {config.account_type}")
                        return config
            
            # 如果 group_name 存在，也尝试使用
            if request.group_name:
                group = self.db.query(WeChatGroup).filter(
                    WeChatGroup.group_name == request.group_name,
                    WeChatGroup.status == "active"
                ).first()
                
                if group and group.config_id:
                    config = self.db.query(WeChatConfig).filter(
                        WeChatConfig.id == group.config_id
                    ).first()
                    if config:
                        api_logger.debug(f"[SendMediaTool] 通过 group_name 找到配置: {config.id}, account_type: {config.account_type}")
                        return config
            
            api_logger.warning(f"[SendMediaTool] 无法找到微信配置 - config_id: {request.config_id}, group_id: {request.group_id}, group_name: {request.group_name}")
            return None
            
        except Exception as e:
            api_logger.error(f"[SendMediaTool] 获取微信配置失败: {str(e)}", exc_info=True)
            return None
    
    def _get_wecom_instance(self, config: WeChatConfig) -> Optional[WeComThirdPartyInstance]:
        """从 WeChatConfig 获取企业微信实例信息"""
        try:
            if not config.wxid:
                api_logger.warning(f"[SendMediaTool] 配置缺少 wxid: config_id={config.id}")
                return None
            
            # 通过 wxid 匹配 wecom_user_id 查找实例
            instance = self.db.query(WeComThirdPartyInstance).filter(
                WeComThirdPartyInstance.wecom_user_id == config.wxid,
                WeComThirdPartyInstance.status == 2  # 已登录成功
            ).first()
            
            if instance:
                api_logger.debug(f"[SendMediaTool] 找到企业微信实例: guid={instance.guid}, status={instance.status}")
                return instance
            else:
                api_logger.warning(f"[SendMediaTool] 未找到已登录的企业微信实例: wxid={config.wxid}")
                return None
                
        except Exception as e:
            api_logger.error(f"[SendMediaTool] 获取企业微信实例失败: {str(e)}", exc_info=True)
            return None

    @staticmethod
    def _default_recipient_for_request(
        request: ToolExecutionRequest, config: Optional[WeChatConfig]
    ) -> str:
        """未传 recipient_id 时：企业微信用 group_id；个人微信用 group_name 优先。闲鱼用 group_id 优先。"""
        if config is not None and config.account_type == "official":
            return (request.group_id or request.group_name or "").strip()
        if config is not None and config.account_type == "xianyu":
            return (request.group_id or request.group_name or "").strip()
        return (request.group_name or request.group_id or "").strip()
    
    def _send_to_personal_wechat(
        self, 
        recipient_id: str, 
        file_path: str, 
        message_type: MessageType
    ) -> Dict[str, Any]:
        """发送到个人微信"""
        try:
            wechat_service = get_wechat_service()
            
            message_send = MessageSend(
                chat_id=recipient_id,
                content=file_path,
                message_type=message_type
            )
            
            send_result = wechat_service.send_message(message_send)
            
            if send_result.success:
                api_logger.info(f"[SendMediaTool] 个人微信消息发送成功: {recipient_id}, 文件: {file_path}")
                return {
                    "status": "success",
                    "message": "消息发送成功",
                    "message_id": send_result.message_id
                }
            else:
                api_logger.error(f"[SendMediaTool] 个人微信消息发送失败: {send_result.error}")
                return {
                    "status": "error",
                    "message": f"消息发送失败: {send_result.error}"
                }
                
        except RuntimeError as e:
            api_logger.error(f"[SendMediaTool] 微信服务未初始化: {str(e)}")
            return {
                "status": "error",
                "message": f"微信服务未初始化: {str(e)}"
            }
        except Exception as e:
            api_logger.error(f"[SendMediaTool] 发送个人微信消息时出错: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "message": f"发送消息时出错: {str(e)}"
            }
    
    def _send_to_enterprise_wechat(
        self,
        recipient_id: str,
        file_path: str,
        media_type: str,
        instance: WeComThirdPartyInstance,
        config: WeChatConfig
    ) -> Dict[str, Any]:
        """发送到企业微信"""
        try:
            # 从配置中获取服务器地址
            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config('wecom_third_party.server_url', '')
            if not server_url:
                api_logger.warning("[SendMediaTool] 企业微信第三方API服务器地址未配置")
                server_url = ''  # 使用空字符串作为默认值
            
            # 获取企业微信服务实例
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)
            
            if media_type == "image":
                api_logger.info(f"[SendMediaTool] 开始发送图片: {file_path}")
                send_result = wecom_service.send_image_message_by_file_name(
                    guid=instance.guid,
                    filename_or_path=file_path,
                    to_id=recipient_id,
                    license_code=instance.license_code
                )
            elif media_type == "video":
                api_logger.info(f"[SendMediaTool] 开始发送视频: {file_path}")
                send_result = wecom_service.send_video_message_by_file_name(
                    guid=instance.guid,
                    filename_or_path=file_path,
                    to_id=recipient_id,
                    license_code=instance.license_code
                )
            else:  # file
                api_logger.info(f"[SendMediaTool] 开始上传文件到CDN: {file_path}, file_type=5")
                upload_result = wecom_service.upload_file_to_cdn(
                    guid=instance.guid,
                    file_path=file_path,
                    file_type=5,
                    license_code=instance.license_code
                )
                file_id = upload_result.get("fileId", "")
                file_md5 = upload_result.get("fileMd5", "")
                file_size = upload_result.get("fileSize", 0)
                filename = upload_result.get("filename", os.path.basename(file_path))
                file_aes_key = upload_result.get("fileAesKey")
                if not file_id or not file_md5:
                    api_logger.error(f"[SendMediaTool] 文件上传后缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                    return {
                        "status": "error",
                        "message": "文件上传后缺少必要参数"
                    }
                api_logger.info(f"[SendMediaTool] 文件上传成功: file_id={file_id}, filename={filename}")
                send_result = wecom_service.send_file_message(
                    guid=instance.guid,
                    file_id=file_id,
                    file_size=file_size,
                    file_md5=file_md5,
                    filename=filename,
                    to_id=recipient_id,
                    license_code=instance.license_code,
                    file_aes_key=file_aes_key
                )
            
            # 检查发送结果
            if send_result and not send_result.get("pending"):
                api_logger.info(f"[SendMediaTool] 企业微信消息发送成功: {recipient_id}, 文件: {file_path}")
                return {
                    "status": "success",
                    "message": "消息发送成功"
                }
            else:
                api_logger.warning(f"[SendMediaTool] 企业微信消息发送可能超时: {recipient_id}")
                return {
                    "status": "success",
                    "message": "消息发送请求已受理（可能超时）"
                }
                
        except FileNotFoundError as e:
            api_logger.error(f"[SendMediaTool] 文件不存在: {str(e)}")
            return {
                "status": "error",
                "message": f"文件不存在: {str(e)}"
            }
        except Exception as e:
            api_logger.error(f"[SendMediaTool] 发送企业微信消息时出错: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "message": f"发送消息时出错: {str(e)}"
            }
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行发送图片、视频或文件"""
        params = tool_call.parameters
        media_type = params.get("media_type")
        file_path = params.get("file_path")
        recipient_id = params.get("recipient_id")
        
        api_logger.info(f"[SendMediaTool] 发送媒体 - 类型: {media_type}, 接收者: {recipient_id}, 文件: {file_path}")
        
        try:
            # 参数验证
            if not file_path:
                raise ValueError("文件路径不能为空")
            if not media_type:
                raise ValueError("媒体类型不能为空")
            
            # 验证媒体类型
            if media_type not in ["image", "file", "video"]:
                raise ValueError(f"不支持的媒体类型: {media_type}，支持的类型: image, file, video")
            
            # 处理文件路径：相对路径基于 uploads 目录
            if not os.path.exists(file_path) and not os.path.isabs(file_path):
                file_path = os.path.join("uploads", file_path)
            
            # 检查文件是否存在
            if not os.path.exists(file_path):
                api_logger.error(f"[SendMediaTool] 文件不存在: {file_path}")
                return {
                    "media_id": f"MEDIA_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                    "status": "error",
                    "message": f"文件不存在: {file_path}",
                    "media_type": media_type,
                    "file_path": file_path,
                    "recipient_id": recipient_id
                }
            
            # 根据媒体类型选择消息类型
            if media_type == "image":
                message_type = MessageType.IMAGE
            elif media_type == "video":
                message_type = MessageType.VIDEO
            else:
                message_type = MessageType.FILE
            
            # 获取微信配置
            config = self._get_wechat_config(request)
            if not recipient_id:
                recipient_id = self._default_recipient_for_request(request, config)
                if not recipient_id:
                    raise ValueError("发送媒体消息时必须提供 recipient_id，或者确保 request 中包含 group_id 或 group_name")
                api_logger.info(f"[SendMediaTool] 使用当前会话作为接收者: {recipient_id}")
            if not config:
                api_logger.warning(f"[SendMediaTool] 无法获取微信配置，尝试使用个人微信服务")
                # 如果无法获取配置，默认使用个人微信服务（向后兼容）
                result = self._send_to_personal_wechat(recipient_id, file_path, message_type)
            elif config.account_type == "xianyu":
                # 闲鱼：图片与视频均通过 send_image 发送；不支持普通文件
                if media_type not in ("image", "video"):
                    result = {
                        "status": "error",
                        "message": "闲鱼暂不支持发送文件，支持图片与视频（media_type=image 或 video）"
                    }
                else:
                    from services.xianyu_service import XianyuService
                    session = XianyuService._sessions.get(config.id)
                    if not session:
                        result = {
                            "status": "error",
                            "message": "闲鱼会话未运行，请先启动该闲鱼账号"
                        }
                    else:
                        group_info = (request.context or {}).get("group_info", {})
                        chat_id = group_info.get("xianyu_chat_id") or request.group_id or recipient_id
                        to_id = group_info.get("xianyu_to_id") or request.user_id or recipient_id
                        if not chat_id or not to_id:
                            result = {
                                "status": "error",
                                "message": "闲鱼发送图片/视频需要 chat_id 与 to_id，请确保在闲鱼会话上下文中调用"
                            }
                        else:
                            try:
                                session.send_image(chat_id, to_id, file_path)
                                result = {"status": "success", "message": "消息发送成功"}
                            except Exception as e:
                                api_logger.exception("[SendMediaTool] 闲鱼发送图片/视频异常: %s", e)
                                result = {"status": "error", "message": str(e)}
            else:
                # 根据账号类型选择发送方式
                if config.account_type == "official":
                    # 企业微信
                    api_logger.info(f"[SendMediaTool] 检测到企业微信配置: config_id={config.id}")
                    instance = self._get_wecom_instance(config)
                    if not instance:
                        return {
                            "media_id": f"MEDIA_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                            "status": "error",
                            "message": "企业微信实例不存在或未登录",
                            "media_type": media_type,
                            "file_path": file_path,
                            "recipient_id": recipient_id
                        }
                    
                    result = self._send_to_enterprise_wechat(
                        recipient_id, file_path, media_type, instance, config
                    )
                else:
                    # 个人微信
                    api_logger.info(f"[SendMediaTool] 检测到个人微信配置: config_id={config.id}")
                    result = self._send_to_personal_wechat(recipient_id, file_path, message_type)
            
            # 构建返回结果
            return {
                "media_id": f"MEDIA_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                "status": result.get("status", "error"),
                "message": result.get("message", "未知错误"),
                "media_type": media_type,
                "file_path": file_path,
                "recipient_id": recipient_id
            }
                
        except Exception as e:
            api_logger.error(f"[SendMediaTool] 发送媒体失败: {str(e)}", exc_info=True)
            return {
                "media_id": f"MEDIA_{datetime.now().strftime('%Y%m%d%H%M%S')}",
                "status": "error",
                "message": f"发送媒体失败: {str(e)}",
                "media_type": media_type if 'media_type' in locals() else None,
                "file_path": file_path if 'file_path' in locals() else None,
                "recipient_id": recipient_id if 'recipient_id' in locals() else None
            }

