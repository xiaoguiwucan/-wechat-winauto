"""
好友自动回复和拉群服务

处理好友申请通知，自动同意、发送消息和拉群
"""
import logging
import time
import threading
import base64
import hashlib
import re
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from services.wecom_third_party_service import WeComThirdPartyService
from utils.config_manager import get_config_manager
from config.logging import api_logger
from models.wechat_group import WeChatConfig
from models.wecom_third_party import WeComThirdPartyInstance

logger = logging.getLogger(__name__)


class FriendAutoReplyService:
    """好友自动回复和拉群服务"""
    
    # 类变量：存储待处理的群创建请求（所有实例共享）
    # key: 请求唯一标识符, value: 请求信息字典
    _pending_group_creations: Dict[str, Dict[str, Any]] = {}
    _pending_lock = threading.Lock()  # 保护字典的线程锁
    
    def __init__(self, db: Session):
        """
        初始化服务
        
        Args:
            db: 数据库会话
        """
        self.db = db
        self.config_manager = get_config_manager(db)
        # 从配置中获取服务器地址
        server_url = self.config_manager.get_config('wecom_third_party.server_url', '')
        if not server_url:
            logger.warning("企业微信第三方API服务器地址未配置，wecom_service可能无法正常工作")
            server_url = ''
        self.wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
    
    def _sanitize_group_name(self, group_name: str) -> str:
        """
        过滤群名称中的特殊字符，将不支持的特殊字符替换为下划线
        
        企业微信群名只支持：
        - 中文字符（CJK统一汉字）
        - 英文字母（a-z, A-Z）
        - 数字（0-9）
        - 键盘上可以直接输入的正常字符（如：!@#$%^&*()_+-=[]{}|;:'",.<>?/~`空格等）
        
        Args:
            group_name: 原始群名称
            
        Returns:
            过滤后的群名称
        """
        # 定义允许的字符模式：
        # - \u4e00-\u9fff: 中文字符（CJK统一汉字）
        # - \w: 字母、数字、下划线（等同于 [a-zA-Z0-9_]）
        # - \s: 空白字符（空格、制表符等）
        # - !@#$%^&*()_+-=\[\]{}|;:'",.<>?/~`: 键盘上可以直接输入的正常字符
        allowed_pattern = re.compile(
            r'[\u4e00-\u9fff\w\s!@#$%^&*()_+\-=\[\]{}|;:\'",.<>?/~`]',
            re.UNICODE
        )
        
        # 将不在允许范围内的字符替换为下划线
        sanitized = ''.join(
            char if allowed_pattern.fullmatch(char) else '_'
            for char in group_name
        )
        
        return sanitized
    
    def _get_config_by_guid(self, guid: str) -> Optional[WeChatConfig]:
        """通过guid获取账号配置"""
        try:
            # 先获取实例
            instance = self.wecom_service.instance_repo.get_by_guid(guid)
            if not instance or not instance.wecom_user_id:
                logger.warning(f"无法获取实例或用户ID: guid={guid}")
                return None
            
            # 获取账号配置
            config = self.db.query(WeChatConfig).filter(
                WeChatConfig.wxid == instance.wecom_user_id,
                WeChatConfig.account_type == 'official'
            ).first()
            
            return config
        except Exception as e:
            logger.error(f"获取账号配置失败: guid={guid}, error={e}", exc_info=True)
            return None
    
    def _get_friend_auto_reply_config(self, guid: Optional[str] = None) -> Dict[str, Any]:
        """获取好友自动回复配置"""
        default_config = {
            'auto_agree_enabled': False,
            'enabled': False,
            'friend_message1': '',
            'friend_message2': '',
            'friend_message3': '',
            'friend_message1_type': 'text',
            'friend_message2_type': 'text',
            'friend_message3_type': 'text'
        }
        
        # 如果提供了guid，从账号配置读取
        if guid:
            config_obj = self._get_config_by_guid(guid)
            if config_obj and config_obj.stats:
                account_config = config_obj.stats.get('friend_auto_reply_config')
                if account_config:
                    # 合并账号配置和默认配置
                    result = default_config.copy()
                    result.update(account_config)
                    return result
        
        # 如果没有账号配置，返回默认配置
        return default_config
    
    def _get_auto_group_config(self, guid: Optional[str] = None) -> Dict[str, Any]:
        """获取自动拉群配置"""
        default_config = {
            'enabled': False,
            'group_name_template': '{用户名}-{日期}',
            'internal_contact_ids': [],
            'external_contact_ids': [],
            'group_message1': '',
            'group_message2': '',
            'group_message3': '',
            'group_message1_type': 'text',
            'group_message2_type': 'text',
            'group_message3_type': 'text'
        }
        
        # 如果提供了guid，从账号配置读取
        if guid:
            config_obj = self._get_config_by_guid(guid)
            if config_obj and config_obj.stats:
                account_config = config_obj.stats.get('auto_group_config')
                if account_config:
                    # 合并账号配置和默认配置
                    result = default_config.copy()
                    result.update(account_config)
                    # 确保列表类型正确
                    for key in ['internal_contact_ids', 'external_contact_ids']:
                        if key in result and isinstance(result[key], str):
                            try:
                                import json
                                result[key] = json.loads(result[key]) if result[key] else []
                            except:
                                result[key] = []
                        elif key not in result:
                            result[key] = []
                    return result

        # 如果没有账号配置，返回默认配置
        return default_config

    def _get_auto_join_group_config(self, guid: Optional[str] = None) -> Dict[str, Any]:
        """获取自动加群配置（拉进现有群）"""
        default_config = {
            'enabled': False,
            'room_ids': [],
            'is_outer_room': 1,
            'group_message1': '',
            'group_message2': '',
            'group_message3': '',
            'group_message1_type': 'text',
            'group_message2_type': 'text',
            'group_message3_type': 'text'
        }

        # 如果提供了guid，从账号配置读取
        if guid:
            config_obj = self._get_config_by_guid(guid)
            if config_obj and config_obj.stats:
                account_config = config_obj.stats.get('auto_join_group_config')
                if account_config:
                    # 合并账号配置和默认配置
                    result = default_config.copy()
                    result.update(account_config)
                    # 确保列表类型正确
                    if isinstance(result.get('room_ids'), str):
                        try:
                            import json
                            result['room_ids'] = json.loads(result['room_ids']) if result['room_ids'] else []
                        except Exception:
                            result['room_ids'] = []
                    elif not isinstance(result.get('room_ids'), list):
                        result['room_ids'] = []
                    return result

        # 如果没有账号配置，返回默认配置
        return default_config

    def _extract_corp_id_from_identifier(self, msg_unique_identifier: Optional[str]) -> Optional[str]:
        """
        从 msgUniqueIdentifier 中提取 corpId
        
        Args:
            msg_unique_identifier: 消息唯一标识符，格式: contact_apply_friend_across_corp_{corpId}
        
        Returns:
            提取的 corpId，如果无法提取则返回 None
        """
        if not msg_unique_identifier:
            return None
        
        # 格式: contact_apply_friend_across_corp_{corpId}
        if msg_unique_identifier.startswith('contact_apply_friend_across_corp_'):
            parts = msg_unique_identifier.split('_')
            if len(parts) >= 5:
                return parts[-1]  # 返回最后一部分作为 corpId
        
        return None
    
    def handle_friend_apply(
        self,
        guid: str,
        msg_type: int,
        msg_data: Dict[str, Any],
        license_code: str,
        msg_unique_identifier: Optional[str] = None
    ) -> bool:
        """
        处理好友申请通知
        
        Args:
            guid: 实例设备ID
            msg_type: 消息类型（2357或2132）
            msg_data: 消息数据
            license_code: 授权码
            msg_unique_identifier: 消息唯一标识符，用于提取corpId
        
        Returns:
            是否处理成功
        """
        try:
            logger.info(f"处理好友申请通知: guid={guid}, msgType={msg_type}")
            
            # 获取配置（从账号配置读取）
            friend_config = self._get_friend_auto_reply_config(guid=guid)
            
            # 检查是否启用自动通过好友申请
            if not friend_config.get('auto_agree_enabled', False):
                logger.info(f"自动通过好友申请未启用，跳过处理: guid={guid}")
                return False
            
            # 解析好友申请数据
            if msg_type == 2357:
                # 其他人申请成为好友
                contact_id = msg_data.get('contactId')
                contact_nickname = msg_data.get('contactNickname', '')
                user_id = msg_data.get('userId')
                apply_time = msg_data.get('applyTime', 0)
                
                # 提取 corpId：优先从 msgUniqueIdentifier 提取，如果提取失败则使用 msg_data 中的值
                # corp_id = self._extract_corp_id_from_identifier(msg_unique_identifier)
                corp_id = None
                if not corp_id:
                    # 备选方案：从 msg_data 中获取
                    corp_id = msg_data.get('corpId')
                    if corp_id is not None:
                        corp_id = str(corp_id)
                
                logger.info(
                    f"收到好友申请: contactId={contact_id}, "
                    f"nickname={contact_nickname}, userId={user_id}, corpId={corp_id}"
                )
                
                # 同意好友申请
                try:
                    time.sleep(3)  # 等待3秒
                    self.wecom_service.agree_contact(
                        guid=guid,
                        user_id=str(user_id) if user_id else str(contact_id),
                        license_code=license_code,
                        corp_id=corp_id
                    )
                    logger.info(f"已同意好友申请: contactId={contact_id}, corpId={corp_id}")
                except Exception as e:
                    logger.error(f"同意好友申请失败: {e}", exc_info=True)
                    # return False  # 这里不返回错误，因为即使同意失败，也要继续发送消息和拉群
                
                # 发送自动回复消息
                if friend_config.get('enabled', False):
                    time.sleep(1)  # 等待1秒
                    self.send_friend_messages(
                        guid=guid,
                        to_id=str(contact_id),
                        license_code=license_code,
                        friend_config=friend_config,
                        contact_nickname=contact_nickname
                    )
                
                return True
                
            elif msg_type == 2132:
                # 我申请成为其他人的好友，其他人通过了好友申请
                # 这种情况下，我们通常不需要自动回复，因为对方已经通过了我们的申请
                logger.info(f"对方已通过我的好友申请: guid={guid}")
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"处理好友申请失败: {e}", exc_info=True)
            return False
    
    def handle_auto_group_for_new_friend(
        self,
        guid: str,
        new_friend_id: str,
        new_friend_name: str,
        license_code: str
    ) -> Optional[str]:
        """
        为新添加的好友自动创建群组
        
        Args:
            guid: 实例设备ID
            new_friend_id: 新好友ID
            new_friend_name: 新好友名称
            license_code: 授权码
        
        Returns:
            聊天配置ID，如果创建失败或未启用则返回None
        """
        try:
            # 获取自动拉群配置（从账号配置读取）
            group_config = self._get_auto_group_config(guid=guid)
            if not group_config.get('enabled', False):
                logger.info(f"自动拉群未启用，跳过处理: guid={guid}, new_friend_id={new_friend_id}")
                return None
            
            time.sleep(1)  # 等待1秒
            return self.create_auto_group(
                guid=guid,
                new_friend_id=new_friend_id,
                new_friend_name=new_friend_name,
                license_code=license_code,
                group_config=group_config
            )
        except Exception as e:
            logger.error(f"处理自动拉群失败: {e}", exc_info=True)
            return None

    def handle_auto_join_group_for_new_friend(
        self,
        guid: str,
        new_friend_id: str,
        new_friend_name: str,
        license_code: str
    ) -> None:
        """
        为新添加的好友自动拉进选中的现有群

        与自动拉群（建新群）相互独立，各自判断是否启用。

        Args:
            guid: 实例设备ID
            new_friend_id: 新好友ID
            new_friend_name: 新好友名称
            license_code: 授权码
        """
        try:
            # 获取自动加群配置（从账号配置读取）
            join_config = self._get_auto_join_group_config(guid=guid)
            if not join_config.get('enabled', False):
                logger.info(f"自动加群未启用，跳过处理: guid={guid}, new_friend_id={new_friend_id}")
                return

            room_ids = join_config.get('room_ids') or []
            if not room_ids:
                logger.info(f"自动加群未配置目标群，跳过处理: guid={guid}, new_friend_id={new_friend_id}")
                return

            is_outer_room = join_config.get('is_outer_room', 1)
            logger.info(
                f"开始自动加群: new_friend={new_friend_name}({new_friend_id}), "
                f"room_count={len(room_ids)}"
            )

            for room_id in room_ids:
                room_id = str(room_id)
                try:
                    # 把新好友邀请进该现有群
                    self.wecom_service.invite_room_member(
                        guid=guid,
                        room_id=room_id,
                        is_outer_room=is_outer_room,
                        member_list=[new_friend_id],
                        license_code=license_code
                    )
                    logger.info(f"邀请新好友进群成功: room_id={room_id}, new_friend_id={new_friend_id}")

                    # 邀请后等待，再向群里发送欢迎消息（复用自动拉群的消息发送逻辑）
                    time.sleep(5)
                    self.send_group_messages(
                        guid=guid,
                        room_id=room_id,
                        license_code=license_code,
                        group_config=join_config,
                        new_friend_name=new_friend_name
                    )
                except Exception as e:
                    logger.error(
                        f"自动加群处理单个群失败，继续处理其他群: room_id={room_id}, error={e}",
                        exc_info=True
                    )

                # 群之间添加延迟，避免限流
                time.sleep(2)
        except Exception as e:
            logger.error(f"处理自动加群失败: {e}", exc_info=True)

    def send_friend_messages(
        self,
        guid: str,
        to_id: str,
        license_code: str,
        friend_config: Dict[str, Any],
        contact_nickname: str = ''
    ):
        """
        发送好友消息
        
        Args:
            guid: 实例设备ID
            to_id: 接收者ID
            license_code: 授权码
            friend_config: 好友自动回复配置
            contact_nickname: 联系人昵称
        """
        try:
            messages = [
                {
                    'content': friend_config.get('friend_message1', ''),
                    'type': friend_config.get('friend_message1_type', 'text')
                },
                {
                    'content': friend_config.get('friend_message2', ''),
                    'type': friend_config.get('friend_message2_type', 'text')
                },
                {
                    'content': friend_config.get('friend_message3', ''),
                    'type': friend_config.get('friend_message3_type', 'text')
                }
            ]
            
            for idx, msg in enumerate(messages, 1):
                if not msg['content']:
                    continue
                
                # 处理变量替换
                content = msg['content'].replace('{_member_}', contact_nickname)
                
                try:
                    if msg['type'] == 'text':
                        # 发送文字消息
                        self.wecom_service.send_text_message(
                            guid=guid,
                            content=content,
                            to_id=to_id,
                            license_code=license_code
                        )
                        logger.info(f"发送好友文字消息成功: to_id={to_id}, message_idx={idx}")
                    elif msg['type'] == 'image':
                        # 发送图片消息（按文件名/路径上传并发送）
                        file_path = content.strip()
                        if not file_path:
                            logger.error(f"图片消息缺少文件路径: to_id={to_id}, message_idx={idx}")
                            continue
                        
                        try:
                            self.wecom_service.send_image_message_by_file_name(
                                guid=guid,
                                filename_or_path=file_path,
                                to_id=to_id,
                                license_code=license_code
                            )
                            logger.info(f"发送好友图片消息成功: to_id={to_id}, message_idx={idx}, file_path={file_path}")
                        except FileNotFoundError as e:
                            logger.error(f"图片文件不存在: file_path={file_path}, to_id={to_id}, message_idx={idx}, error={e}")
                            continue
                        except Exception as e:
                            logger.error(f"发送好友图片消息失败: to_id={to_id}, message_idx={idx}, error={e}", exc_info=True)
                            continue
                    elif msg['type'] == 'video':
                        # 发送视频消息（需要先上传文件获取fileId）
                        file_path = content.strip()
                        if not file_path:
                            logger.error(f"视频消息缺少文件路径: to_id={to_id}, message_idx={idx}")
                            continue
                        
                        try:
                            # 上传文件到CDN (fileType=4: mp4视频)
                            upload_result = self.wecom_service.upload_file_to_cdn(
                                guid=guid,
                                file_path=file_path,
                                file_type=4,
                                license_code=license_code
                            )
                            
                            # 从上传结果中提取参数
                            file_id = upload_result.get("fileId", "")
                            file_md5 = upload_result.get("fileMd5", "")
                            file_size = upload_result.get("fileSize", 0)
                            filename = upload_result.get("filename", "video.mp4")
                            file_aes_key = upload_result.get("fileAesKey")
                            
                            if not file_id or not file_md5:
                                logger.error(f"视频文件上传后缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                                continue
                            
                            # 视频消息需要 cover_image_size 和 duration
                            # 如果无法获取，使用默认值0
                            cover_image_size = 0
                            duration = 0
                            
                            # 发送视频消息
                            self.wecom_service.send_video_message(
                                guid=guid,
                                file_id=file_id,
                                file_md5=file_md5,
                                file_size=file_size,
                                filename=filename,
                                cover_image_size=cover_image_size,
                                duration=duration,
                                to_id=to_id,
                                license_code=license_code,
                                file_aes_key=file_aes_key,
                                preview_img_url=None
                            )
                            logger.info(f"发送好友视频消息成功: to_id={to_id}, message_idx={idx}, filename={filename}")
                        except FileNotFoundError as e:
                            logger.error(f"视频文件不存在: file_path={file_path}, to_id={to_id}, message_idx={idx}, error={e}")
                            continue
                        except Exception as e:
                            logger.error(f"发送好友视频消息失败: to_id={to_id}, message_idx={idx}, error={e}", exc_info=True)
                            continue
                    
                    # 消息之间添加延迟，避免发送过快
                    if idx < len(messages):
                        time.sleep(1)
                        
                except Exception as e:
                    logger.error(f"发送好友消息失败: message_idx={idx}, error={e}", exc_info=True)
                    # 继续发送下一条消息
                    continue
                    
        except Exception as e:
            logger.error(f"发送好友消息异常: {e}", exc_info=True)
    
    def _store_pending_group_creation(
        self,
        guid: str,
        user_id: str,
        member_list: List[str],
        new_friend_id: str,
        new_friend_name: str,
        group_name: str,
        group_config: Dict[str, Any],
        license_code: str
    ) -> str:
        """
        存储待处理的群创建请求
        
        Args:
            guid: 实例设备ID
            user_id: 创建群的用户ID
            member_list: 群成员列表
            new_friend_id: 新添加的好友ID
            new_friend_name: 新添加的好友名称
            group_name: 群名称
            group_config: 自动拉群配置
            license_code: 授权码
        
        Returns:
            请求唯一标识符
        """
        # 生成请求唯一标识符：基于 guid、user_id 和成员列表的哈希值
        member_list_str = ';'.join(sorted(member_list))  # 排序以确保一致性
        hash_input = f"{guid}_{user_id}_{member_list_str}"
        request_id = hashlib.md5(hash_input.encode()).hexdigest()
        
        # 存储请求信息
        request_info = {
            'guid': guid,
            'user_id': user_id,
            'member_list': member_list,
            'new_friend_id': new_friend_id,
            'new_friend_name': new_friend_name,
            'group_name': group_name,
            'group_config': group_config,
            'license_code': license_code,
            'created_at': datetime.now(),
            'request_id': request_id
        }
        
        with FriendAutoReplyService._pending_lock:
            FriendAutoReplyService._pending_group_creations[request_id] = request_info
        
        logger.info(
            f"已存储待处理的群创建请求: request_id={request_id}, "
            f"guid={guid}, user_id={user_id}, member_count={len(member_list)}"
        )
        
        return request_id
    
    def _find_pending_group_creation(
        self,
        guid: str,
        user_id: str,
        callback_member_list: List[str]
    ) -> Optional[Dict[str, Any]]:
        """
        查找匹配的待处理群创建请求
        
        Args:
            guid: 实例设备ID
            user_id: 创建群的用户ID
            callback_member_list: 回调中的成员列表
        
        Returns:
            匹配的请求信息，如果未找到则返回None
        """
        with FriendAutoReplyService._pending_lock:
            # 将回调中的成员列表转换为集合（忽略顺序）
            callback_member_set = set(str(m) for m in callback_member_list)
            
            # 遍历所有待处理的请求
            for request_id, request_info in FriendAutoReplyService._pending_group_creations.items():
                # 检查 guid 和 user_id 是否匹配
                if request_info.get('guid') != guid:
                    continue
                if request_info.get('user_id') != str(user_id):
                    continue
                
                # 检查成员列表是否匹配
                request_member_list = request_info.get('member_list', [])
                request_member_set = set(str(m) for m in request_member_list)
                
                # 允许部分匹配：回调中的成员列表可能包含创建者，而请求中的成员列表不包含
                # 所以只要请求中的所有成员都在回调的成员列表中，就认为匹配
                if request_member_set.issubset(callback_member_set):
                    logger.info(
                        f"找到匹配的待处理群创建请求: request_id={request_id}, "
                        f"guid={guid}, user_id={user_id}, "
                        f"request_members={len(request_member_set)}, "
                        f"callback_members={len(callback_member_set)}"
                    )
                    return request_info
            
            logger.debug(
                f"未找到匹配的待处理群创建请求: guid={guid}, "
                f"user_id={user_id}, callback_member_count={len(callback_member_list)}"
            )
            return None
    
    def _remove_pending_group_creation(self, request_id: str) -> bool:
        """
        移除已处理的待处理群创建请求
        
        Args:
            request_id: 请求唯一标识符
        
        Returns:
            是否成功移除
        """
        with FriendAutoReplyService._pending_lock:
            if request_id in FriendAutoReplyService._pending_group_creations:
                del FriendAutoReplyService._pending_group_creations[request_id]
                logger.info(f"已移除待处理的群创建请求: request_id={request_id}")
                return True
            return False
    
    def _cleanup_expired_pending_requests(self, timeout_minutes: int = 5):
        """
        清理超时的待处理请求
        
        Args:
            timeout_minutes: 超时时间（分钟）
        """
        current_time = datetime.now()
        timeout_delta = timedelta(minutes=timeout_minutes)
        
        expired_request_ids = []
        
        with FriendAutoReplyService._pending_lock:
            for request_id, request_info in FriendAutoReplyService._pending_group_creations.items():
                created_at = request_info.get('created_at')
                if created_at and (current_time - created_at) > timeout_delta:
                    expired_request_ids.append(request_id)
            
            # 移除超时的请求
            for request_id in expired_request_ids:
                del FriendAutoReplyService._pending_group_creations[request_id]
                logger.info(f"已清理超时的待处理群创建请求: request_id={request_id}")
        
        if expired_request_ids:
            logger.info(f"清理了 {len(expired_request_ids)} 个超时的待处理群创建请求")
    
    def create_auto_group(
        self,
        guid: str,
        new_friend_id: str,
        new_friend_name: str,
        license_code: str,
        group_config: Dict[str, Any]
    ) -> Optional[str]:
        """
        自动创建群组
        
        Args:
            guid: 实例设备ID
            new_friend_id: 新添加的好友ID
            new_friend_name: 新添加的好友名称
            license_code: 授权码
            group_config: 自动拉群配置
        
        Returns:
            聊天配置ID，如果创建失败则返回None
        """
        try:
            logger.info(f"开始自动创建群组: new_friend={new_friend_name}({new_friend_id})")
            
            # 获取配置的联系人列表
            internal_contact_ids = group_config.get('internal_contact_ids', [])
            external_contact_ids = group_config.get('external_contact_ids', [])
            
            # 构建群成员列表
            member_list = []
            
            # 添加内部联系人
            if internal_contact_ids:
                member_list.extend([str(uid) for uid in internal_contact_ids])
            
            # 添加外部联系人
            if external_contact_ids:
                member_list.extend([str(uid) for uid in external_contact_ids])
            
            # 添加新添加的好友
            member_list.append(new_friend_id)
            
            if len(member_list) < 2:
                logger.warning(f"群成员数量不足，无法创建群组: member_count={len(member_list)}")
                return None
            
            # 生成群名称：使用模板字符串替换
            template = group_config.get('group_name_template', '')
            if not template:
                template = "{用户名}-{日期}"
            
            date_str = datetime.now().strftime('%m-%d')
            group_name = template.replace('{用户名}', new_friend_name)
            group_name = group_name.replace('{日期}', date_str)
            
            # 过滤特殊字符，将不支持的特殊字符替换为下划线
            group_name = self._sanitize_group_name(group_name)
            
            # 创建群组（1表示外部群，0表示内部群）
            # 一律创建外部群，避免外部成员无法加入内部群聊的问题
            is_outer_room = 1
            
            result = self.wecom_service.create_room(
                guid=guid,
                member_list=member_list,
                is_outer_room=is_outer_room,
                license_code=license_code
            )

            # 底层500100超时视为正常，可能为异步创建，此时不强制要求立即拿到roomId
            if isinstance(result, dict) and result.get('pending'):
                logger.info("创建群组请求已受理但底层超时（500100），视为正常，后续由回调或任务继续处理")
                
                # 获取当前用户的 user_id（用于后续匹配）
                try:
                    instance = self.wecom_service.instance_repo.get_by_guid(guid)
                    if instance:
                        # 优先使用实例中的 wecom_user_id，如果没有则从配置中获取
                        user_id = instance.wecom_user_id
                        if not user_id:
                            config = self.wecom_service.get_or_create_config(instance)
                            if config:
                                user_id = config.wxid
                        
                        if user_id:
                            user_id = str(user_id)
                            # 存储待处理的请求
                            request_id = self._store_pending_group_creation(
                                guid=guid,
                                user_id=user_id,
                                member_list=member_list,
                                new_friend_id=new_friend_id,
                                new_friend_name=new_friend_name,
                                group_name=group_name,
                                group_config=group_config,
                                license_code=license_code
                            )
                            logger.info(
                                f"群创建请求已存储，等待回调处理: request_id={request_id}, "
                                f"guid={guid}, user_id={user_id}, group_name={group_name}"
                            )
                            # 清理超时的请求
                            self._cleanup_expired_pending_requests()
                            return None
                        else:
                            logger.warning(f"无法获取用户ID，无法存储待处理的群创建请求: guid={guid}")
                    else:
                        logger.warning(f"未找到实例，无法存储待处理的群创建请求: guid={guid}")
                except Exception as e:
                    logger.error(f"存储待处理的群创建请求失败: {e}", exc_info=True)
                
                # 即使存储失败，也返回 None，因为无法继续处理
                return None

            room_id = result.get('roomId')
            if not room_id:
                logger.error(f"创建群组失败，未返回roomId: result={result}")
                return None
            
            # 重命名群组
            try:
                time.sleep(3)  # 等待3秒
                self.wecom_service.modify_room_name(
                    guid=guid,
                    room_id=room_id,
                    name=group_name,
                    license_code=license_code
                )
                logger.info(f"群组创建成功并已重命名: roomId={room_id}, groupName={group_name}, memberCount={len(member_list)}")
            except Exception as e:
                logger.warning(f"群组创建成功但重命名失败: roomId={room_id}, groupName={group_name}, error={e}")
                logger.info(f"群组创建成功: roomId={room_id}, groupName={group_name}, memberCount={len(member_list)}")
            
            # 发送群组欢迎消息
            time.sleep(5)  # 等待5秒
            self.send_group_messages(
                guid=guid,
                room_id=room_id,
                license_code=license_code,
                group_config=group_config,
                new_friend_name=new_friend_name
            )
            
            return room_id
            
        except Exception as e:
            logger.error(f"自动创建群组失败: {e}", exc_info=True)
            return None
    
    def send_group_messages(
        self,
        guid: str,
        room_id: str,
        license_code: str,
        group_config: Dict[str, Any],
        new_friend_name: str = ''
    ):
        """
        发送群组消息
        
        Args:
            guid: 实例设备ID
            room_id: 聊天配置ID
            license_code: 授权码
            group_config: 自动拉群配置
            new_friend_name: 新成员名称
        """
        try:
            messages = [
                {
                    'content': group_config.get('group_message1', ''),
                    'type': group_config.get('group_message1_type', 'text')
                },
                {
                    'content': group_config.get('group_message2', ''),
                    'type': group_config.get('group_message2_type', 'text')
                },
                {
                    'content': group_config.get('group_message3', ''),
                    'type': group_config.get('group_message3_type', 'text')
                }
            ]
            
            for idx, msg in enumerate(messages, 1):
                if not msg['content']:
                    continue
                
                # 处理变量替换
                content = msg['content'].replace('{_member_}', new_friend_name)
                
                try:
                    if msg['type'] == 'text':
                        # 发送文字消息
                        self.wecom_service.send_text_message(
                            guid=guid,
                            content=content,
                            to_id=room_id,
                            license_code=license_code
                        )
                        logger.info(f"发送群组文字消息成功: room_id={room_id}, message_idx={idx}")
                    elif msg['type'] == 'image':
                        # 发送图片消息（按文件名/路径上传并发送，群组消息使用room_id作为to_id）
                        file_path = content.strip()
                        if not file_path:
                            logger.error(f"群组图片消息缺少文件路径: room_id={room_id}, message_idx={idx}")
                            continue
                        
                        try:
                            self.wecom_service.send_image_message_by_file_name(
                                guid=guid,
                                filename_or_path=file_path,
                                to_id=room_id,
                                license_code=license_code
                            )
                            logger.info(f"发送群组图片消息成功: room_id={room_id}, message_idx={idx}, file_path={file_path}")
                        except FileNotFoundError as e:
                            logger.error(f"群组图片文件不存在: file_path={file_path}, room_id={room_id}, message_idx={idx}, error={e}")
                            continue
                        except Exception as e:
                            logger.error(f"发送群组图片消息失败: room_id={room_id}, message_idx={idx}, error={e}", exc_info=True)
                            continue
                    elif msg['type'] == 'video':
                        # 发送视频消息（需要先上传文件获取fileId）
                        file_path = content.strip()
                        if not file_path:
                            logger.error(f"群组视频消息缺少文件路径: room_id={room_id}, message_idx={idx}")
                            continue
                        
                        try:
                            # 上传文件到CDN (fileType=4: mp4视频)
                            upload_result = self.wecom_service.upload_file_to_cdn(
                                guid=guid,
                                file_path=file_path,
                                file_type=4,
                                license_code=license_code
                            )
                            
                            # 从上传结果中提取参数
                            file_id = upload_result.get("fileId", "")
                            file_md5 = upload_result.get("fileMd5", "")
                            file_size = upload_result.get("fileSize", 0)
                            filename = upload_result.get("filename", "video.mp4")
                            file_aes_key = upload_result.get("fileAesKey")
                            
                            if not file_id or not file_md5:
                                logger.error(f"群组视频文件上传后缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                                continue
                            
                            # 视频消息需要 cover_image_size 和 duration
                            # 如果无法获取，使用默认值0
                            cover_image_size = 0
                            duration = 0
                            
                            # 发送视频消息（群组消息使用room_id作为to_id）
                            self.wecom_service.send_video_message(
                                guid=guid,
                                file_id=file_id,
                                file_md5=file_md5,
                                file_size=file_size,
                                filename=filename,
                                cover_image_size=cover_image_size,
                                duration=duration,
                                to_id=room_id,
                                license_code=license_code,
                                file_aes_key=file_aes_key,
                                preview_img_url=None
                            )
                            logger.info(f"发送群组视频消息成功: room_id={room_id}, message_idx={idx}, filename={filename}")
                        except FileNotFoundError as e:
                            logger.error(f"群组视频文件不存在: file_path={file_path}, room_id={room_id}, message_idx={idx}, error={e}")
                            continue
                        except Exception as e:
                            logger.error(f"发送群组视频消息失败: room_id={room_id}, message_idx={idx}, error={e}", exc_info=True)
                            continue
                    
                    # 消息之间添加延迟
                    if idx < len(messages):
                        time.sleep(1)
                        
                except Exception as e:
                    logger.error(f"发送群组消息失败: message_idx={idx}, error={e}", exc_info=True)
                    # 继续发送下一条消息
                    continue
                    
        except Exception as e:
            logger.error(f"发送群组消息异常: {e}", exc_info=True)

