"""
企业微信第三方API二维码状态轮询服务

后端调用第三方API进行轮询检测，状态变化时更新数据库和内存缓存
"""
import logging
import threading
import time
from typing import Dict, Optional, Any
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import and_

from services.wecom_third_party_service import WeComThirdPartyService
from services.wecom_third_party_service import WeComThirdPartyInstanceRepository
from utils.wecom_license_generator import is_license_expired
from config.logging import api_logger
from models.wechat_group import WeChatConfig, WeChatGroup
from sqlalchemy import and_

logger = logging.getLogger(__name__)


class PollingStatus:
    """轮询状态信息"""
    def __init__(self):
        self.status: int = 0  # 当前状态码
        self.qrcode_key: Optional[str] = None
        self.nickname: Optional[str] = None
        self.user_id: Optional[str] = None
        self.last_update: Optional[datetime] = None
        self.is_polling: bool = False


class WeComThirdPartyQrcodePoller:
    """二维码状态轮询服务"""
    
    def __init__(self, db: Session):
        """
        初始化轮询服务
        
        Args:
            db: 数据库会话
        """
        self.db = db
        self._polling_threads: Dict[str, threading.Thread] = {}
        self._polling_status: Dict[str, PollingStatus] = {}
        self._stop_events: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()
    
    def start_polling(
        self,
        guid: str,
        server_url: str,
        license_code: str,
        callback_url: Optional[str] = None
    ) -> bool:
        """
        开始轮询指定实例的二维码状态
        
        Args:
            guid: 实例设备ID
            server_url: 第三方API服务器地址
            license_code: 授权码
            callback_url: 回调地址（登录成功后设置）
        
        Returns:
            是否成功启动轮询
        """
        with self._lock:
            # 检查是否已在轮询
            if guid in self._polling_threads:
                thread = self._polling_threads[guid]
                if thread.is_alive():
                    logger.warning(f"实例 {guid} 已在轮询中")
                    return False
            
            # 检查授权码是否过期
            if is_license_expired(license_code):
                logger.error(f"实例 {guid} 授权码已过期，无法开始轮询")
                # 更新实例状态为-1
                repo = WeComThirdPartyInstanceRepository(self.db)
                repo.update_status(guid, -1)
                return False
            
            # 创建停止事件
            stop_event = threading.Event()
            self._stop_events[guid] = stop_event
            
            # 创建状态对象
            status = PollingStatus()
            status.is_polling = True
            self._polling_status[guid] = status
            
            # 创建轮询线程
            thread = threading.Thread(
                target=self._polling_loop,
                args=(guid, server_url, license_code, callback_url, stop_event),
                daemon=True,
                name=f"QrcodePoller-{guid}"
            )
            self._polling_threads[guid] = thread
            thread.start()
            
            logger.info(f"开始轮询实例 {guid} 的二维码状态")
            return True
    
    def stop_polling(self, guid: str) -> bool:
        """
        停止轮询
        
        Args:
            guid: 实例设备ID
        
        Returns:
            是否成功停止
        """
        with self._lock:
            if guid not in self._stop_events:
                return False
            
            # 设置停止事件
            stop_event = self._stop_events[guid]
            stop_event.set()
            
            # 等待线程结束（最多5秒）
            if guid in self._polling_threads:
                thread = self._polling_threads[guid]
                thread.join(timeout=5)
            
            # 清理
            if guid in self._polling_status:
                self._polling_status[guid].is_polling = False
            
            del self._stop_events[guid]
            if guid in self._polling_threads:
                del self._polling_threads[guid]
            
            logger.info(f"停止轮询实例 {guid} 的二维码状态")
            return True
    
    def get_polling_status(self, guid: str) -> Optional[Dict[str, Any]]:
        """
        获取当前轮询状态和最新状态码
        
        Args:
            guid: 实例设备ID
        
        Returns:
            状态信息字典，如果不存在返回None
        """
        with self._lock:
            if guid not in self._polling_status:
                return None
            
            status = self._polling_status[guid]
            return {
                'status': status.status,
                'qrcode_key': status.qrcode_key,
                'nickname': status.nickname,
                'user_id': status.user_id,
                'last_update': status.last_update.isoformat() if status.last_update else None,
                'is_polling': status.is_polling
            }
    
    def _polling_loop(
        self,
        guid: str,
        server_url: str,
        license_code: str,
        callback_url: Optional[str],
        stop_event: threading.Event
    ):
        """
        轮询循环
        
        Args:
            guid: 实例设备ID
            server_url: 第三方API服务器地址
            license_code: 授权码
            callback_url: 回调地址
            stop_event: 停止事件
        """
        repo = WeComThirdPartyInstanceRepository(self.db)
        service = WeComThirdPartyService(server_url, self.db)
        
        logger.info(f"轮询循环开始: {guid}")
        
        try:
            while not stop_event.is_set():
                try:
                    # 检查授权码是否过期
                    if is_license_expired(license_code):
                        logger.warning(f"实例 {guid} 授权码已过期，停止轮询")
                        repo.update_status(guid, -1)
                        break
                    
                    # 调用第三方API检测状态
                    status_data = service.check_login_qrcode_status(guid, license_code)
                    
                    current_status = status_data.get('loginQrcodeStatus', 0)
                    qrcode_key = status_data.get('loginQrcodeKey', '')
                    nickname = status_data.get('nickname', '')
                    user_id = status_data.get('userId', '')
                    
                    # 更新内存状态
                    with self._lock:
                        if guid in self._polling_status:
                            status = self._polling_status[guid]
                            status.status = current_status
                            status.qrcode_key = qrcode_key
                            status.nickname = nickname
                            status.user_id = user_id
                            status.last_update = datetime.now()
                    
                    # 更新数据库状态
                    repo.update_status(guid, current_status)
                    
                    # 如果登录成功（状态码为2）
                    if current_status == 2:
                        logger.info(f"实例 {guid} 登录成功")
                        
                        # 更新用户信息
                        user_info = {
                            'acctid': status_data.get('userId', ''),
                            'nickname': nickname,
                            'avatarUrl': status_data.get('avatar', ''),
                            'corpId': status_data.get('corpId', ''),
                            'corpName': status_data.get('corpName', ''),
                            'corpLogo': status_data.get('corpLogo', '')
                        }
                        repo.update_user_info(guid, wecom_user_id=user_id, wecom_user_info=user_info)
                        
                        # 登录成功后取消代理（restore 阶段可能使用了 proxyUrl）
                        try:
                            service.cancel_proxy(guid, license_code)
                            logger.info(f"实例 {guid} 已取消代理")
                        except Exception as e:
                            logger.warning(f"实例 {guid} 取消代理失败: {e}")
                        
                        # 设置回调地址（先删掉之前的回调，再设置新的）
                        if callback_url:
                            try:
                                existing_urls = service.get_guid_notify_urls(guid, license_code)
                                for old_url in existing_urls:
                                    try:
                                        service.del_guid_notify_url(guid, old_url, license_code)
                                        logger.info(f"实例 {guid} 已删除旧回调: {old_url}")
                                    except Exception as e:
                                        logger.warning(f"实例 {guid} 删除旧回调失败 {old_url}: {e}")
                                service.set_guid_notify_url(guid, callback_url, license_code)
                                logger.info(f"实例 {guid} 回调地址设置成功: {callback_url}")
                            except Exception as e:
                                logger.error(f"实例 {guid} 设置回调地址失败: {e}")
                        
                        # 执行登录后处理
                        instance = repo.get_by_guid(guid)
                        if instance:
                            _handle_login_success(self.db, guid, instance, user_info)
                        
                        break
                    
                    # 如果登录失败或用户取消（状态码3或4）
                    elif current_status in [3, 4]:
                        logger.info(f"实例 {guid} 登录失败或取消，状态码: {current_status}")
                        break
                    
                    # 等待2-3秒后继续
                    stop_event.wait(2.5)
                    
                except Exception as e:
                    logger.error(f"轮询实例 {guid} 时出错: {e}", exc_info=True)
                    # 出错后等待5秒再继续
                    stop_event.wait(5)
        
        except Exception as e:
            logger.error(f"轮询循环异常: {e}", exc_info=True)
        finally:
            # 清理
            with self._lock:
                if guid in self._polling_status:
                    self._polling_status[guid].is_polling = False
            logger.info(f"轮询循环结束: {guid}")


def _handle_login_success(db: Session, guid: str, instance, user_info: Dict[str, Any]):
    """
    处理登录成功后的操作
    
    1. 更新实例的当前登录用户信息（已在轮询器中完成）
    2. 调用setGuidNotifyUrl API设置回调（已在轮询器中完成）
    3. 在wechat_configs表中查找或创建配置
    4. 在wechat_groups表中查找或创建默认群组
    """
    try:
        wecom_user_id = user_info.get('acctid') or instance.wecom_user_id
        nickname = user_info.get('nickname', '')
        
        if not wecom_user_id:
            logger.warning(f"实例 {guid} 登录成功但缺少用户ID")
            return
        
        # 3. 在wechat_configs表中查找或创建配置
        config = db.query(WeChatConfig).filter(
            WeChatConfig.wxid == wecom_user_id,
            WeChatConfig.account_type == 'official'
        ).first()
        
        if not config:
            # 创建新配置
            config_name = f"{nickname}的企业微信配置" if nickname else f"企业微信配置-{guid}"
            config = WeChatConfig(
                name=config_name,
                account_type='official',
                wxid=wecom_user_id,
                nickname=nickname,
                avatar=user_info.get('avatarUrl', ''),
                status='active',
                connection_status='connected'
            )
            db.add(config)
            db.commit()
            db.refresh(config)
            logger.info(f"创建微信配置: {config.name} (ID: {config.id})")
        else:
            # 更新连接状态
            config.connection_status = 'connected'
            config.nickname = nickname
            if user_info.get('avatarUrl'):
                config.avatar = user_info.get('avatarUrl')
            db.commit()
            logger.info(f"更新微信配置连接状态: {config.name} (ID: {config.id})")
        
        # 4. 在wechat_groups表中查找或创建默认群组
        # 使用企业微信ID作为group_id创建默认群组
        group = db.query(WeChatGroup).filter(
            WeChatGroup.config_id == config.id,
            WeChatGroup.group_id == wecom_user_id
        ).first()
        
        if not group:
            group = WeChatGroup(
                config_id=config.id,
                group_id=wecom_user_id,
                group_name=f"{nickname}的默认群组" if nickname else f"默认群组-{wecom_user_id}",
                status='active'
            )
            db.add(group)
            db.commit()
            db.refresh(group)
            logger.info(f"创建默认群组: {group.group_name} (ID: {group.id})")
        
    except Exception as e:
        logger.error(f"处理登录成功后操作失败: {e}", exc_info=True)
        db.rollback()

