"""
企业微信第三方API服务

封装第三方API的所有调用，包括租户管理、实例管理、登录、消息等
"""
import logging
from operator import contains
import os
import requests
import threading
import copy
import time
import random
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, desc, asc
from sqlalchemy import inspect

from models.wecom_third_party import WeComThirdPartyInstance
from models.wechat_group import WeChatGroup, WeChatConfig, WeChatFriend
from database.repository import BaseRepository
from utils.wecom_license_generator import parse_license_code, extract_guid
from config.logging import api_logger
from services.message_save_service import message_save_service
from schemas.wechat import MessageCreate, MessageType, MessageDirection, ChatType
from utils.config_manager import get_config_manager
from utils.datetime_utc import utc_now

logger = logging.getLogger(__name__)


class WeComThirdPartyInstanceRepository(BaseRepository[WeComThirdPartyInstance]):
    """企业微信第三方API运行实例数据访问层"""
    
    def __init__(self, db: Session):
        super().__init__(WeComThirdPartyInstance, db)
    
    def get_by_guid(self, guid: str) -> Optional[WeComThirdPartyInstance]:
        """根据guid获取实例"""
        return self.db.query(WeComThirdPartyInstance).filter(
            WeComThirdPartyInstance.guid == guid
        ).first()
    
    def get_by_status(self, status: int) -> List[WeComThirdPartyInstance]:
        """根据状态获取实例列表"""
        return self.db.query(WeComThirdPartyInstance).filter(
            WeComThirdPartyInstance.status == status
        ).all()
    
    def get_expired_instances(self) -> List[WeComThirdPartyInstance]:
        """获取已过期的实例列表"""
        current_time = datetime.now()
        return self.db.query(WeComThirdPartyInstance).filter(
            WeComThirdPartyInstance.expire_time < current_time
        ).all()
    
    def get_by_device_type(self, device_type: int) -> List[WeComThirdPartyInstance]:
        """根据设备类型获取实例列表"""
        return self.db.query(WeComThirdPartyInstance).filter(
            WeComThirdPartyInstance.device_type == device_type
        ).all()
    
    def get_active_instances(self) -> List[WeComThirdPartyInstance]:
        """获取已登录成功的实例列表（状态为2）"""
        return self.db.query(WeComThirdPartyInstance).filter(
            WeComThirdPartyInstance.status == 2
        ).all()
    
    def update_status(self, guid: str, status: int) -> bool:
        """更新实例状态"""
        instance = self.get_by_guid(guid)
        if instance:
            instance.status = status
            self.db.commit()
            return True
        return False
    
    def update_user_info(
        self,
        guid: str,
        wecom_user_id: Optional[str] = None,
        wecom_user_info: Optional[dict] = None
    ) -> bool:
        """更新企业微信用户信息"""
        instance = self.get_by_guid(guid)
        if instance:
            if wecom_user_id is not None:
                instance.wecom_user_id = wecom_user_id
            if wecom_user_info is not None:
                instance.wecom_user_info = wecom_user_info
            self.db.commit()
            return True
        return False


class TenantTokenCache:
    """租户令牌缓存管理器"""
    
    def __init__(self):
        self._token: Optional[str] = None
        self._expires_at: Optional[datetime] = None
        self._lock = threading.Lock()
    
    def get_token(self) -> Optional[str]:
        """获取缓存的令牌（如果未过期）"""
        with self._lock:
            if self._token and self._expires_at:
                # 提前5分钟过期，避免边界问题
                if datetime.now() < self._expires_at - timedelta(minutes=5):
                    return self._token
            return None
    
    def set_token(self, token: str, expires_in: int):
        """设置令牌和过期时间"""
        with self._lock:
            self._token = token
            self._expires_at = datetime.now() + timedelta(seconds=expires_in)
            logger.info(f"租户令牌已缓存，过期时间: {self._expires_at}")
    
    def clear(self):
        """清除缓存的令牌"""
        with self._lock:
            self._token = None
            self._expires_at = None


class WeComThirdPartyService:
    """企业微信第三方API服务"""
    
    # 类变量：联系人缓存（内存缓存）
    # 结构：{guid: {'external': {'contacts': [...], 'expires_at': datetime}, 'internal': {...}}}
    _contact_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
    _contact_cache_lock = threading.Lock()
    
    # 类变量：串行化锁和调用时间记录（按guid分组）
    _serial_locks: Dict[str, threading.Lock] = {}
    _last_call_times: Dict[str, Optional[float]] = {}
    _locks_dict_lock = threading.Lock()  # 保护字典的并发访问
    
    def __init__(self, server_url: str, db: Session):
        """
        初始化服务
        
        Args:
            server_url: 第三方API服务器地址
            db: 数据库会话
        """
        self.server_url = server_url.rstrip('/')
        self.db = db
        self._token_cache: Dict[str, TenantTokenCache] = {}  # 按app_id缓存令牌
        self.instance_repo = WeComThirdPartyInstanceRepository(db)  # 实例仓库
        self.config_manager = get_config_manager(db)  # 配置管理器
    
    def update_server_url(self, server_url: str):
        """
        更新服务器地址
        
        Args:
            server_url: 新的服务器地址
        """
        self.server_url = server_url.rstrip('/')
        logger.info(f"已更新服务器地址: {self.server_url}")
    
    def _serialized_call(self, guid: str, func, *args, **kwargs):
        """串行化执行方法，控制调用间隔（按guid分组）"""
        # 获取或创建对应guid的锁（双重检查锁定模式）
        if guid not in type(self)._serial_locks:
            with type(self)._locks_dict_lock:
                if guid not in type(self)._serial_locks:
                    type(self)._serial_locks[guid] = threading.Lock()
                    type(self)._last_call_times[guid] = None
        
        # 使用对应guid的锁和时间记录
        with type(self)._serial_locks[guid]:
            current_time = time.time()
            if type(self)._last_call_times[guid] is not None:
                elapsed = current_time - type(self)._last_call_times[guid]
                # 从配置中获取调用间隔和延时范围
                min_interval = self.config_manager.get_config('wecom_third_party.api_call_min_interval', 3.0)
                delay_min = self.config_manager.get_config('wecom_third_party.api_call_delay_range_min', 1.0)
                delay_max = self.config_manager.get_config('wecom_third_party.api_call_delay_range_max', 5.0)
                if elapsed < min_interval:
                    delay = random.uniform(delay_min, delay_max)
                    time.sleep(delay)
            result = func(*args, **kwargs)
            type(self)._last_call_times[guid] = time.time()
            return result

    def _serialized_send_call(self, guid: str, func, context: str = "wecom.send"):
        """串行化执行发送类 API，并在 server 模式下校验应用授权。"""
        from core.license_guard import require_send_capability
        if not require_send_capability(context):
            raise Exception("服务器授权不可用，无法发送消息")
        return self._serialized_call(guid, func)
    
    def _get_token_cache(self, app_id: str) -> TenantTokenCache:
        """获取指定app_id的令牌缓存"""
        if app_id not in self._token_cache:
            self._token_cache[app_id] = TenantTokenCache()
        return self._token_cache[app_id]
    
    def _get_headers(self, token: Optional[str] = None) -> Dict[str, str]:
        """获取请求头"""
        headers = {
            'Content-Type': 'application/json'
        }
        if token:
            headers['Authorization'] = f'Bearer {token}'
        return headers

    def _is_timeout_ok_response(self, response: requests.Response) -> bool:
        """
        判断是否为可接受的超时响应：HTTP 500 且业务 code = 500100
        这类超时由底层客户端返回，实际请求已受理，应视为正常。
        """
        if response.status_code != 500:
            return False
        try:
            result = response.json()
            return result.get('code') == 500100
        except Exception:
            # 兜底：文本中包含500100时也认为是该类可接受超时
            return "500100" in (response.text or "")

    def _handle_result_with_timeout_ok(self, result: Dict[str, Any], action_desc: str) -> Dict[str, Any]:
        """
        统一处理接口返回：code==0 正常；code==500100 视为正常并返回 pending 标记；其它抛异常。
        """
        code = result.get('code')
        if code == 0:
            return result.get('data', {}) if isinstance(result.get('data'), dict) else result.get('data', {}) or {}
        if code == 500100:
            logger.info(f"{action_desc}：底层客户端业务请求超时（code=500100），视为正常并继续后续流程")
            return {"pending": True, "raw": result}
        raise Exception(f"{action_desc}失败: {result.get('msg', '未知错误')}")
    
    def get_tenant_token(self, app_id: str, app_secret: str) -> Dict[str, Any]:
        """
        获取租户令牌
        
        POST /member/login
        
        Args:
            app_id: 租户AppId
            app_secret: 租户AppSecret
        
        Returns:
            包含token和expire的字典
        """
        url = f"{self.server_url}/member/login"
        payload = {
            "appId": app_id,
            "appSecret": app_secret
        }
        
        logger.info(f"开始获取租户令牌 - app_id: {app_id}, url: {url}")
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(), timeout=100)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"获取租户令牌失败: {response.status_code} {response.text}")
            result = response.json()
            
            logger.debug(f"获取租户令牌响应 - app_id: {app_id}, code: {result.get('code')}, msg: {result.get('msg')}")
            
            if result.get('code') == 0:
                data = result.get('data', {})
                token = data.get('token')
                expire_str = data.get('expire')
                
                # 解析过期时间
                expire_time = datetime.strptime(expire_str, '%Y-%m-%d %H:%M:%S')
                expires_in = int((expire_time - datetime.now()).total_seconds())
                
                # 记录token详细信息（安全处理：只记录部分信息）
                token_preview = f"{token[:8]}...{token[-8:]}" if token and len(token) > 16 else "***"
                token_length = len(token) if token else 0
                logger.info(
                    f"成功获取租户令牌 - app_id: {app_id}, "
                    f"token_preview: {token_preview}, "
                    f"token_length: {token_length}, "
                    f"expire: {expire_str}, "
                    f"expires_in: {expires_in}秒 ({expires_in // 3600}小时), "
                    f"expire_time: {expire_time.strftime('%Y-%m-%d %H:%M:%S')}"
                )
                
                # 缓存令牌
                cache = self._get_token_cache(app_id)
                cache.set_token(token, expires_in)
                
                logger.debug(f"租户令牌已缓存 - app_id: {app_id}, expires_in: {expires_in}秒")
                
                return {
                    'token': token,
                    'expire': expire_str,
                    'expires_in': expires_in
                }
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"获取租户令牌失败 - app_id: {app_id}, code: {result.get('code')}, msg: {error_msg}")
                raise Exception(f"获取租户令牌失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取租户令牌网络错误 - app_id: {app_id}, error: {e}, url: {url}")
            raise Exception(f"获取租户令牌失败: {str(e)}")
    
    def refresh_tenant_token(self, app_id: str, token: str) -> Dict[str, Any]:
        """
        刷新租户令牌
        
        POST /member/refreshToken
        
        Args:
            app_id: 租户AppId
            token: 当前令牌
        
        Returns:
            包含token和expire的字典
        """
        url = f"{self.server_url}/member/refreshToken"
        
        # 记录当前token信息（安全处理）
        old_token_preview = f"{token[:8]}...{token[-8:]}" if token and len(token) > 16 else "***"
        logger.info(f"开始刷新租户令牌 - app_id: {app_id}, old_token_preview: {old_token_preview}, url: {url}")
        
        try:
            response = requests.post(url, json={}, headers=self._get_headers(token), timeout=100)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"刷新租户令牌失败: {response.status_code} {response.text}")
            result = response.json()
            
            logger.debug(f"刷新租户令牌响应 - app_id: {app_id}, code: {result.get('code')}, msg: {result.get('msg')}")
            
            if result.get('code') == 0:
                data = result.get('data', {})
                new_token = data.get('token')
                expire_str = data.get('expire')
                
                # 解析过期时间
                expire_time = datetime.strptime(expire_str, '%Y-%m-%d %H:%M:%S')
                expires_in = int((expire_time - datetime.now()).total_seconds())
                
                # 记录新token详细信息（安全处理：只记录部分信息）
                new_token_preview = f"{new_token[:8]}...{new_token[-8:]}" if new_token and len(new_token) > 16 else "***"
                token_length = len(new_token) if new_token else 0
                logger.info(
                    f"成功刷新租户令牌 - app_id: {app_id}, "
                    f"old_token_preview: {old_token_preview}, "
                    f"new_token_preview: {new_token_preview}, "
                    f"token_length: {token_length}, "
                    f"expire: {expire_str}, "
                    f"expires_in: {expires_in}秒 ({expires_in // 3600}小时), "
                    f"expire_time: {expire_time.strftime('%Y-%m-%d %H:%M:%S')}"
                )
                
                # 更新缓存
                cache = self._get_token_cache(app_id)
                cache.set_token(new_token, expires_in)
                
                logger.debug(f"租户令牌已更新缓存 - app_id: {app_id}, expires_in: {expires_in}秒")
                
                return {
                    'token': new_token,
                    'expire': expire_str,
                    'expires_in': expires_in
                }
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"刷新租户令牌失败 - app_id: {app_id}, code: {result.get('code')}, msg: {error_msg}")
                raise Exception(f"刷新租户令牌失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"刷新租户令牌网络错误 - app_id: {app_id}, error: {e}, url: {url}")
            raise Exception(f"刷新租户令牌失败: {str(e)}")
    
    def _get_token_from_license(self, license_code: str) -> str:
        """
        从授权码中获取租户令牌（带缓存）
        
        Args:
            license_code: 授权码
        
        Returns:
            租户令牌
        """
        # 解析授权码
        license_data = parse_license_code(license_code)
        app_id = license_data['app_id']
        app_secret = license_data['app_secret']
        
        # 尝试从缓存获取
        cache = self._get_token_cache(app_id)
        cached_token = cache.get_token()
        if cached_token:
            return cached_token
        
        # 获取新令牌
        token_info = self.get_tenant_token(app_id, app_secret)
        return token_info['token']
    
    def restore_instance(
        self,
        guid: str,
        license_code: str,
        device_name: Optional[str] = None,
        device_type: int = 1,
        log_user_id: Optional[str] = None,
        proxy_url: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        恢复实例（创建或自动登录）
        
        POST /client/restoreClient
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            device_name: 设备名称
            device_type: 设备类型
            log_user_id: 用户ID（可选）
            proxy_url: 代理地址（可选）
        
        Returns:
            API响应结果
        """
        url = f"{self.server_url}/client/restoreClient"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid
        }
        if device_name:
            payload["deviceName"] = device_name
        if device_type:
            payload["deviceType"] = device_type
        if log_user_id:
            payload["logUserId"] = log_user_id
        if proxy_url:
            payload["proxyUrl"] = proxy_url
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"恢复实例失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result
            else:
                raise Exception(f"恢复实例失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"恢复实例网络错误: {e}")
            raise Exception(f"恢复实例失败: {str(e)}")
    
    def stop_instance(self, guid: str, license_code: str) -> Dict[str, Any]:
        """
        停止实例
        
        POST /client/stopClient
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        url = f"{self.server_url}/client/stopClient"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"停止实例失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result
            else:
                raise Exception(f"停止实例失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"停止实例网络错误: {e}")
            raise Exception(f"停止实例失败: {str(e)}")
    
    def get_login_qrcode(
        self,
        guid: str,
        license_code: str,
        use_cache: bool = False,
        proxy_url: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        获取登录二维码
        
        POST /login/getLoginQrcode
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            use_cache: 是否使用缓存数据
            proxy_url: 代理地址（可选）
        
        Returns:
            包含二维码数据的字典
        """
        url = f"{self.server_url}/login/getLoginQrcode"
        
        license_code_preview = f"{license_code[:8]}...{license_code[-8:]}" if license_code and len(license_code) > 16 else (license_code[:16] if license_code else "***")
        logger.info(
            f"开始获取登录二维码 - guid: {guid}, "
            f"use_cache: {use_cache}, "
            f"license_code_preview: {license_code_preview}"
        )
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        token_preview = f"{token[:8]}...{token[-8:]}" if token and len(token) > 16 else "***"
        
        # 先调用恢复实例API启动实例
        logger.info(f"启动实例 - guid: {guid}")
        try:
            restore_result = self.restore_instance(
                guid=guid,
                license_code=license_code,
                proxy_url=proxy_url
            )
            logger.info(f"实例启动成功 - guid: {guid}, result: {restore_result}")
        except Exception as e:
            logger.error(f"实例启动失败 - guid: {guid}, error: {e}")
            raise Exception(f"启动实例失败，无法获取二维码: {str(e)}")
        
        payload = {
            "guid": guid
        }
        if use_cache:
            payload["useCache"] = True
        
        headers = self._get_headers(token)
        
        logger.debug(
            f"发送获取登录二维码请求 - "
            f"url: {url}, "
            f"payload: {payload}, "
            f"headers: {{'Content-Type': '{headers.get('Content-Type')}', 'Authorization': 'Bearer {token_preview}'}}, "
            f"timeout: 30秒"
        )
        
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"获取登录二维码失败: {response.status_code} {response.text}")
            result = response.json()
            
            logger.debug(
                f"获取登录二维码响应 - "
                f"status_code: {response.status_code}, "
                f"code: {result.get('code')}, "
                f"msg: {result.get('msg')}"
            )
            
            if result.get('code') == 0:
                data = result.get('data', {})
                # 记录响应数据的关键信息（不记录完整的二维码数据，可能很大）
                data_keys = list(data.keys()) if isinstance(data, dict) else []
                qrcode_info = {}
                if isinstance(data, dict):
                    # 记录二维码相关的关键字段
                    for key in ['qrcode', 'qrcodeUrl', 'expire', 'expireTime', 'status']:
                        if key in data:
                            value = data[key]
                            if key in ['qrcode', 'qrcodeUrl']:
                                # 二维码内容可能很长，只记录长度或预览
                                if isinstance(value, str):
                                    qrcode_info[key] = f"{value[:50]}..." if len(value) > 50 else value
                                else:
                                    qrcode_info[key] = f"<{type(value).__name__}, length: {len(str(value))}>"
                            else:
                                qrcode_info[key] = value
                
                logger.info(
                    f"成功获取登录二维码 - "
                    f"guid: {guid}, "
                    f"response_keys: {data_keys}, "
                    f"qrcode_info: {qrcode_info}"
                )
                
                return data
            else:
                error_msg = result.get('msg', '未知错误')
                error_code = result.get('code')
                logger.error(
                    f"获取登录二维码失败 - "
                    f"guid: {guid}, "
                    f"code: {error_code}, "
                    f"msg: {error_msg}, "
                    f"response: {result}"
                )
                raise Exception(f"获取二维码失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(
                f"获取登录二维码网络错误 - "
                f"guid: {guid}, "
                f"url: {url}, "
                f"error: {e}, "
                f"error_type: {type(e).__name__}"
            )
            raise Exception(f"获取二维码失败: {str(e)}")
    
    def check_login_qrcode_status(self, guid: str, license_code: str) -> Dict[str, Any]:
        """
        检测二维码状态
        
        POST /login/checkLoginQrCode
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
        
        Returns:
            包含状态信息的字典
        """
        url = f"{self.server_url}/login/checkLoginQrCode"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"检测二维码状态失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result.get('data', {})
            else:
                raise Exception(f"检测二维码状态失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"检测二维码状态网络错误: {e}")
            raise Exception(f"检测二维码状态失败: {str(e)}")
    
    def cancel_proxy(self, guid: str, license_code: str) -> Dict[str, Any]:
        """
        用户取消代理
        
        POST /login/cancelProxy
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        url = f"{self.server_url}/login/cancelProxy"
        token = self._get_token_from_license(license_code)
        payload = {"guid": guid}
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"取消代理失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result
            else:
                raise Exception(f"取消代理失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"取消代理网络错误: {e}")
            raise Exception(f"取消代理失败: {str(e)}")
    
    def verify_login_qrcode(self, guid: str, code: str, license_code: str) -> Dict[str, Any]:
        """
        验证6位验证码
        
        POST /login/verifyLoginQrcode
        
        Args:
            guid: 实例设备ID
            code: 6位验证码
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        url = f"{self.server_url}/login/verifyLoginQrcode"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "code": code
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"验证验证码失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result
            else:
                raise Exception(f"验证验证码失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"验证验证码网络错误: {e}")
            raise Exception(f"验证验证码失败: {str(e)}")
    
    def get_guid_notify_urls(self, guid: str, license_code: str) -> List[str]:
        """
        获取当前 guid 所有回调地址
        
        POST /client/getGuidNotifyUrls
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
        
        Returns:
            回调地址列表，失败或缺失时返回空列表
        """
        api_url = f"{self.server_url}/client/getGuidNotifyUrls"
        token = self._get_token_from_license(license_code)
        payload = {"guid": guid}
        try:
            response = requests.post(api_url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"获取回调列表失败: {response.status_code} {response.text}")
            result = response.json()
            if result.get("code") == 0:
                data = result.get("data") or {}
                return data.get("urls") or []
            return []
        except requests.exceptions.RequestException as e:
            logger.error(f"获取回调列表网络错误: {e}")
            raise Exception(f"获取回调列表失败: {str(e)}")
    
    def del_guid_notify_url(self, guid: str, url: str, license_code: str) -> Dict[str, Any]:
        """
        删除指定回调地址
        
        POST /client/delGuidNotifyUrl
        
        Args:
            guid: 实例设备ID
            url: 要删除的回调地址
            license_code: 授权码
        
        Returns:
            API 返回的 data（含 urls）
        """
        api_url = f"{self.server_url}/client/delGuidNotifyUrl"
        token = self._get_token_from_license(license_code)
        payload = {"guid": guid, "url": url}
        try:
            response = requests.post(api_url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"删除回调地址失败: {response.status_code} {response.text}")
            result = response.json()
            if result.get("code") == 0:
                return result.get("data", {})
            raise Exception(f"删除回调地址失败: {result.get('msg', '未知错误')}")
        except requests.exceptions.RequestException as e:
            logger.error(f"删除回调地址网络错误: {e}")
            raise Exception(f"删除回调地址失败: {str(e)}")
    
    def set_guid_notify_url(self, guid: str, url: str, license_code: str) -> Dict[str, Any]:
        """
        设置回调地址
        
        POST /client/setGuidNotifyUrl
        
        Args:
            guid: 实例设备ID
            url: 回调地址
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        api_url = f"{self.server_url}/client/setGuidNotifyUrl"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "url": url
        }
        
        try:
            response = requests.post(api_url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"设置回调地址失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result.get('data', {})
            else:
                raise Exception(f"设置回调地址失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"设置回调地址网络错误: {e}")
            raise Exception(f"设置回调地址失败: {str(e)}")
    
    def _copy_group_object(self, source_group: WeChatGroup, new_group_id: str) -> WeChatGroup:
        """
        深度复制群组对象，创建一个新的群组对象（不保存到数据库）
        
        Args:
            source_group: 源群组对象
            new_group_id: 新群组的group_id
        
        Returns:
            新的群组对象
        """
        # 使用 SQLAlchemy inspect 获取所有列属性
        mapper = inspect(source_group.__class__)
        
        # 构建新对象的参数字典
        kwargs = {}
        for column in mapper.columns:
            attr_name = column.key
            # 跳过主键（group_id会在后面单独设置）
            if attr_name == 'id':
                continue
            
            value = getattr(source_group, attr_name, None)
            
            # 对于可变的复杂类型（dict, list），进行深度复制
            # 对于 JSON 和 Text 类型的字段，如果值是 dict 或 list，也需要深度复制
            if value is not None:
                if isinstance(value, (dict, list)):
                    kwargs[attr_name] = copy.deepcopy(value)
                else:
                    kwargs[attr_name] = value
            else:
                kwargs[attr_name] = value
        
        # 设置新的 group_id
        kwargs['group_id'] = new_group_id
        
        # 创建新对象
        new_group = source_group.__class__(**kwargs)
        return new_group
    
    def _get_group_config(self, config: WeChatConfig, group_id: str) -> Optional[WeChatGroup]:
        """
        获取群组配置
        
        Args:
            config: 微信配置对象
            group_id: 聊天配置ID（对于私聊，使用sender_id）
        
        Returns:
            群组配置对象（WeChatGroup），如果找不到则返回None
        """
        try:
            config_id = config.id
            # 首先尝试根据config_id和group_id查找群组配置
            group = self.db.query(WeChatGroup).filter(
                WeChatGroup.config_id == config_id,
                WeChatGroup.group_id == group_id,
                WeChatGroup.status == "active"
            ).first()
            
            if group:
                logger.debug(f"找到群组配置: group_id={group_id}, config_id={config_id}")
                return group
            
            # 如果找不到，尝试使用config对应的缺省群配置
            # 缺省群组的group_id应该是当前配置的企业微信ID（wxid）
            logger.info(f"未找到群组配置，尝试使用缺省群配置: group_id={group_id}, config_id={config_id}")
            
            # 使用企业微信ID作为缺省群组的group_id
            wecom_user_id = config.wxid
            if not wecom_user_id:
                logger.warning(f"配置缺少企业微信ID: config_id={config_id}")
                return None
            
            default_group = self.db.query(WeChatGroup).filter(
                WeChatGroup.config_id == config_id,
                WeChatGroup.group_id == wecom_user_id,
                WeChatGroup.status == "active"
            ).first()
            
            if default_group:
                logger.info(f"使用缺省群配置: group_id={wecom_user_id}")
                # 深度复制缺省群组，创建一个新的group对象，并设置group_id为实际的group_id
                new_group = self._copy_group_object(default_group, group_id)
                # 供关键词/FAQ 匹配使用：实际采用的是该默认群组配置
                setattr(new_group, "_keyword_match_group_name", default_group.group_name)
                
                # 尝试从缓存或API获取群名称
                try:
                    # 通过 config.wxid 查找对应的 instance
                    instance = self.db.query(WeComThirdPartyInstance).filter(
                        WeComThirdPartyInstance.wecom_user_id == wecom_user_id,
                        WeComThirdPartyInstance.status == 2  # 已登录成功
                    ).first()
                    
                    if instance and instance.guid and instance.license_code:
                        guid = instance.guid
                        license_code = instance.license_code
                        
                        # 优先从缓存获取群详情
                        room_detail = self.get_room_by_id_from_cache(guid, group_id)
                        
                        # 如果缓存未命中，调用API获取
                        if not room_detail:
                            try:
                                logger.debug(f"缓存未命中，调用API获取群详情: guid={guid}, room_id={group_id}")
                                api_result = self.batch_get_room_detail(guid, [group_id], license_code)
                                room_list = api_result.get('roomList', []) if isinstance(api_result, dict) else []
                                
                                if room_list and len(room_list) > 0:
                                    room_detail = room_list[0]
                                    
                                    # 更新缓存
                                    try:
                                        with self._contact_cache_lock:
                                            if guid not in self._contact_cache:
                                                self._contact_cache[guid] = {}
                                            if 'rooms' not in self._contact_cache[guid]:
                                                self._contact_cache[guid]['rooms'] = {
                                                    'rooms': {},
                                                    'expires_at': datetime.now() + timedelta(hours=1)
                                                }
                                            
                                            # 将 room_detail 添加到缓存
                                            rooms_dict = self._contact_cache[guid]['rooms'].get('rooms', {})
                                            group_id_str = str(group_id)  # 统一转换为字符串
                                            if isinstance(rooms_dict, dict):
                                                rooms_dict[group_id_str] = room_detail
                                            elif isinstance(rooms_dict, list):
                                                # 如果已经是列表，转换为字典
                                                rooms_dict_new = {}
                                                for room in rooms_dict:
                                                    room_id_key = room.get('roomId')
                                                    if room_id_key:
                                                        rooms_dict_new[str(room_id_key)] = room
                                                rooms_dict_new[group_id_str] = room_detail
                                                self._contact_cache[guid]['rooms']['rooms'] = rooms_dict_new
                                            
                                            # 更新过期时间
                                            self._contact_cache[guid]['rooms']['expires_at'] = datetime.now() + timedelta(hours=1)
                                            logger.debug(f"群组详情已更新到缓存: guid={guid}, room_id={group_id}")
                                    except Exception as cache_error:
                                        logger.warning(f"更新群组缓存失败: guid={guid}, room_id={group_id}, error={cache_error}")
                                    
                            except Exception as api_error:
                                logger.warning(f"调用API获取群详情失败: guid={guid}, room_id={group_id}, error={api_error}")
                        
                        # 从群详情中提取 roomName
                        if room_detail:
                            room_name = room_detail.get('roomName')
                            if room_name:
                                new_group.group_name = room_name
                                logger.info(f"从缓存/API获取群名称成功: guid={guid}, room_id={group_id}, room_name={room_name}")
                            else:
                                # 如果API返回的数据中没有roomName，使用group_id作为群名
                                new_group.group_name = group_id
                                logger.warning(f"群详情中未找到roomName，使用group_id作为群名: guid={guid}, room_id={group_id}")
                        else:
                            # 如果无法获取群详情，使用group_id作为群名
                            new_group.group_name = group_id
                            logger.warning(f"无法获取群详情，使用group_id作为群名: guid={guid}, room_id={group_id}")
                    else:
                        # 如果无法获取instance或缺少必要信息，使用group_id作为群名
                        new_group.group_name = group_id
                        logger.warning(f"无法获取instance信息，使用group_id作为群名: config_id={config_id}, group_id={group_id}")
                        
                except Exception as e:
                    # 如果获取群名称过程中出现任何错误，使用group_id作为群名，不影响主流程
                    new_group.group_name = group_id
                    logger.warning(f"获取群名称失败，使用group_id作为群名: group_id={group_id}, error={e}")
                
                return new_group
            
            logger.warning(f"未找到群组配置和缺省群配置: group_id={group_id}, config_id={config_id}")
            return None
            
        except Exception as e:
            logger.error(f"获取群组配置失败: {e}", exc_info=True)
            return None
    
    def _get_group_by_to_id(self, guid: str, to_id: str) -> Optional[WeChatGroup]:
        """
        根据guid和to_id获取群组配置
        
        Args:
            guid: 实例设备ID
            to_id: 接收者ID（聊天配置ID或用户ID）
        
        Returns:
            群组配置对象（WeChatGroup），如果找不到则返回None
        """
        try:
            # 根据guid获取实例
            instance = self.instance_repo.get_by_guid(guid)
            if not instance:
                logger.debug(f"未找到实例: guid={guid}")
                return None
            
            # 获取或创建微信配置
            config = self.get_or_create_config(instance)
            if not config:
                logger.debug(f"未找到或创建配置: guid={guid}")
                return None
            
            # 使用 _get_group_config 方法获取群组配置
            return self._get_group_config(config, to_id)
            
        except Exception as e:
            logger.error(f"获取群组配置失败: {e}", exc_info=True)
            return None
    
    def get_or_create_config(self, instance) -> Optional[WeChatConfig]:
        """获取或创建微信配置"""
        try:
            # 查找配置
            config = self.db.query(WeChatConfig).filter(
                WeChatConfig.wxid == instance.wecom_user_id,
                WeChatConfig.account_type == 'official'
            ).first()
            
            if config:
                # 更新连接状态
                config.connection_status = 'connected'
                self.db.commit()
                return config
            
            # 创建新配置
            user_info = instance.wecom_user_info or {}
            nickname = user_info.get('nickname', '')
            config_name = f"{nickname}的企业微信配置" if nickname else f"企业微信配置-{instance.guid}"
            
            config = WeChatConfig(
                name=config_name,
                account_type='official',
                wxid=instance.wecom_user_id or instance.guid,
                nickname=nickname,
                avatar=user_info.get('avatarUrl', ''),
                status='active',
                connection_status='connected'
            )
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
            
            logger.info(f"创建微信配置: {config.name} (ID: {config.id})")
            return config
            
        except Exception as e:
            logger.error(f"获取或创建配置失败: {e}", exc_info=True)
            self.db.rollback()
            return None
    
    def _save_sent_message(
        self,
        guid: str,
        to_id: str,
        message_type: str,
        content: str,
        extra_data: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        保存发送的消息到数据库
        
        Args:
            guid: 实例设备ID
            to_id: 接收者ID
            message_type: 消息类型（text/hypertext/image/video/file/location/card）
            content: 消息内容
            extra_data: 额外数据（文件信息等）
        """
        try:
            # 获取实例和配置信息
            instance = self.instance_repo.get_by_guid(guid)
            if not instance:
                logger.debug(f"未找到实例，跳过消息保存: guid={guid}")
                return
            
            config = self.get_or_create_config(instance)
            if not config:
                logger.debug(f"未找到或创建配置，跳过消息保存: guid={guid}")
                return
            
            # 获取群组配置
            group = self._get_group_config(config, to_id)
            if not group:
                logger.debug(f"未找到群组配置，跳过消息保存: guid={guid}, to_id={to_id}")
                return
            
            # 检查是否启用消息保存
            if not group.message_save_enabled:
                logger.debug(f"群组消息保存已禁用，跳过保存: group_id={group.group_id}")
                return
            
            # 获取发送者信息
            sender_id = instance.wecom_user_id or config.wxid or guid
            user_info = instance.wecom_user_info or {}
            sender_name = user_info.get('nickname', '') or config.nickname or '系统'
            
            # 判断聊天类型：如果找到了群组配置，则认为是群聊
            # 如果找不到群组配置，我们不会保存消息，所以这里总是群聊
            chat_type = ChatType.GROUP
            
            # 构建消息类型枚举
            message_type_map = {
                "text": MessageType.TEXT,
                "hypertext": MessageType.TEXT,  # 混合文本也使用TEXT类型
                "image": MessageType.IMAGE,
                "video": MessageType.VIDEO,
                "file": MessageType.FILE,
                "location": MessageType.LOCATION,
                "card": MessageType.CARD,
            }
            msg_type = message_type_map.get(message_type, MessageType.TEXT)
            
            # 构建MessageCreate对象
            message_data = MessageCreate(
                content=content,
                message_type=msg_type,
                chat_id=to_id,
                chat_name=group.group_name if hasattr(group, 'group_name') else to_id,
                chat_type=chat_type,
                sender_id=sender_id,
                sender_name=sender_name,
                timestamp=utc_now(),
                direction=MessageDirection.OUTGOING,
                config_id=config.id,
                extra_data=extra_data or {}
            )
            
            # 调用消息保存服务
            message_save_service.save_message(group, message_data)
            logger.debug(f"消息已保存: guid={guid}, to_id={to_id}, message_type={message_type}")
            
        except Exception as e:
            # 消息保存失败不应影响消息发送流程
            logger.error(f"保存发送的消息失败: {e}", exc_info=True)
    
    def send_text_message(self, guid: str, content: str, to_id: str, license_code: str) -> Dict[str, Any]:
        """
        发送文本消息
        
        POST /msg/sendText
        
        Args:
            guid: 实例设备ID
            content: 消息内容
            to_id: 接收者ID
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/msg/sendText"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "content": content,
                "toId": to_id
            }
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送消息失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "发送消息")
                # 发送成功或可接受超时均保存消息
                try:
                    self._save_sent_message(guid, to_id, "text", content)
                except Exception as e:
                    logger.warning(f"保存文本消息失败，但不影响发送: {e}")
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"发送消息网络错误: {e}")
                raise Exception(f"发送消息失败: {str(e)}")
        
        return self._serialized_send_call(guid, _execute, "wecom.send_text_message")
    
    def voice_to_text_apply(self, guid: str, msg_server_id: int, license_code: str) -> str:
        """
        语音转文字任务申请 — POST /msg/voiceToTextApply
        
        Returns:
            voiceId 字符串
        """
        def _execute():
            url = f"{self.server_url}/msg/voiceToTextApply"
            token = self._get_token_from_license(license_code)
            payload = {"guid": guid, "msgServerId": int(msg_server_id)}
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=60)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"语音转文字申请失败: {response.status_code} {response.text}")
                result = response.json()
                data = self._handle_result_with_timeout_ok(result, "语音转文字申请")
                voice_id = data.get("voiceId") if isinstance(data, dict) else None
                if not voice_id:
                    raise Exception("语音转文字申请未返回 voiceId")
                return str(voice_id)
            except requests.exceptions.RequestException as e:
                logger.error(f"语音转文字申请网络错误: {e}")
                raise Exception(f"语音转文字申请失败: {str(e)}")
        
        return self._serialized_call(guid, _execute)
    
    def voice_to_text_query(
        self,
        guid: str,
        msg_server_id: int,
        voice_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        语音转文字任务查询 — POST /msg/voiceToTextQuery
        
        不在 _serialized_call 中执行，以便轮询间隔可短于其它接口节流。
        """
        url = f"{self.server_url}/msg/voiceToTextQuery"
        token = self._get_token_from_license(license_code)
        payload = {
            "guid": guid,
            "msgServerId": int(msg_server_id),
            "voiceId": str(voice_id),
        }
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=60)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"语音转文字查询失败: {response.status_code} {response.text}")
            result = response.json()
            data = self._handle_result_with_timeout_ok(result, "语音转文字查询")
            if isinstance(data, dict) and data.get("pending"):
                return {"text": "", "isEnd": False}
            if not isinstance(data, dict):
                return {"text": "", "isEnd": False}
            return {
                "text": (data.get("text") or "") if isinstance(data.get("text"), str) else "",
                "isEnd": bool(data.get("isEnd", False)),
            }
        except requests.exceptions.RequestException as e:
            logger.error(f"语音转文字查询网络错误: {e}")
            raise Exception(f"语音转文字查询失败: {str(e)}")
    
    def voice_to_text_wait(
        self,
        guid: str,
        msg_server_id: int,
        license_code: str,
        poll_interval_seconds: Optional[float] = None,
        max_wait_seconds: Optional[float] = None,
    ) -> Optional[str]:
        """
        先申请任务再轮询，直到 isEnd 或超时。返回最终文案（strip 后非空），失败或超时返回 None。
        """
        if not msg_server_id:
            logger.warning("voice_to_text_wait: msg_server_id 无效，跳过")
            return None
        poll_iv = poll_interval_seconds
        if poll_iv is None:
            try:
                poll_iv = float(self.config_manager.get_config("wecom_third_party.voice_stt_poll_interval_seconds", 0.4))
            except (TypeError, ValueError):
                poll_iv = 0.4
        max_wait = max_wait_seconds
        if max_wait is None:
            try:
                max_wait = float(self.config_manager.get_config("wecom_third_party.voice_stt_max_wait_seconds", 60))
            except (TypeError, ValueError):
                max_wait = 60.0
        try:
            vid = self.voice_to_text_apply(guid, msg_server_id, license_code)
        except Exception as e:
            logger.error(f"voice_to_text_apply 失败: {e}", exc_info=True)
            return None
        deadline = time.time() + max_wait
        last_text = ""
        while time.time() < deadline:
            try:
                q = self.voice_to_text_query(guid, msg_server_id, vid, license_code)
                chunk = (q.get("text") or "").strip()
                if chunk:
                    last_text = chunk
                if q.get("isEnd"):
                    return last_text if last_text else None
            except Exception as e:
                logger.warning(f"voice_to_text_query 失败: {e}")
                return None
            time.sleep(max(0.05, float(poll_iv)))
        logger.warning(
            f"voice_to_text_wait 超时 guid={guid} msg_server_id={msg_server_id} "
            f"max_wait={max_wait}s"
        )
        return None
    
    def send_link_message(
        self,
        guid: str,
        title: str,
        icon_url: str,
        link_url: str,
        desc: str,
        to_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        发送链接消息（富文本卡片）

        POST /msg/sendLink
        """
        def _execute():
            url = f"{self.server_url}/msg/sendLink"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "title": title,
                "iconUrl": icon_url,
                "linkUrl": link_url,
                "desc": desc,
                "toId": to_id,
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送链接消息失败: {response.status_code} {response.text}")
                result = response.json()
                data = self._handle_result_with_timeout_ok(result, "发送链接消息")
                try:
                    self._save_sent_message(
                        guid,
                        to_id,
                        "link",
                        f"[链接] {title}",
                        {"title": title, "icon_url": icon_url, "link_url": link_url, "desc": desc},
                    )
                except Exception as e:
                    logger.warning(f"保存链接消息失败，但不影响发送: {e}")
                return data
            except requests.exceptions.RequestException as e:
                logger.error(f"发送链接消息网络错误: {e}")
                raise Exception(f"发送链接消息失败: {str(e)}")

        return self._serialized_send_call(guid, _execute, "wecom.send_link_message")

    def send_location_message(
        self,
        guid: str,
        title: str,
        address: str,
        latitude: float,
        longitude: float,
        to_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        发送定位消息

        POST /msg/sendLocation
        """
        def _execute():
            url = f"{self.server_url}/msg/sendLocation"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "title": title,
                "address": address,
                "latitude": float(latitude),
                "longitude": float(longitude),
                "toId": to_id,
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送定位消息失败: {response.status_code} {response.text}")
                result = response.json()
                data = self._handle_result_with_timeout_ok(result, "发送定位消息")
                try:
                    from utils.wecom_location_message import format_wecom_location_content
                    location_content = format_wecom_location_content(
                        latitude=float(latitude),
                        longitude=float(longitude),
                        title=title or "",
                        address=address or "",
                    )
                    self._save_sent_message(
                        guid,
                        to_id,
                        "location",
                        location_content,
                        {
                            "title": title,
                            "address": address,
                            "latitude": float(latitude),
                            "longitude": float(longitude),
                        },
                    )
                except Exception as e:
                    logger.warning(f"保存定位消息失败，但不影响发送: {e}")
                return data
            except requests.exceptions.RequestException as e:
                logger.error(f"发送定位消息网络错误: {e}")
                raise Exception(f"发送定位消息失败: {str(e)}")

        return self._serialized_send_call(guid, _execute, "wecom.send_location_message")

    def send_personal_card_message(
        self,
        guid: str,
        shared_id: str,
        to_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        发送名片消息

        POST /msg/sendPersonalCard
        """
        def _execute():
            url = f"{self.server_url}/msg/sendPersonalCard"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "sharedId": shared_id,
                "toId": to_id,
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送名片消息失败: {response.status_code} {response.text}")
                result = response.json()
                data = self._handle_result_with_timeout_ok(result, "发送名片消息")
                try:
                    self._save_sent_message(
                        guid,
                        to_id,
                        "card",
                        f"[名片] {shared_id}",
                        {"shared_id": shared_id},
                    )
                except Exception as e:
                    logger.warning(f"保存名片消息失败，但不影响发送: {e}")
                return data
            except requests.exceptions.RequestException as e:
                logger.error(f"发送名片消息网络错误: {e}")
                raise Exception(f"发送名片消息失败: {str(e)}")

        return self._serialized_send_call(guid, _execute, "wecom.send_personal_card_message")

    def send_hyper_text_message(
        self,
        guid: str,
        content: List[Dict[str, Any]],
        to_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        发送混合文本消息
        
        POST /msg/sendHyperText
        
        Args:
            guid: 实例设备ID
            content: 消息内容数组，每个元素包含:
                - subtype: 0=普通文本, 1=@人的userId(0表示@所有人), 2=系统表情
                - text: 文本内容
            to_id: 接收者ID
            license_code: 授权码
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/msg/sendHyperText"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "content": content,
                "toId": to_id
            }
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送混合文本消息失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "发送混合文本消息")
                # 将混合文本内容转换为可读的文本格式并保存
                text_content = ""
                for item in content:
                    if isinstance(item, dict):
                        subtype = item.get('subtype', 0)
                        text = item.get('text', '')
                        if subtype == 0:
                            text_content += text
                        elif subtype == 1:
                            user_id = text
                            text_content += "@所有人 " if user_id == "0" else f"@{user_id} "
                        elif subtype == 2:
                            text_content += f"[表情:{text}]"
                try:
                    self._save_sent_message(
                        guid, to_id, "hypertext", text_content or "[混合文本消息]",
                        {"hypertext_content": content}
                    )
                except Exception as e:
                    logger.warning(f"保存混合文本消息失败，但不影响发送: {e}")
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"发送混合文本消息网络错误: {e}")
                raise Exception(f"发送混合文本消息失败: {str(e)}")
        
        return self._serialized_send_call(guid, _execute, "wecom.send_hyper_text_message")
    
    def send_image_message(
        self,
        guid: str,
        file_id: str,
        file_md5: str,
        file_size: int,
        filename: str,
        to_id: str,
        license_code: str,
        file_aes_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        发送图片消息
        
        POST /msg/sendImage
        
        Args:
            guid: 实例设备ID
            file_id: 文件ID
            file_md5: 文件MD5值
            file_size: 文件大小
            filename: 文件名称
            to_id: 接收者ID
            license_code: 授权码
            file_aes_key: 文件AES密钥（可选）
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/msg/sendImage"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "fileId": file_id,
                "fileMd5": file_md5,
                "fileSize": file_size,
                "filename": filename,
                "toId": to_id
            }
            
            if file_aes_key:
                payload["fileAesKey"] = file_aes_key
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送图片消息失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "发送图片消息")
                # 保存消息到数据库
                try:
                    self._save_sent_message(
                        guid, to_id, "image", f"[图片] {filename}",
                        {
                            "file_id": file_id,
                            "file_md5": file_md5,
                            "file_size": file_size,
                            "filename": filename,
                            "file_aes_key": file_aes_key
                        }
                    )
                except Exception as e:
                    logger.warning(f"保存图片消息失败，但不影响发送: {e}")
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"发送图片消息网络错误: {e}")
                raise Exception(f"发送图片消息失败: {str(e)}")
        
        return self._serialized_send_call(guid, _execute, "wecom.send_image_message")
    
    def send_image_message_by_file_name(
        self,
        guid: str,
        filename_or_path: str,
        to_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        根据文件名或路径发送图片消息：先上传 CDN 再发送。
        仅需传入文件名或路径，内部完成路径解析、上传与发送。
        
        Args:
            guid: 实例设备ID
            filename_or_path: 文件名或本地文件路径（相对路径会基于 uploads 目录解析）
            to_id: 接收者ID
            license_code: 授权码
        
        Returns:
            与 send_image_message 一致的 API 响应结果
        """
        file_path = filename_or_path.strip().replace("\\", os.sep)
        if not file_path:
            raise ValueError("图片消息缺少文件路径")
        if not os.path.isabs(file_path) and not os.path.exists(file_path):
            file_path = os.path.basename(file_path)
        upload_result = self.upload_file_to_cdn(
            guid=guid,
            file_path=file_path,
            file_type=1,
            license_code=license_code
        )
        file_id = upload_result.get("fileId", "")
        file_md5 = upload_result.get("fileMd5", "")
        file_size = upload_result.get("fileSize", 0)
        filename = upload_result.get("filename", os.path.basename(file_path))
        file_aes_key = upload_result.get("fileAesKey")
        if not file_id or not file_md5:
            raise ValueError("图片上传后缺少必要参数")
        return self.send_image_message(
            guid=guid,
            file_id=file_id,
            file_md5=file_md5,
            file_size=file_size,
            filename=filename,
            to_id=to_id,
            license_code=license_code,
            file_aes_key=file_aes_key
        )
    
    def send_video_message(
        self,
        guid: str,
        file_id: str,
        file_md5: str,
        file_size: int,
        filename: str,
        cover_image_size: int,
        duration: int,
        to_id: str,
        license_code: str,
        file_aes_key: Optional[str] = None,
        preview_img_url: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        发送视频消息
        
        POST /msg/sendVideo
        
        Args:
            guid: 实例设备ID
            file_id: 文件ID（大视频发送时，需要传fileConvertId）
            file_md5: 文件MD5值
            file_size: 文件大小
            filename: 文件名称
            cover_image_size: 封面图大小
            duration: 视频时长
            to_id: 接收者ID
            license_code: 授权码
            file_aes_key: 文件AES密钥（fileId包含*字符时非必须，为空即可）
            preview_img_url: 预览图URL（fileId包含*字符时上送，否则为空即可）
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/msg/sendVideo"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "fileId": file_id,
                "fileMd5": file_md5,
                "fileSize": file_size,
                "filename": filename,
                "coverImageSize": cover_image_size,
                "duration": duration,
                "toId": to_id
            }
            
            if file_aes_key:
                payload["fileAesKey"] = file_aes_key
            if preview_img_url:
                payload["previewImgUrl"] = preview_img_url
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送视频消息失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "发送视频消息")
                # 保存消息到数据库
                try:
                    self._save_sent_message(
                        guid, to_id, "video", f"[视频] {filename}",
                        {
                            "file_id": file_id,
                            "file_md5": file_md5,
                            "file_size": file_size,
                            "filename": filename,
                            "cover_image_size": cover_image_size,
                            "duration": duration,
                            "file_aes_key": file_aes_key,
                            "preview_img_url": preview_img_url
                        }
                    )
                except Exception as e:
                    logger.warning(f"保存视频消息失败，但不影响发送: {e}")
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"发送视频消息网络错误: {e}")
                raise Exception(f"发送视频消息失败: {str(e)}")
        
        return self._serialized_send_call(guid, _execute, "wecom.send_video_message")
    
    def send_file_message(
        self,
        guid: str,
        file_id: str,
        file_size: int,
        file_md5: str,
        filename: str,
        to_id: str,
        license_code: str,
        file_aes_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        发送文件消息
        
        POST /msg/sendFile
        
        Args:
            guid: 实例设备ID
            file_id: 文件ID（大文件时，需要送fileConvertId）
            file_size: 文件大小
            file_md5: 文件MD5值
            filename: 文件名称
            to_id: 接收者ID
            license_code: 授权码
            file_aes_key: 文件AES密钥（大文件时，可为空；否则必填）
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/msg/sendFile"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "fileId": file_id,
                "fileSize": file_size,
                "fileMd5": file_md5,
                "filename": filename,
                "toId": to_id
            }
            
            if file_aes_key:
                payload["fileAesKey"] = file_aes_key
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送文件消息失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "发送文件消息")
                # 保存消息到数据库
                try:
                    self._save_sent_message(
                        guid, to_id, "file", f"[文件] {filename}",
                        {
                            "file_id": file_id,
                            "file_md5": file_md5,
                            "file_size": file_size,
                            "filename": filename,
                            "file_aes_key": file_aes_key
                        }
                    )
                except Exception as e:
                    logger.warning(f"保存文件消息失败，但不影响发送: {e}")
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"发送文件消息网络错误: {e}")
                raise Exception(f"发送文件消息失败: {str(e)}")
        
        return self._serialized_send_call(guid, _execute, "wecom.send_file_message")
    
    def send_file_message_by_file_name(
        self,
        guid: str,
        filename_or_path: str,
        to_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        根据文件名或路径发送文件消息：先上传 CDN 再发送。
        
        Args:
            guid: 实例设备ID
            filename_or_path: 文件名或本地文件路径（相对路径会基于 uploads 目录解析）
            to_id: 接收者ID
            license_code: 授权码
        
        Returns:
            与 send_file_message 一致的 API 响应结果
        """
        file_path = filename_or_path.strip().replace("\\", os.sep)
        if not file_path:
            raise ValueError("文件消息缺少文件路径")
        if not os.path.isabs(file_path) and not os.path.exists(file_path):
            file_path = os.path.basename(file_path)
        upload_result = self.upload_file_to_cdn(
            guid=guid,
            file_path=file_path,
            file_type=5,
            license_code=license_code
        )
        file_id = upload_result.get("fileId", "")
        file_md5 = upload_result.get("fileMd5", "")
        file_size = upload_result.get("fileSize", 0)
        filename = upload_result.get("filename", os.path.basename(file_path))
        file_aes_key = upload_result.get("fileAesKey")
        if not file_id or not file_md5:
            raise ValueError("文件上传后缺少必要参数")
        return self.send_file_message(
            guid=guid,
            file_id=file_id,
            file_size=file_size,
            file_md5=file_md5,
            filename=filename,
            to_id=to_id,
            license_code=license_code,
            file_aes_key=file_aes_key
        )
    
    def send_video_message_by_file_name(
        self,
        guid: str,
        filename_or_path: str,
        to_id: str,
        license_code: str,
        cover_image_size: int = 0,
        duration: int = 0
    ) -> Dict[str, Any]:
        """
        根据文件名或路径发送视频消息：先上传 CDN 再发送。
        
        Args:
            guid: 实例设备ID
            filename_or_path: 文件名或本地文件路径（相对路径会基于 uploads 目录解析）
            to_id: 接收者ID
            license_code: 授权码
            cover_image_size: 封面图大小（CDN 不返回时传 0）
            duration: 视频时长（CDN 不返回时传 0）
        
        Returns:
            与 send_video_message 一致的 API 响应结果
        """
        file_path = filename_or_path.strip().replace("\\", os.sep)
        if not file_path:
            raise ValueError("视频消息缺少文件路径")
        if not os.path.isabs(file_path) and not os.path.exists(file_path):
            file_path = os.path.basename(file_path)
        upload_result = self.upload_file_to_cdn(
            guid=guid,
            file_path=file_path,
            file_type=4,
            license_code=license_code
        )
        file_id = upload_result.get("fileId", "")
        file_md5 = upload_result.get("fileMd5", "")
        file_size = upload_result.get("fileSize", 0)
        filename = upload_result.get("filename", os.path.basename(file_path))
        file_aes_key = upload_result.get("fileAesKey")
        if not file_id or not file_md5:
            raise ValueError("视频上传后缺少必要参数")
        return self.send_video_message(
            guid=guid,
            file_id=file_id,
            file_md5=file_md5,
            file_size=file_size,
            filename=filename,
            cover_image_size=cover_image_size,
            duration=duration,
            to_id=to_id,
            license_code=license_code,
            file_aes_key=file_aes_key
        )

    def send_voice_message(
        self,
        guid: str,
        file_id: str,
        file_aes_key: str,
        file_size: int,
        voice_time: int,
        to_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        发送语音消息（AMR 格式）

        POST /msg/sendVoice
        """
        def _execute():
            url = f"{self.server_url}/msg/sendVoice"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "fileId": file_id,
                "fileAesKey": file_aes_key,
                "fileSize": file_size,
                "voiceTime": voice_time,
                "toId": to_id,
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"发送语音消息失败: {response.status_code} {response.text}")
                result = response.json()
                data = self._handle_result_with_timeout_ok(result, "发送语音消息")
                try:
                    self._save_sent_message(
                        guid,
                        to_id,
                        "voice",
                        f"[语音] {voice_time}s",
                        {
                            "file_id": file_id,
                            "file_aes_key": file_aes_key,
                            "file_size": file_size,
                            "voice_time": voice_time,
                        },
                    )
                except Exception as e:
                    logger.warning(f"保存语音消息失败，但不影响发送: {e}")
                return data
            except requests.exceptions.RequestException as e:
                logger.error(f"发送语音消息网络错误: {e}")
                raise Exception(f"发送语音消息失败: {str(e)}")

        return self._serialized_send_call(guid, _execute, "wecom.send_voice_message")

    def send_voice_message_by_file_name(
        self,
        guid: str,
        filename_or_path: str,
        voice_time: int,
        to_id: str,
        license_code: str,
    ) -> Dict[str, Any]:
        """
        根据文件名或路径发送语音消息：先上传 CDN 再发送。

        Args:
            guid: 实例设备ID
            filename_or_path: AMR 文件名或本地文件路径
            voice_time: 语音时长（秒）
            to_id: 接收者ID
            license_code: 授权码
        """
        file_path = filename_or_path.strip().replace("\\", os.sep)
        if not file_path:
            raise ValueError("语音消息缺少文件路径")
        if not os.path.isabs(file_path) and not os.path.exists(file_path):
            file_path = os.path.basename(file_path)
        upload_result = self.upload_file_to_cdn(
            guid=guid,
            file_path=file_path,
            file_type=5,
            license_code=license_code,
        )
        file_id = upload_result.get("fileId", "")
        file_aes_key = upload_result.get("fileAesKey", "")
        file_size = upload_result.get("fileSize", 0)
        if not file_id or not file_aes_key:
            raise ValueError("语音上传后缺少必要参数")
        return self.send_voice_message(
            guid=guid,
            file_id=file_id,
            file_aes_key=file_aes_key,
            file_size=file_size,
            voice_time=voice_time,
            to_id=to_id,
            license_code=license_code,
        )
    
    def upload_file_to_cdn(
        self,
        guid: str,
        file_path: str,
        file_type: int,
        license_code: str
    ) -> Dict[str, Any]:
        """
        上传文件到企业微信CDN

        POST /cloud/cdnBigUpload
        
        Args:
            guid: 实例设备ID
            file_path: 本地文件路径
            file_type: 文件类型（1: jpg图片, 4: mp4视频, 5: 文件）
            license_code: 授权码
        
        Returns:
            包含 fileId, fileMd5, fileAesKey, fileSize, filename 等的字典
        
        Raises:
            FileNotFoundError: 文件不存在
            Exception: 上传失败
        """
        # 处理相对路径：相对路径基于 uploads 目录
        if not os.path.exists(file_path) and not os.path.isabs(file_path):
            file_path = os.path.join("uploads", file_path)
        # 检查文件是否存在
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        
        if not os.path.isfile(file_path):
            raise ValueError(f"路径不是文件: {file_path}")
        
        url = f"{self.server_url}/cloud/cdnBigUpload"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        # 获取文件名
        filename = os.path.basename(file_path)
        
        # 准备multipart/form-data请求
        # 使用files参数，requests会自动设置Content-Type为multipart/form-data
        try:
            with open(file_path, 'rb') as f:
                files = {
                    'file': (filename, f, self._get_file_content_type(file_type))
                }
                data = {
                    'guid': guid,
                    'fileType': file_type
                }
                
                # 构建请求头（不包含Content-Type，让requests自动设置）
                headers = {}
                if token:
                    headers['Authorization'] = f'Bearer {token}'
                
                logger.info(f"开始上传文件到CDN: guid={guid}, file_path={file_path}, file_type={file_type}, filename={filename}")
                
                response = requests.post(url, files=files, data=data, headers=headers, timeout=1800)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"文件上传失败: {response.status_code} {response.text}")
                result = response.json()
                
                data_result = self._handle_result_with_timeout_ok(result, "文件上传")
                if data_result.get("pending"):
                    logger.info(f"文件上传请求已受理但底层超时: guid={guid}, filename={filename}")
                else:
                    logger.info(f"文件上传成功: guid={guid}, fileId={data_result.get('fileId')}, filename={filename}")
                return data_result
                    
        except FileNotFoundError:
            raise
        except requests.exceptions.RequestException as e:
            logger.error(f"文件上传网络错误: guid={guid}, file_path={file_path}, error={e}")
            raise Exception(f"文件上传失败: {str(e)}")
        except Exception as e:
            logger.error(f"文件上传失败: guid={guid}, file_path={file_path}, error={e}", exc_info=True)
            raise
    
    def _get_file_content_type(self, file_type: int) -> Optional[str]:
        """
        根据文件类型返回Content-Type
        
        Args:
            file_type: 文件类型（1: jpg图片, 4: mp4视频, 5: 文件）
        
        Returns:
            Content-Type字符串，如果无法确定则返回None
        """
        content_type_map = {
            1: 'image/jpeg',  # jpg图片
            4: 'video/mp4',   # mp4视频
            5: 'application/octet-stream'  # 文件
        }
        return content_type_map.get(file_type)

    def wx_work_download_async(
        self,
        guid: str,
        license_code: str,
        file_id: str,
        file_aeskey: str,
        file_size: int,
        file_type: int,
    ) -> Tuple[Optional[bytes], Optional[str]]:
        """
        企微文件异步下载。POST /cloud/wxWorkDownloadAsync。
        若响应含 data.cloudUrl 则立即 GET 下载并返回 (content, None)；
        若仅含 data.requestId 则返回 (None, request_id)，由 cmd=20000 回调里再根据 cloudUrl 下载。
        fileType: 1=大图, 2=小图, 3=视频/图片缩略图, 4=视频, 5=文件/语音
        """
        url = f"{self.server_url}/cloud/wxWorkDownloadAsync"
        token = self._get_token_from_license(license_code)
        payload = {
            "guid": guid,
            "fileAeskey": file_aeskey,
            "fileId": file_id,
            "fileSize": file_size,
            "fileType": file_type,
        }
        logger.info(f"[企微下载] POST {url} - guid={guid}, fileType={file_type}, fileSize={file_size}")
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=60)
            logger.debug(f"[企微下载] 响应 status={response.status_code}, body 前200字符={response.text[:200] if response.text else ''}")
            if response.status_code != 200:
                logger.warning(f"[企微下载] 请求失败: status={response.status_code}, guid={guid}")
                return (None, None)
            result = response.json()
            if result.get("code") != 0:
                logger.warning(f"[企微下载] 业务失败: code={result.get('code')}, msg={result.get('msg')}, guid={guid}")
                return (None, None)
            data = result.get("data") or {}
            cloud_url = data.get("cloudUrl")
            request_id = data.get("requestId")
            if request_id is not None:
                request_id = str(request_id)
            if cloud_url:
                logger.info(f"[企微下载] 响应含 cloudUrl，开始 GET 下载 - guid={guid}")
                r = requests.get(cloud_url, timeout=60)
                r.raise_for_status()
                logger.info(f"[企微下载] GET 成功 - guid={guid}, content_length={len(r.content)}")
                return (r.content, None)
            if request_id:
                logger.info(f"[企微下载] 响应仅含 requestId(异步)，等待 cmd=20000 回调 - guid={guid}, requestId={request_id[:16]}...")
                return (None, request_id)
            logger.warning(f"[企微下载] 响应 data 无 cloudUrl 也无 requestId - guid={guid}, data_keys={list(data.keys())}")
            return (None, None)
        except Exception as e:
            logger.error(f"[企微下载] 异常: guid={guid}, error={e}", exc_info=True)
            return (None, None)

    def wx_download_async(
        self,
        guid: str,
        license_code: str,
        file_url: str,
        file_authkey: str,
        file_aeskey: str,
        file_size: int,
        file_type: int,
    ) -> Tuple[Optional[bytes], Optional[str]]:
        """
        个微文件异步下载。POST /cloud/wxDownloadAsync。
        若响应含 data.cloudUrl 则立即 GET 下载并返回 (content, None)；
        若仅含 data.requestId 则返回 (None, request_id)，由 cmd=20000 回调里再根据 cloudUrl 下载。
        fileType: 1=大图, 2=小图, 3=缩略图, 4=视频, 5=文件/语音
        """
        url = f"{self.server_url}/cloud/wxDownloadAsync"
        token = self._get_token_from_license(license_code)
        payload = {
            "guid": guid,
            "fileAeskey": file_aeskey,
            "fileAuthkey": file_authkey,
            "fileSize": file_size,
            "fileType": file_type,
            "fileUrl": file_url,
        }
        logger.info(f"[个微下载] POST {url} - guid={guid}, fileType={file_type}, fileSize={file_size}, fileUrl 前60字符={repr(file_url[:60]) if file_url else ''}")
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=60)
            logger.debug(f"[个微下载] 响应 status={response.status_code}, body 前200字符={response.text[:200] if response.text else ''}")
            if response.status_code != 200:
                logger.warning(f"[个微下载] 请求失败: status={response.status_code}, guid={guid}")
                return (None, None)
            result = response.json()
            if result.get("code") != 0:
                logger.warning(f"[个微下载] 业务失败: code={result.get('code')}, msg={result.get('msg')}, guid={guid}")
                return (None, None)
            data = result.get("data") or {}
            cloud_url = data.get("cloudUrl")
            request_id = data.get("requestId")
            if request_id is not None:
                request_id = str(request_id)
            if cloud_url:
                logger.info(f"[个微下载] 响应含 cloudUrl，开始 GET 下载 - guid={guid}")
                r = requests.get(cloud_url, timeout=60)
                r.raise_for_status()
                logger.info(f"[个微下载] GET 成功 - guid={guid}, content_length={len(r.content)}")
                return (r.content, None)
            if request_id:
                logger.info(f"[个微下载] 响应仅含 requestId(异步)，等待 cmd=20000 回调 - guid={guid}, requestId={request_id[:16]}...")
                return (None, request_id)
            logger.warning(f"[个微下载] 响应 data 无 cloudUrl 也无 requestId - guid={guid}, data_keys={list(data.keys())}")
            return (None, None)
        except Exception as e:
            logger.error(f"[个微下载] 异常: guid={guid}, error={e}", exc_info=True)
            return (None, None)

    def get_room_list(
        self,
        guid: str,
        license_code: str,
        next_start_index: int = 0,
        limit: int = 100
    ) -> Dict[str, Any]:
        """
        获取群列表
        
        POST /room/getRoomList
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            next_start_index: 游标
            limit: 每页数量
        
        Returns:
            包含群列表的字典
        """
        url = f"{self.server_url}/room/getRoomList"
        
        logger.info(f"开始获取群列表 - guid: {guid}, next_start_index: {next_start_index}, limit: {limit}")
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        logger.debug(f"获取群列表 - 令牌获取成功, guid: {guid}")
        
        payload = {
            "guid": guid,
            "nextStartIndex": next_start_index,
            "limit": limit
        }
        
        logger.debug(f"获取群列表请求参数 - url: {url}, payload: {payload}")
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            # response.raise_for_status()
            if response.status_code != 200:
                error_msg = f"获取群列表失败: {response.status_code} {response.text}"
                logger.error(f"获取群列表HTTP错误 - guid: {guid}, status_code: {response.status_code}, response: {response.text[:500]}")
                raise Exception(error_msg)
            
            result = response.json()
            logger.debug(f"获取群列表响应内容 - guid: {guid}, code: {result.get('code')}, msg: {result.get('msg')}")
            logger.debug(f"获取群列表完整响应JSON - guid: {guid}, result: {result}")
            
            if result.get('code') == 0 or result.get('code') == 200:
                data = result.get('data', {})
                room_list = data.get('roomList', []) if isinstance(data, dict) else []
                room_count = len(room_list) if isinstance(room_list, list) else 0
                next_index = data.get('nextStartIndex', 0) if isinstance(data, dict) else 0
                logger.info(f"获取群列表成功 - guid: {guid}, 返回群数量: {room_count}, 下次游标: {next_index}")
                return data
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"获取群列表业务错误 - guid: {guid}, code: {result.get('code')}, msg: {error_msg}")
                raise Exception(f"获取群列表失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取群列表网络错误 - guid: {guid}, error: {e}, url: {url}")
            raise Exception(f"获取群列表失败: {str(e)}")
        except Exception as e:
            logger.error(f"获取群列表异常 - guid: {guid}, error: {e}")
            raise
    
    def get_room_by_id_from_cache(self, guid: str, room_id: str) -> Optional[Dict[str, Any]]:
        """
        从缓存中获取群组详情
        
        Args:
            guid: 实例设备ID
            room_id: 群组ID
        
        Returns:
            群组详情字典，如果缓存未命中则返回None
        """
        try:
            # 统一转换为字符串，确保类型一致
            room_id_str = str(room_id)
            
            with self._contact_cache_lock:
                if guid in self._contact_cache:
                    cache_data = self._contact_cache[guid].get('rooms')
                    if cache_data:
                        expires_at = cache_data.get('expires_at')
                        if expires_at and datetime.now() < expires_at:
                            rooms_dict = cache_data.get('rooms', {})
                            if isinstance(rooms_dict, dict):
                                # 尝试直接匹配
                                room_detail = rooms_dict.get(room_id_str)
                                if room_detail:
                                    logger.debug(f"从缓存获取群组详情: guid={guid}, room_id={room_id_str}")
                                    return room_detail
                                # 如果未找到，尝试所有键的字符串形式匹配
                                for key, value in rooms_dict.items():
                                    if str(key) == room_id_str:
                                        logger.debug(f"从缓存获取群组详情: guid={guid}, room_id={room_id_str}")
                                        return value
                            # 如果 rooms 是列表，需要查找
                            elif isinstance(rooms_dict, list):
                                for room in rooms_dict:
                                    room_id_in_cache = room.get('roomId')
                                    if room_id_in_cache and str(room_id_in_cache) == room_id_str:
                                        logger.debug(f"从缓存获取群组详情: guid={guid}, room_id={room_id_str}")
                                        return room
                        else:
                            logger.debug(f"群组缓存已过期: guid={guid}, room_id={room_id_str}")
                    else:
                        logger.debug(f"群组缓存不存在: guid={guid}, room_id={room_id_str}")
                else:
                    logger.debug(f"实例缓存不存在: guid={guid}, room_id={room_id_str}")
            return None
        except Exception as e:
            logger.warning(f"从缓存获取群组详情失败: guid={guid}, room_id={room_id}, error={e}")
            return None
    
    def batch_get_room_detail(
        self,
        guid: str,
        room_id_list: List[str],
        license_code: str
    ) -> Dict[str, Any]:
        """
        批量获取群详情
        
        POST /room/batchGetRoomDetail
        
        Args:
            guid: 实例设备ID
            room_id_list: 群ID列表
            license_code: 授权码
        
        Returns:
            包含群详情的字典
        """
        url = f"{self.server_url}/room/batchGetRoomDetail"
        
        room_count = len(room_id_list) if room_id_list else 0
        logger.info(f"开始批量获取群详情 - guid: {guid}, 群数量: {room_count}")
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        logger.debug(f"批量获取群详情 - 令牌获取成功, guid: {guid}")
        
        payload = {
            "guid": guid,
            "roomIdList": room_id_list
        }
        
        logger.debug(f"批量获取群详情请求参数 - url: {url}, guid: {guid}, room_ids: {room_id_list[:10]}{'...' if room_count > 10 else ''}")
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            
            # response.raise_for_status()
            if response.status_code != 200:
                error_msg = f"获取群详情失败: {response.status_code} {response.text}"
                logger.error(f"批量获取群详情HTTP错误 - guid: {guid}, status_code: {response.status_code}, response: {response.text[:500]}")
                raise Exception(error_msg)
            
            result = response.json()
            
            if result.get('code') == 0 or result.get('code') == 200:
                data = result.get('data', {})
                # API 返回的字段名是 roomList，不是 roomDetailList
                room_detail_list = data.get('roomList', []) if isinstance(data, dict) else []
                detail_count = len(room_detail_list) if isinstance(room_detail_list, list) else 0
                logger.info(f"批量获取群详情成功 - guid: {guid}, 请求群数量: {room_count}, 返回详情数量: {detail_count}")
                return data
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"批量获取群详情业务错误 - guid: {guid}, code: {result.get('code')}, msg: {error_msg}")
                raise Exception(f"获取群详情失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"批量获取群详情网络错误 - guid: {guid}, error: {e}, url: {url}")
            raise Exception(f"获取群详情失败: {str(e)}")
        except Exception as e:
            logger.error(f"批量获取群详情异常 - guid: {guid}, error: {e}")
            raise
    
    def batch_get_userinfo(self, guid: str, user_id_list: List[str], license_code: str) -> Dict[str, Any]:
        """
        批量获取联系人信息
        
        POST /contact/batchGetUserinfo
        
        Args:
            guid: 实例设备ID
            user_id_list: 用户ID列表
            license_code: 授权码
        
        Returns:
            API响应结果，包含contactList
        """
        url = f"{self.server_url}/contact/batchGetUserinfo"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "userIdList": user_id_list
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            # response.raise_for_status()
            if response.status_code != 200:
                raise Exception(f"批量获取联系人信息失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result.get('data', {})
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"批量获取联系人信息失败: {error_msg}")
                raise Exception(f"批量获取联系人信息失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"批量获取联系人信息网络错误: {e}")
            raise Exception(f"批量获取联系人信息失败: {str(e)}")

    @staticmethod
    def _contact_fields_for_update(contact: Dict[str, Any]) -> Tuple[str, str, List[str]]:
        """从联系人记录读取 remark/desc/mobileList，兼容多种字段名。"""
        remark = (contact.get("remark") or contact.get("realName") or "").strip()
        desc = (contact.get("desc") or contact.get("description") or "").strip()
        mobile_raw = contact.get("mobileList")
        if mobile_raw is None:
            mobile_raw = contact.get("mobile")
        if isinstance(mobile_raw, str):
            mobile_list = [mobile_raw.strip()] if mobile_raw.strip() else []
        elif isinstance(mobile_raw, list):
            mobile_list = [str(m).strip() for m in mobile_raw if str(m).strip()]
        else:
            mobile_list = []
        return remark, desc, mobile_list

    @staticmethod
    def _normalize_label_list_payload(
        contact: Dict[str, Any], owner_id: str
    ) -> Dict[str, List[str]]:
        """从联系人 labelList 生成 updateWxContact 所需三组等长数组。"""
        label_id_list: List[str] = []
        label_super_id_list: List[str] = []
        label_owner_list: List[str] = []
        items = contact.get("labelList") or []
        if not isinstance(items, list):
            items = []
        owner_default = (owner_id or "").strip()
        for item in items:
            if not isinstance(item, dict):
                continue
            lid = str(item.get("labelId") or item.get("label_id") or "").strip()
            super_id = str(
                item.get("groupId")
                or item.get("labelSuperId")
                or item.get("label_super_id")
                or ""
            ).strip()
            owner = str(
                item.get("labelOwner") or item.get("label_owner") or owner_default
            ).strip()
            if not lid or not super_id:
                continue
            label_id_list.append(lid)
            label_super_id_list.append(super_id)
            label_owner_list.append(owner or owner_default)
        return {
            "labelIdList": label_id_list,
            "labelSuperIdList": label_super_id_list,
            "labelOwnerList": label_owner_list,
        }

    @staticmethod
    def _merge_personal_label_into_payload(
        label_payload: Dict[str, List[str]],
        label_id: str,
        super_id: str,
        owner_id: str,
    ) -> Dict[str, List[str]]:
        """按 labelId 去重后追加一项个人标签。"""
        label_id = str(label_id or "").strip()
        super_id = str(super_id or "").strip()
        owner_id = str(owner_id or "").strip()
        if not label_id or not super_id or not owner_id:
            return label_payload
        ids = list(label_payload.get("labelIdList") or [])
        if label_id in ids:
            return label_payload
        return {
            "labelIdList": ids + [label_id],
            "labelSuperIdList": list(label_payload.get("labelSuperIdList") or [])
            + [super_id],
            "labelOwnerList": list(label_payload.get("labelOwnerList") or []) + [owner_id],
        }

    def update_wx_contact(
        self,
        guid: str,
        license_code: str,
        user_id: str,
        remark: str,
        desc: str,
        mobile_list: List[str],
        label_list: Dict[str, List[str]],
        corp_remark: Optional[str] = None,
    ) -> Any:
        """
        更新外部联系人信息 — POST /contact/updateWxContact
        """
        def _execute():
            url = f"{self.server_url}/contact/updateWxContact"
            token = self._get_token_from_license(license_code)
            payload: Dict[str, Any] = {
                "guid": guid,
                "userId": user_id,
                "remark": remark or "",
                "desc": desc or "",
                "mobileList": mobile_list or [],
                "labelList": {
                    "labelIdList": list(label_list.get("labelIdList") or []),
                    "labelSuperIdList": list(label_list.get("labelSuperIdList") or []),
                    "labelOwnerList": list(label_list.get("labelOwnerList") or []),
                },
            }
            if corp_remark is not None:
                payload["corpRemark"] = corp_remark
            response = requests.post(
                url, json=payload, headers=self._get_headers(token), timeout=300
            )
            if not (
                response.status_code == 200 or self._is_timeout_ok_response(response)
            ):
                raise Exception(
                    f"updateWxContact 失败: {response.status_code} {response.text}"
                )
            result = response.json()
            return self._handle_result_with_timeout_ok(result, "updateWxContact")

        return self._serialized_call(guid, _execute)

    def _ensure_personal_label_row(
        self, guid: str, license_code: str, tag_name: str
    ) -> Dict[str, Any]:
        """
        按名称确保存在个人子标签，返回 labelId 与 groupId（不调用 contactEditLabel）。
        """
        tag_name = (tag_name or "").strip()
        if not tag_name:
            return {
                "success": False,
                "label_id": None,
                "super_id": None,
                "created": False,
                "message": "标签名为空",
            }

        labels = self.list_personal_labels_full(guid, license_code)
        row = self._find_child_personal_label_by_name(labels, tag_name)
        created = False

        if not row:
            root_id = self._root_personal_label_id(labels)
            if not root_id:
                return {
                    "success": False,
                    "label_id": None,
                    "super_id": None,
                    "created": False,
                    "message": "未找到个人标签根节点，无法创建子标签",
                }
            edit_data = self.edit_label(
                guid,
                license_code,
                1,
                [
                    {
                        "labelId": "",
                        "labelSuperId": root_id,
                        "labelName": tag_name,
                        "labelDataType": 1,
                    }
                ],
            )
            created = True
            new_id = self._parse_new_label_id_from_edit_label_data(edit_data)
            if new_id:
                row = {
                    "labelId": new_id,
                    "groupId": root_id,
                    "labelType": 2,
                    "name": tag_name,
                    "isDeleted": 0,
                }
                self._merge_new_label_into_personal_cache(guid, row)
            else:
                self.invalidate_personal_labels_cache(guid)
                labels2 = self.list_personal_labels_full(
                    guid, license_code, force_refresh=True
                )
                row = self._find_child_personal_label_by_name(labels2, tag_name)
                if not row:
                    return {
                        "success": False,
                        "label_id": None,
                        "super_id": None,
                        "created": created,
                        "message": "创建个人标签后仍未找到该名称",
                    }

        label_id = str(row.get("labelId") or "").strip()
        super_id = str(row.get("groupId") or "").strip()
        if not label_id or not super_id:
            return {
                "success": False,
                "label_id": label_id or None,
                "super_id": super_id or None,
                "created": created,
                "message": "标签数据不完整",
            }
        return {
            "success": True,
            "label_id": label_id,
            "super_id": super_id,
            "created": created,
            "message": "个人标签已就绪",
        }

    def update_external_contact_remark_and_tag(
        self,
        guid: str,
        license_code: str,
        owner_id: str,
        user_id: str,
        remark: Optional[str] = None,
        tag_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        更新外部联系人备注，并可追加一个个人标签（合并已有标签，不替换）。
        """
        user_id = (user_id or "").strip()
        owner_id = (owner_id or "").strip()
        if not user_id:
            return {"success": False, "message": "userId 不能为空"}
        if not owner_id:
            return {"success": False, "message": "实例缺少 wecom_user_id"}

        remark_param = (remark or "").strip() if remark is not None else None
        tag_param = (tag_name or "").strip() if tag_name is not None else None
        if not remark_param and not tag_param:
            return {"success": False, "message": "remark 和 tags 至少提供一个"}

        try:
            detail = self.batch_get_userinfo(guid, [user_id], license_code)
            contact_list = detail.get("contactList") or []
            if not contact_list:
                return {"success": False, "message": "未找到外部联系人信息"}
            contact = contact_list[0]

            cur_remark, cur_desc, cur_mobile = self._contact_fields_for_update(contact)
            new_remark = remark_param if remark_param is not None else cur_remark
            label_payload = self._normalize_label_list_payload(contact, owner_id)
            label_created = False

            if tag_param:
                ensure = self._ensure_personal_label_row(guid, license_code, tag_param)
                if not ensure.get("success"):
                    return {
                        "success": False,
                        "message": ensure.get("message") or "无法解析个人标签",
                    }
                label_payload = self._merge_personal_label_into_payload(
                    label_payload,
                    ensure["label_id"],
                    ensure["super_id"],
                    owner_id,
                )
                label_created = bool(ensure.get("created"))

            data = self.update_wx_contact(
                guid=guid,
                license_code=license_code,
                user_id=user_id,
                remark=new_remark,
                desc=cur_desc,
                mobile_list=cur_mobile,
                label_list=label_payload,
            )
            pending = isinstance(data, dict) and bool(data.get("pending"))
            message = (
                "更新请求已受理（底层可能仍在处理）"
                if pending
                else "已请求更新外部联系人备注与标签"
            )
            return {
                "success": True,
                "message": message,
                "pending": pending,
                "label_created": label_created,
                "contact_user_id": user_id,
                "remark": new_remark or None,
                "tag_name": tag_param or None,
            }
        except Exception as e:
            logger.error(
                f"update_external_contact_remark_and_tag 失败 user_id={user_id}: {e}",
                exc_info=True,
            )
            return {"success": False, "message": f"更新外部联系人失败: {e}"}
    
    def get_session_page(self, guid: str, license_code: str, current_seq: int = 0) -> Dict[str, Any]:
        """
        获取会话分页列表
        
        POST /v2/session/getSessionPage
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            current_seq: 游标，首次传0
        
        Returns:
            API响应结果，包含currentSeq、hasMore、sessionCount、sessionList
        """
        url = f"{self.server_url}/v2/session/getSessionPage"
        
        logger.info(f"开始获取会话分页 - guid: {guid}, current_seq: {current_seq}")
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        token_preview = f"{token[:8]}...{token[-8:]}" if token and len(token) > 16 else "***"
        logger.debug(f"获取会话分页 - 令牌获取成功, guid: {guid}, token_preview: {token_preview}")
        
        payload = {
            "guid": guid,
            "currentSeq": current_seq
        }
        
        logger.debug(f"获取会话分页请求参数 - url: {url}, guid: {guid}, currentSeq: {current_seq}")
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            
            # 输出响应的原始详细内容
            logger.debug(f"获取会话分页响应详细信息 - guid: {guid}")
            logger.debug(f"  - status_code: {response.status_code}")
            logger.debug(f"  - url: {response.url}")
            logger.debug(f"  - headers: {dict(response.headers)}")
            logger.debug(f"  - encoding: {response.encoding}")
            logger.debug(f"  - elapsed: {response.elapsed.total_seconds()}s")
            logger.debug(f"  - raw_response_text: {response.text}")
            logger.debug(f"  - raw_response_content_length: {len(response.content)} bytes")
            
            if response.status_code != 200:
                error_msg = f"获取会话分页失败: {response.status_code} {response.text}"
                logger.error(f"获取会话分页HTTP错误 - guid: {guid}, status_code: {response.status_code}, response: {response.text[:500]}")
                raise Exception(error_msg)
            
            result = response.json()
            logger.debug(f"获取会话分页响应内容 - guid: {guid}, code: {result.get('code')}, msg: {result.get('msg')}")
            logger.debug(f"获取会话分页完整响应JSON - guid: {guid}, result: {result}")
            
            if result.get('code') == 0:
                data = result.get('data', {})
                # 记录响应中的各个字段，用于调试
                current_seq_returned = data.get('currentSeq')
                has_more = data.get('hasMore')
                session_count = data.get('sessionCount')
                session_list = data.get('sessionList', [])
                
                logger.debug(f"获取会话分页响应字段详情 - guid: {guid}")
                logger.debug(f"  - currentSeq: {current_seq_returned}")
                logger.debug(f"  - hasMore: {has_more}")
                logger.debug(f"  - sessionCount: {session_count}")
                logger.debug(f"  - sessionList类型: {type(session_list)}")
                logger.debug(f"  - sessionList长度: {len(session_list) if isinstance(session_list, list) else 'N/A'}")
                
                # 记录sessionList的结构和内容（用于调试实际返回的数据格式）
                if isinstance(session_list, list) and len(session_list) > 0:
                    logger.debug(f"  - sessionList第一条记录: {session_list[0]}")
                    logger.debug(f"  - sessionList完整内容: {session_list}")
                elif session_list:
                    logger.debug(f"  - sessionList内容: {session_list}")
                
                logger.info(f"获取会话分页成功 - guid: {guid}, currentSeq: {current_seq_returned}, hasMore: {has_more}, sessionCount: {session_count}, sessionList长度: {len(session_list) if isinstance(session_list, list) else 'N/A'}")
                return data
            else:
                error_msg = result.get('msg', '未知错误')
                logger.error(f"获取会话分页业务错误 - guid: {guid}, code: {result.get('code')}, msg: {error_msg}")
                raise Exception(f"获取会话分页失败: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取会话分页网络错误 - guid: {guid}, error: {e}, url: {url}")
            raise Exception(f"获取会话分页失败: {str(e)}")
        except Exception as e:
            logger.error(f"获取会话分页异常 - guid: {guid}, error: {e}", exc_info=True)
            raise
    
    def get_all_sessions(
        self,
        guid: str,
        license_code: str,
        use_cache: bool = True,
        cache_expire_hours: int = 1
    ) -> List[Dict[str, Any]]:
        """
        获取所有会话（支持缓存）
        
        循环调用get_session_page方法，直到获取所有会话
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            use_cache: 是否使用缓存
            cache_expire_hours: 缓存过期时间（小时）
        
        Returns:
            所有会话的列表
        """
        # 检查缓存
        if use_cache:
            with self._contact_cache_lock:
                if guid in self._contact_cache:
                    cache_data = self._contact_cache[guid].get('sessions')
                    if cache_data:
                        expires_at = cache_data.get('expires_at')
                        if expires_at and datetime.now() < expires_at:
                            logger.info(f"从缓存获取会话列表: guid={guid}, count={len(cache_data.get('sessions', []))}")
                            return cache_data.get('sessions', [])
        
        logger.info(f"开始获取所有会话 - guid: {guid}")
        
        all_sessions: List[Dict[str, Any]] = []
        current_seq = 0
        max_iterations = 1000  # 防止无限循环
        iteration = 0
        
        try:
            while iteration < max_iterations:
                iteration += 1
                logger.info(f"获取所有会话 - 第{iteration}次分页请求, guid: {guid}, current_seq: {current_seq}, 已获取会话数: {len(all_sessions)}")
                
                try:
                    page_data = self.get_session_page(guid, license_code, current_seq)
                    
                    # 获取当前页的会话列表
                    session_list = page_data.get('sessionList', [])
                    if isinstance(session_list, list):
                        all_sessions.extend(session_list)
                        logger.info(f"获取所有会话 - 第{iteration}次分页成功, 本页会话数: {len(session_list)}, 累计会话数: {len(all_sessions)}")
                    else:
                        logger.warning(f"获取所有会话 - 第{iteration}次分页返回的sessionList不是列表类型, guid: {guid}, sessionList类型: {type(session_list)}")
                    
                    # 更新currentSeq
                    current_seq_returned = page_data.get('currentSeq')
                    has_more = page_data.get('hasMore')
                    
                    logger.debug(f"获取所有会话 - 第{iteration}次分页结果, currentSeq: {current_seq_returned}, hasMore: {has_more}")
                    
                    # 检查是否还有更多数据
                    if has_more == 0 or has_more is False or not has_more:
                        logger.info(f"获取所有会话 - 没有更多数据, 停止分页, guid: {guid}, 总会话数: {len(all_sessions)}")
                        break
                    
                    # 更新current_seq为返回的currentSeq
                    if current_seq_returned is not None:
                        current_seq = current_seq_returned
                    else:
                        logger.warning(f"获取所有会话 - 返回的currentSeq为None, 使用当前current_seq继续, guid: {guid}")
                        # 如果返回的currentSeq为None，可以尝试递增，但这种情况应该不会发生
                        # 为了安全，我们停止循环
                        logger.warning(f"获取所有会话 - currentSeq为None, 停止分页, guid: {guid}")
                        break
                        
                except Exception as e:
                    logger.error(f"获取所有会话 - 第{iteration}次分页失败, guid: {guid}, error: {e}", exc_info=True)
                    # 如果某次分页请求失败，记录错误并终止循环
                    logger.warning(f"获取所有会话 - 分页请求失败，返回已获取的会话列表, guid: {guid}, 已获取会话数: {len(all_sessions)}")
                    break
            
            if iteration >= max_iterations:
                logger.warning(f"获取所有会话 - 达到最大循环次数，停止分页, guid: {guid}, 最大循环次数: {max_iterations}, 已获取会话数: {len(all_sessions)}")
            
            # 更新缓存
            if use_cache:
                with self._contact_cache_lock:
                    if guid not in self._contact_cache:
                        self._contact_cache[guid] = {}
                    self._contact_cache[guid]['sessions'] = {
                        'sessions': all_sessions,
                        'expires_at': datetime.now() + timedelta(hours=cache_expire_hours)
                    }
            
            logger.info(f"获取所有会话完成 - guid: {guid}, 总会话数: {len(all_sessions)}, 分页次数: {iteration}")
            return all_sessions
            
        except Exception as e:
            logger.error(f"获取所有会话失败 - guid: {guid}, error: {e}", exc_info=True)
            # 如果获取失败，尝试返回缓存数据
            if use_cache:
                with self._contact_cache_lock:
                    if guid in self._contact_cache:
                        cache_data = self._contact_cache[guid].get('sessions')
                        if cache_data:
                            logger.warning(f"使用缓存的会话数据: guid={guid}")
                            return cache_data.get('sessions', [])
            # 返回已获取的会话列表（部分数据）
            logger.info(f"获取所有会话 - 返回已获取的会话列表, guid: {guid}, 已获取会话数: {len(all_sessions)}")
            return all_sessions
    
    def create_room(
        self,
        guid: str,
        member_list: List[str],
        is_outer_room: int,
        license_code: str
    ) -> Dict[str, Any]:
        """
        创建群组
        
        POST /room/createRoom
        
        Args:
            guid: 实例设备ID
            member_list: 群成员ID列表
            is_outer_room: 是否外部群（1-外部群，0-内部群）
            license_code: 授权码
        
        Returns:
            包含群组信息的字典
        """
        def _execute():
            url = f"{self.server_url}/room/createRoom"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "memberList": member_list,
                "isOuterRoom": is_outer_room
            }
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"创建群组失败: {response.status_code} {response.text}")
                result = response.json()
                
                return self._handle_result_with_timeout_ok(result, "创建群组")
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"创建群组网络错误: {e}")
                raise Exception(f"创建群组失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def invite_room_member(
        self,
        guid: str,
        room_id: str,
        is_outer_room: int,
        member_list: List[str],
        license_code: str
    ) -> Dict[str, Any]:
        """
        邀请成员加入现有群组

        POST /room/inviteRoomMember

        Args:
            guid: 实例设备ID
            room_id: 群ID
            is_outer_room: 是否外部群（1-外部群，0-内部群）
            member_list: 要邀请的成员ID列表
            license_code: 授权码

        Returns:
            包含操作结果的字典
        """
        def _execute():
            url = f"{self.server_url}/room/inviteRoomMember"

            # 获取令牌
            token = self._get_token_from_license(license_code)

            payload = {
                "guid": guid,
                "roomId": room_id,
                "isOuterRoom": is_outer_room,
                "memberList": member_list
            }

            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"邀请成员加入群失败: {response.status_code} {response.text}")
                result = response.json()

                return self._handle_result_with_timeout_ok(result, "邀请成员加入群")

            except requests.exceptions.RequestException as e:
                logger.error(f"邀请成员加入群网络错误: {e}")
                raise Exception(f"邀请成员加入群失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def modify_room_name(
        self,
        guid: str,
        room_id: str,
        name: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        修改群名称
        
        POST /room/modifyRoomName
        
        Args:
            guid: 实例设备ID
            room_id: 群ID
            name: 群名称
            license_code: 授权码
        
        Returns:
            包含操作结果的字典
        """
        def _execute():
            url = f"{self.server_url}/room/modifyRoomName"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "roomId": room_id,
                "name": name
            }
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"修改群名称失败: {response.status_code} {response.text}")
                result = response.json()
                
                return self._handle_result_with_timeout_ok(result, "修改群名称")
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"修改群名称网络错误: {e}")
                raise Exception(f"修改群名称失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def prohibit_change_room_name(
        self,
        guid: str,
        room_id: str,
        disable: bool,
        new_flag: int,
        license_code: str
    ) -> Dict[str, Any]:
        """
        禁止/允许群改名

        POST /room/prohibitChangeRoomName

        Args:
            guid: 实例设备ID
            room_id: 群ID
            disable: 是否禁止改名：True-禁止，False-允许
            new_flag: 群控制 newFlag（取群详情中的 roomNewFlag）
            license_code: 授权码

        Returns:
            包含操作结果的字典
        """
        def _execute():
            url = f"{self.server_url}/room/prohibitChangeRoomName"

            # 获取令牌
            token = self._get_token_from_license(license_code)

            payload = {
                "guid": guid,
                "roomId": room_id,
                "disable": disable,
                "newFlag": new_flag,
            }

            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"禁止群改名失败: {response.status_code} {response.text}")
                result = response.json()

                return self._handle_result_with_timeout_ok(result, "禁止群改名")

            except requests.exceptions.RequestException as e:
                logger.error(f"禁止群改名网络错误: {e}")
                raise Exception(f"禁止群改名失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def modify_room_remark_name(
        self,
        guid: str,
        room_id: str,
        remark_name: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        修改群备注（仅自己可见）

        POST /room/modifyRoomRemarkName
        """
        def _execute():
            url = f"{self.server_url}/room/modifyRoomRemarkName"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "roomId": room_id,
                "remarkName": remark_name
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"修改群备注失败: {response.status_code} {response.text}")
                result = response.json()
                return self._handle_result_with_timeout_ok(result, "修改群备注")
            except requests.exceptions.RequestException as e:
                logger.error(f"修改群备注网络错误: {e}")
                raise Exception(f"修改群备注失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def get_room_qrcode(
        self,
        guid: str,
        room_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        获取群二维码

        POST /room/getRoomQrCode
        """
        def _execute():
            url = f"{self.server_url}/room/getRoomQrCode"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "roomId": room_id
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"获取群二维码失败: {response.status_code} {response.text}")
                result = response.json()
                return self._handle_result_with_timeout_ok(result, "获取群二维码")
            except requests.exceptions.RequestException as e:
                logger.error(f"获取群二维码网络错误: {e}")
                raise Exception(f"获取群二维码失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def change_room_master(
        self,
        guid: str,
        room_id: str,
        new_owner_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        转让群主

        POST /room/changeRoomMaster
        """
        def _execute():
            url = f"{self.server_url}/room/changeRoomMaster"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "roomId": room_id,
                "newOwnerId": new_owner_id
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"转让群主失败: {response.status_code} {response.text}")
                result = response.json()
                return self._handle_result_with_timeout_ok(result, "转让群主")
            except requests.exceptions.RequestException as e:
                logger.error(f"转让群主网络错误: {e}")
                raise Exception(f"转让群主失败: {str(e)}")

        return self._serialized_call(guid, _execute)

    def dismiss_room(
        self,
        guid: str,
        room_id: str,
        license_code: str
    ) -> Dict[str, Any]:
        """
        解散群

        POST /room/dismissRoom
        """
        def _execute():
            url = f"{self.server_url}/room/dismissRoom"
            token = self._get_token_from_license(license_code)
            payload = {
                "guid": guid,
                "roomId": room_id
            }
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"解散群失败: {response.status_code} {response.text}")
                result = response.json()
                return self._handle_result_with_timeout_ok(result, "解散群")
            except requests.exceptions.RequestException as e:
                logger.error(f"解散群网络错误: {e}")
                raise Exception(f"解散群失败: {str(e)}")

        return self._serialized_call(guid, _execute)
    
    def agree_contact(
        self,
        guid: str,
        user_id: str,
        license_code: str,
        corp_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        同意好友申请
        
        POST /contact/agreeContact
        
        Args:
            guid: 实例设备ID
            user_id: 用户ID
            license_code: 授权码
            corp_id: 公司ID（可选）
        
        Returns:
            API响应结果
        """
        def _execute():
            url = f"{self.server_url}/contact/agreeContact"
            
            # 获取令牌
            token = self._get_token_from_license(license_code)
            
            payload = {
                "guid": guid,
                "userId": user_id
            }
            
            if corp_id:
                payload["corpId"] = corp_id
            
            try:
                response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
                # response.raise_for_status()
                if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                    raise Exception(f"同意好友申请失败: {response.status_code} {response.text}")
                result = response.json()
                
                data = self._handle_result_with_timeout_ok(result, "同意好友申请")
                # 返回列表或带pending标记的对象均可被上层视为已处理
                return data
                    
            except requests.exceptions.RequestException as e:
                logger.error(f"同意好友申请网络错误: {e}")
                raise Exception(f"同意好友申请失败: {str(e)}")
        
        return self._serialized_call(guid, _execute)
    
    def get_wx_contact_list(
        self,
        guid: str,
        license_code: str,
        current_seq: int = 0,
        limit: int = 100,
        biz_type: int = 1
    ) -> Dict[str, Any]:
        """
        获取外部联系人列表（分页）
        
        POST /contact/getWxContactList
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            current_seq: 游标，首次传0，下次传入返回值currentSeq
            limit: 每页数量
            biz_type: 业务类型（1-外部联系人最新数据，2-好友申请的数据）
        
        Returns:
            包含联系人列表的字典
        """
        url = f"{self.server_url}/contact/getWxContactList"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "currentSeq": current_seq,
            "limit": limit,
            "bizType": biz_type
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"获取外部联系人列表失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result.get('data', {})
            else:
                raise Exception(f"获取外部联系人列表失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取外部联系人列表网络错误: {e}")
            raise Exception(f"获取外部联系人列表失败: {str(e)}")
    
    def get_wx_work_contact_list(
        self,
        guid: str,
        license_code: str,
        client_version: str = "",
        limit: int = 100
    ) -> Dict[str, Any]:
        """
        获取内部联系人列表（分页）
        
        POST /contact/getWxWorkContactList
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            client_version: 游标，首次查询传空字符串，之后传上一次返回的值
            limit: 每页数量
        
        Returns:
            包含联系人列表的字典
        """
        url = f"{self.server_url}/contact/getWxWorkContactList"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "clientVersion": client_version,
            "limit": limit
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"获取内部联系人列表失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0:
                return result.get('data', {})
            else:
                raise Exception(f"获取内部联系人列表失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取内部联系人列表网络错误: {e}")
            raise Exception(f"获取内部联系人列表失败: {str(e)}")
    
    def get_all_external_contacts(
        self,
        guid: str,
        license_code: str,
        use_cache: bool = True,
        cache_expire_hours: int = 1
    ) -> List[Dict[str, Any]]:
        """
        获取所有外部联系人（支持缓存）
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            use_cache: 是否使用缓存
            cache_expire_hours: 缓存过期时间（小时）
        
        Returns:
            外部联系人列表
        """
        cache_key = f"external_{guid}"
        
        # 检查缓存
        if use_cache:
            with self._contact_cache_lock:
                if guid in self._contact_cache:
                    cache_data = self._contact_cache[guid].get('external')
                    if cache_data:
                        expires_at = cache_data.get('expires_at')
                        if expires_at and datetime.now() < expires_at:
                            logger.info(f"从缓存获取外部联系人列表: guid={guid}, count={len(cache_data.get('contacts', []))}")
                            return cache_data.get('contacts', [])
        
        # 从API获取所有联系人
        all_contacts = []
        current_seq = 0
        limit = 100
        
        try:
            while True:
                result = self.get_wx_contact_list(
                    guid=guid,
                    license_code=license_code,
                    current_seq=current_seq,
                    limit=limit,
                    biz_type=1
                )
                
                contact_list = result.get('contactList', [])
                all_contacts.extend(contact_list)
                
                has_more = result.get('hasMore', False)
                if not has_more:
                    break
                
                current_seq = result.get('currentSeq', 0)
                if current_seq == 0:
                    break
            
            # 更新缓存
            if use_cache:
                with self._contact_cache_lock:
                    if guid not in self._contact_cache:
                        self._contact_cache[guid] = {}
                    self._contact_cache[guid]['external'] = {
                        'contacts': all_contacts,
                        'expires_at': datetime.now() + timedelta(hours=cache_expire_hours)
                    }
            
            logger.info(f"获取外部联系人列表成功: guid={guid}, count={len(all_contacts)}")
            return all_contacts
            
        except Exception as e:
            logger.error(f"获取所有外部联系人失败: {e}")
            # 如果获取失败，尝试返回缓存数据
            if use_cache:
                with self._contact_cache_lock:
                    if guid in self._contact_cache:
                        cache_data = self._contact_cache[guid].get('external')
                        if cache_data:
                            logger.warning(f"使用缓存的外部联系人数据: guid={guid}")
                            return cache_data.get('contacts', [])
            raise
    
    def get_all_internal_contacts(
        self,
        guid: str,
        license_code: str,
        use_cache: bool = True,
        cache_expire_hours: int = 1
    ) -> List[Dict[str, Any]]:
        """
        获取所有内部联系人（支持缓存）
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            use_cache: 是否使用缓存
            cache_expire_hours: 缓存过期时间（小时）
        
        Returns:
            内部联系人列表
        """
        cache_key = f"internal_{guid}"
        
        # 检查缓存
        if use_cache:
            with self._contact_cache_lock:
                if guid in self._contact_cache:
                    cache_data = self._contact_cache[guid].get('internal')
                    if cache_data:
                        expires_at = cache_data.get('expires_at')
                        if expires_at and datetime.now() < expires_at:
                            logger.info(f"从缓存获取内部联系人列表: guid={guid}, count={len(cache_data.get('contacts', []))}")
                            return cache_data.get('contacts', [])
        
        # 从API获取所有联系人ID列表
        all_contact_ids = []
        client_version = ""
        limit = 100
        
        try:
            while True:
                result = self.get_wx_work_contact_list(
                    guid=guid,
                    license_code=license_code,
                    client_version=client_version,
                    limit=limit
                )
                
                contact_list = result.get('contactList', [])
                # 提取用户ID
                for contact in contact_list:
                    user_id = contact.get('userId') or contact.get('acctid') or contact.get('wxid')
                    if user_id:
                        all_contact_ids.append(str(user_id))
                
                has_more = result.get('hasMore', False)
                if not has_more:
                    break
                
                current_version = result.get('currentVersion', '')
                if not current_version or current_version == client_version:
                    break
                
                client_version = current_version
            
            # 批量获取联系人详细信息
            all_contacts = []
            if all_contact_ids:
                # 每批最多100个
                batch_size = 100
                for i in range(0, len(all_contact_ids), batch_size):
                    batch_ids = all_contact_ids[i:i + batch_size]
                    try:
                        detail_result = self.batch_get_userinfo(
                            guid=guid,
                            user_id_list=batch_ids,
                            license_code=license_code
                        )
                        batch_contacts = detail_result.get('contactList', [])
                        all_contacts.extend(batch_contacts)
                        logger.debug(f"批量获取内部联系人详细信息: 批次 {i//batch_size + 1}, 数量 {len(batch_contacts)}")
                    except Exception as e:
                        logger.warning(f"批量获取联系人详细信息失败（批次 {i//batch_size + 1}）: {e}")
                        # 如果批量获取失败，至少保留ID信息
                        for user_id in batch_ids:
                            all_contacts.append({'userId': user_id})
            
            # 更新缓存
            if use_cache:
                with self._contact_cache_lock:
                    if guid not in self._contact_cache:
                        self._contact_cache[guid] = {}
                    self._contact_cache[guid]['internal'] = {
                        'contacts': all_contacts,
                        'expires_at': datetime.now() + timedelta(hours=cache_expire_hours)
                    }
            
            logger.info(f"获取内部联系人列表成功: guid={guid}, count={len(all_contacts)}")
            return all_contacts
            
        except Exception as e:
            logger.error(f"获取所有内部联系人失败: {e}")
            # 如果获取失败，尝试返回缓存数据
            if use_cache:
                with self._contact_cache_lock:
                    if guid in self._contact_cache:
                        cache_data = self._contact_cache[guid].get('internal')
                        if cache_data:
                            logger.warning(f"使用缓存的内部联系人数据: guid={guid}")
                            return cache_data.get('contacts', [])
            raise
    
    def get_all_rooms(
        self,
        guid: str,
        license_code: str,
        use_cache: bool = True,
        cache_expire_hours: int = 1
    ) -> List[Dict[str, Any]]:
        """
        获取所有群组列表（支持缓存）
        
        整合两个数据源：
        1. 通过 get_room_list 获取的群组列表
        2. 通过 get_all_sessions 筛选群组会话（sessionType=3），然后调用 batch_get_room_detail 获取的群组详情
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            use_cache: 是否使用缓存
            cache_expire_hours: 缓存过期时间（小时）
        
        Returns:
            群组列表（合并去重后的完整列表）
        """
        # 检查缓存
        if use_cache:
            with self._contact_cache_lock:
                if guid in self._contact_cache:
                    cache_data = self._contact_cache[guid].get('rooms')
                    if cache_data:
                        expires_at = cache_data.get('expires_at')
                        if expires_at and datetime.now() < expires_at:
                            logger.info(f"从缓存获取群组列表: guid={guid}, count={len(cache_data.get('rooms', []))}")
                            return cache_data.get('rooms', [])
        
        # 从API获取所有群组
        all_rooms = []
        next_start_index = 0
        limit = 100
        
        try:
            # 第一步：通过 get_room_list 获取群组列表
            logger.info(f"开始通过 get_room_list 获取群组列表: guid={guid}")
            while True:
                result = self.get_room_list(
                    guid=guid,
                    license_code=license_code,
                    next_start_index=next_start_index,
                    limit=limit
                )
                
                room_list = result.get('roomList', [])
                all_rooms.extend(room_list)
                
                has_more = result.get('hasMore', False)
                if not has_more:
                    break
                
                next_start_index = result.get('nextStartIndex', -1)
                if next_start_index == -1 or next_start_index == 0:
                    break
            
            logger.info(f"通过 get_room_list 获取到群组数量: guid={guid}, count={len(all_rooms)}")
            
            # 第二步：通过 get_all_sessions 获取群组会话，然后获取群组详情
            session_rooms = []
            try:
                logger.info(f"开始通过 get_all_sessions 获取群组会话: guid={guid}")
                all_sessions = self.get_all_sessions(
                    guid=guid,
                    license_code=license_code,
                    use_cache=use_cache,
                    cache_expire_hours=cache_expire_hours
                )
                
                # 筛选 sessionType == 3 的会话（群组会话）
                room_session_ids = []
                for session in all_sessions:
                    session_type = session.get('sessionType')
                    if session_type == 1:
                        session_id = session.get('sessionId')
                        if session_id:
                            # sessionId 可能是数字或字符串，统一转换为字符串
                            room_session_ids.append(str(session_id))
                
                logger.info(f"筛选出群组会话数量: guid={guid}, count={len(room_session_ids)}")
                
                # 如果有群组会话ID，批量获取群组详情
                if room_session_ids:
                    logger.info(f"开始批量获取群组详情: guid={guid}, room_ids_count={len(room_session_ids)}")
                    try:
                        detail_result = self.batch_get_room_detail(
                            guid=guid,
                            room_id_list=room_session_ids,
                            license_code=license_code
                        )
                        # batch_get_room_detail 返回的 data 中包含 roomList 字段
                        room_detail_list = detail_result.get('roomList', [])
                        if isinstance(room_detail_list, list):
                            session_rooms.extend(room_detail_list)
                            logger.info(f"通过 batch_get_room_detail 获取到群组详情数量: guid={guid}, count={len(room_detail_list)}")
                        else:
                            logger.warning(f"batch_get_room_detail 返回的 roomList 不是列表类型: guid={guid}, type={type(room_detail_list)}")
                    except Exception as e:
                        logger.warning(f"批量获取群组详情失败，继续使用 get_room_list 的结果: guid={guid}, error={e}")
                else:
                    logger.info(f"未找到群组会话（sessionType=1），跳过批量获取群组详情: guid={guid}")
                    
            except Exception as e:
                logger.warning(f"通过 get_all_sessions 获取群组失败，继续使用 get_room_list 的结果: guid={guid}, error={e}")
            
            # 第三步：合并两个数据源，基于 roomId 去重
            logger.info(f"开始合并群组数据: guid={guid}, get_room_list_count={len(all_rooms)}, session_rooms_count={len(session_rooms)}")
            
            # 使用字典存储，以 roomId 为键进行去重
            merged_rooms_dict = {}
            
            # 先添加 get_room_list 获取的群组
            for room in all_rooms:
                room_id = room.get('roomId')
                if room_id:
                    room_id_str = str(room_id)
                    merged_rooms_dict[room_id_str] = room
            
            # 再添加 session 获取的群组详情（会覆盖重复的，保留更详细的）
            for room in session_rooms:
                room_id = room.get('roomId')
                if room_id:
                    room_id_str = str(room_id)
                    merged_rooms_dict[room_id_str] = room
            
            # 转换为列表
            merged_rooms = list(merged_rooms_dict.values())
            
            logger.info(f"合并群组数据完成: guid={guid}, 合并前总数={len(all_rooms) + len(session_rooms)}, 合并去重后总数={len(merged_rooms)}")
            
            # 更新缓存
            if use_cache:
                with self._contact_cache_lock:
                    if guid not in self._contact_cache:
                        self._contact_cache[guid] = {}
                    self._contact_cache[guid]['rooms'] = {
                        'rooms': merged_rooms,
                        'expires_at': datetime.now() + timedelta(hours=cache_expire_hours)
                    }
            
            logger.info(f"获取群组列表成功: guid={guid}, count={len(merged_rooms)}")
            return merged_rooms
            
        except Exception as e:
            logger.error(f"获取所有群组失败: {e}", exc_info=True)
            # 如果获取失败，尝试返回缓存数据
            if use_cache:
                with self._contact_cache_lock:
                    if guid in self._contact_cache:
                        cache_data = self._contact_cache[guid].get('rooms')
                        if cache_data:
                            logger.warning(f"使用缓存的群组数据: guid={guid}")
                            return cache_data.get('rooms', [])
            raise
    
    def sync_label_list(
        self,
        guid: str,
        license_code: str,
        label_type: int = 2,
        current_seq: int = 0,
        limit: int = 100
    ) -> Dict[str, Any]:
        """
        获取标签列表
        
        POST /label/syncLabelList
        
        Args:
            guid: 实例设备ID
            license_code: 授权码
            label_type: 标签类型（1=企业标签, 2=个人标签）
            current_seq: 游标，首次传0，下次传入返回值currentSeq
            limit: 每页数量
        
        Returns:
            包含标签列表的字典
        """
        url = f"{self.server_url}/label/syncLabelList"
        
        # 获取令牌
        token = self._get_token_from_license(license_code)
        
        payload = {
            "guid": guid,
            "currentSeq": current_seq,
            "labelType": label_type
        }
        
        try:
            response = requests.post(url, json=payload, headers=self._get_headers(token), timeout=300)
            if response.status_code != 200:
                raise Exception(f"获取标签列表失败: {response.status_code} {response.text}")
            result = response.json()
            
            if result.get('code') == 0 or result.get('code') == 200:
                return result.get('data', {})
            else:
                raise Exception(f"获取标签列表失败: {result.get('msg', '未知错误')}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"获取标签列表网络错误: {e}")
            raise Exception(f"获取标签列表失败: {str(e)}")

    _PERSONAL_LABELS_CACHE_TTL = timedelta(minutes=30)

    @staticmethod
    def _label_row_active(row: Dict[str, Any]) -> bool:
        try:
            return int(row.get("isDeleted", 0) or 0) == 0
        except (TypeError, ValueError):
            return True

    @staticmethod
    def _root_personal_label_id(labels: List[Dict[str, Any]]) -> Optional[str]:
        """顶级个人标签：syncLabelList 中 groupId 为 0 的行，返回其 labelId（作新建子标签的 labelSuperId）。"""
        for row in labels:
            if str(row.get("groupId", "")) != "0":
                continue
            if int(row.get("labelType", 0) or 0) != 2:
                continue
            lid = row.get("labelId")
            if lid is not None and str(lid).strip():
                return str(lid).strip()
        return None

    @staticmethod
    def _find_child_personal_label_by_name(labels: List[Dict[str, Any]], name: str) -> Optional[Dict[str, Any]]:
        """按名称精确匹配个人子标签（排除 groupId 为 0 的根容器行）。"""
        target = (name or "").strip()
        if not target:
            return None
        for row in labels:
            if not WeComThirdPartyService._label_row_active(row):
                continue
            if int(row.get("labelType", 0) or 0) != 2:
                continue
            if str(row.get("groupId", "")) == "0":
                continue
            row_name = row.get("name")
            if row_name is not None and str(row_name).strip() == target:
                return row
        return None

    def invalidate_personal_labels_cache(self, guid: str) -> None:
        """清除指定 guid 的个人标签内存缓存。"""
        with self._contact_cache_lock:
            if guid in self._contact_cache and "personal_labels" in self._contact_cache[guid]:
                del self._contact_cache[guid]["personal_labels"]
                logger.debug(f"已清除个人标签缓存: guid={guid}")

    def _fetch_all_personal_labels_from_api(self, guid: str, license_code: str) -> List[Dict[str, Any]]:
        """分页拉取 labelType=2 的全部个人标签（不读缓存、不经串行锁）。"""
        merged: List[Dict[str, Any]] = []
        current_seq = 0
        while True:
            page = self.sync_label_list(
                guid=guid,
                license_code=license_code,
                label_type=2,
                current_seq=current_seq,
            )
            chunk = page.get("labelList") or []
            if isinstance(chunk, list):
                merged.extend(chunk)
            try:
                has_more = int(page.get("hasMore", 0) or 0)
            except (TypeError, ValueError):
                has_more = 1 if page.get("hasMore") else 0
            if has_more == 0:
                break
            try:
                current_seq = int(page.get("currentSeq", 0) or 0)
            except (TypeError, ValueError):
                logger.warning(f"syncLabelList 返回 currentSeq 异常，停止分页: guid={guid}, page={page}")
                break
        return merged

    def list_personal_labels_full(
        self,
        guid: str,
        license_code: str,
        force_refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        获取当前实例全部个人标签（带 30 分钟内存缓存）。
        """
        now = datetime.now()
        if not force_refresh:
            with self._contact_cache_lock:
                guid_entry = self._contact_cache.get(guid) or {}
                bucket = guid_entry.get("personal_labels")
                if bucket and bucket.get("expires_at") and now < bucket["expires_at"]:
                    labels = bucket.get("labels") or []
                    return [dict(r) for r in labels]

        labels = self._fetch_all_personal_labels_from_api(guid, license_code)
        with self._contact_cache_lock:
            if guid not in self._contact_cache:
                self._contact_cache[guid] = {}
            self._contact_cache[guid]["personal_labels"] = {
                "labels": labels,
                "expires_at": now + self._PERSONAL_LABELS_CACHE_TTL,
            }
        return [dict(r) for r in labels]

    def _merge_new_label_into_personal_cache(
        self, guid: str, new_row: Dict[str, Any]
    ) -> None:
        """创建标签成功后更新缓存并延长过期时间。"""
        now = datetime.now()
        with self._contact_cache_lock:
            if guid not in self._contact_cache:
                self._contact_cache[guid] = {}
            bucket = self._contact_cache[guid].get("personal_labels")
            labels: List[Dict[str, Any]]
            if bucket and isinstance(bucket.get("labels"), list):
                labels = list(bucket["labels"])
                # 避免重复追加同 labelId
                new_id = str(new_row.get("labelId") or "").strip()
                if new_id:
                    labels = [r for r in labels if str(r.get("labelId", "")).strip() != new_id]
                labels.append(dict(new_row))
            else:
                labels = [dict(new_row)]
            self._contact_cache[guid]["personal_labels"] = {
                "labels": labels,
                "expires_at": now + self._PERSONAL_LABELS_CACHE_TTL,
            }

    def edit_label(
        self,
        guid: str,
        license_code: str,
        op_type: int,
        param_list: List[Dict[str, Any]],
    ) -> Any:
        """
        个人标签增删改 — POST /label/editLabel
        opType: 1 新建 2 删除 3 修改
        """
        def _execute():
            url = f"{self.server_url}/label/editLabel"
            token = self._get_token_from_license(license_code)
            payload: Dict[str, Any] = {
                "guid": guid,
                "opType": int(op_type),
                "paramList": param_list,
            }
            response = requests.post(
                url, json=payload, headers=self._get_headers(token), timeout=300
            )
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"editLabel 失败: {response.status_code} {response.text}")
            result = response.json()
            return self._handle_result_with_timeout_ok(result, "editLabel")

        return self._serialized_call(guid, _execute)

    def contact_edit_label(
        self,
        guid: str,
        license_code: str,
        op_type: int,
        param_list: List[Dict[str, Any]],
    ) -> Any:
        """
        客户标签增删 — POST /label/contactEditLabel
        opType: 1 增加成员 2 删除成员
        """
        def _execute():
            url = f"{self.server_url}/label/contactEditLabel"
            token = self._get_token_from_license(license_code)
            payload: Dict[str, Any] = {
                "guid": guid,
                "opType": int(op_type),
                "paramList": param_list,
            }
            response = requests.post(
                url, json=payload, headers=self._get_headers(token), timeout=300
            )
            if not (response.status_code == 200 or self._is_timeout_ok_response(response)):
                raise Exception(f"contactEditLabel 失败: {response.status_code} {response.text}")
            result = response.json()
            return self._handle_result_with_timeout_ok(result, "contactEditLabel")

        return self._serialized_call(guid, _execute)

    def add_personal_label_by_name(
        self,
        guid: str,
        license_code: str,
        owner_id: str,
        user_id: str,
        tag_name: str,
    ) -> Dict[str, Any]:
        """
        按标签名为客户添加个人标签；无同名标签时自动创建后再打上。

        Args:
            guid: 实例设备ID
            license_code: 授权码
            owner_id: 标签归属（实例的 wecom_user_id）
            user_id: 目标客户 userId
            tag_name: 个人标签名

        Returns:
            {"success": bool, "label_id": str|None, "created": bool, "message": str}
        """
        tag_name = (tag_name or "").strip()
        if not tag_name:
            return {"success": False, "label_id": None, "created": False, "message": "标签名为空"}

        ensure = self._ensure_personal_label_row(guid, license_code, tag_name)
        if not ensure.get("success"):
            return {
                "success": False,
                "label_id": ensure.get("label_id"),
                "created": bool(ensure.get("created")),
                "message": ensure.get("message") or "无法解析个人标签",
            }
        label_id = ensure["label_id"]
        super_id = ensure["super_id"]
        created = bool(ensure.get("created"))

        self.contact_edit_label(
            guid,
            license_code,
            1,
            [
                {
                    "labelIdList": [label_id],
                    "labelSuperIdList": [super_id],
                    "labelOwnerList": [owner_id],
                    "userId": user_id,
                }
            ],
        )
        return {
            "success": True,
            "label_id": label_id,
            "created": created,
            "message": "已请求为客户添加该个人标签",
        }

    @staticmethod
    def _parse_new_label_id_from_edit_label_data(data: Any) -> Optional[str]:
        """从 editLabel 返回的 data 中尽量解析新建标签的 labelId。"""
        if isinstance(data, dict):
            lid = data.get("labelId") or data.get("label_id")
            if lid is not None and str(lid).strip():
                return str(lid).strip()
            return None
        if not isinstance(data, list):
            return None
        for item in data:
            if not isinstance(item, dict):
                continue
            lid = item.get("labelId") or item.get("label_id")
            if lid is not None and str(lid).strip():
                return str(lid).strip()
        return None
    
    def refresh_contact_cache(self, guid: str):
        """
        刷新联系人缓存（包括群组）
        
        Args:
            guid: 实例设备ID
        """
        with self._contact_cache_lock:
            if guid in self._contact_cache:
                del self._contact_cache[guid]
                logger.info(f"已清除联系人/群组缓存: guid={guid}")
    
    def save_contacts_to_database(
        self,
        contacts: List[Dict[str, Any]],
        config_id: int,
        contact_type: str = 'internal'
    ) -> Dict[str, int]:
        """
        保存联系人到数据库
        
        Args:
            contacts: 联系人列表
            config_id: 微信配置ID
            contact_type: 联系人类型 ('internal' 或 'external')
        
        Returns:
            包含保存统计信息的字典：{'created': 创建数量, 'updated': 更新数量, 'failed': 失败数量}
        """
        stats = {'created': 0, 'updated': 0, 'failed': 0}
        
        try:
            for contact in contacts:
                try:
                    # 获取用户ID（支持多种字段名）
                    user_id = contact.get('userId') or contact.get('acctid') or contact.get('wxid') or ''
                    if not user_id:
                        logger.warning(f"联系人缺少用户ID，跳过: {contact}")
                        stats['failed'] += 1
                        continue
                    
                    user_id = str(user_id)
                    
                    # 获取其他字段
                    nickname = contact.get('nickname') or contact.get('realName') or '未知用户'
                    real_name = contact.get('realName') or ''
                    avatar_url = contact.get('avatarUrl') or contact.get('avatar') or ''
                    mobile = contact.get('mobile') or ''
                    
                    # 查找现有联系人
                    friend = self.db.query(WeChatFriend).filter(
                        WeChatFriend.config_id == config_id,
                        WeChatFriend.wxid == user_id
                    ).first()
                    
                    if friend:
                        # 更新现有记录
                        updated = False
                        if friend.nickname != nickname:
                            friend.nickname = nickname
                            updated = True
                        if real_name and friend.remark != real_name:
                            friend.remark = real_name
                            updated = True
                        if avatar_url and friend.avatar != avatar_url:
                            friend.avatar = avatar_url
                            updated = True
                        if friend.status != 'active':
                            friend.status = 'active'
                            updated = True
                        
                        if updated:
                            self.db.commit()
                            stats['updated'] += 1
                            logger.debug(f"更新联系人: {nickname} ({user_id})")
                        else:
                            logger.debug(f"联系人无需更新: {nickname} ({user_id})")
                    else:
                        # 创建新记录
                        friend = WeChatFriend(
                            config_id=config_id,
                            wxid=user_id,
                            nickname=nickname,
                            remark=real_name if real_name else None,
                            avatar=avatar_url if avatar_url else None,
                            status='active'
                        )
                        self.db.add(friend)
                        self.db.commit()
                        self.db.refresh(friend)
                        stats['created'] += 1
                        logger.debug(f"创建联系人: {nickname} ({user_id})")
                        
                except Exception as e:
                    logger.error(f"保存联系人失败: user_id={contact.get('userId')}, error={e}", exc_info=True)
                    self.db.rollback()
                    stats['failed'] += 1
            
            logger.info(f"保存联系人完成: 类型={contact_type}, 创建={stats['created']}, 更新={stats['updated']}, 失败={stats['failed']}")
            return stats
            
        except Exception as e:
            logger.error(f"批量保存联系人失败: {e}", exc_info=True)
            self.db.rollback()
            raise
    
    def fetch_and_save_contacts(
        self,
        guid: str,
        instance: WeComThirdPartyInstance
    ) -> Dict[str, Any]:
        """
        获取联系人并保存到数据库
        
        Args:
            guid: 实例设备ID
            instance: 企业微信实例对象
        
        Returns:
            包含统计信息的字典
        """
        try:
            # 获取或创建微信配置
            config = self.get_or_create_config(instance)
            if not config:
                raise Exception("无法获取或创建微信配置")
            
            config_id = config.id
            license_code = instance.license_code
            
            logger.info(f"开始获取并保存联系人: guid={guid}, config_id={config_id}")
            
            # 获取内部联系人
            internal_contacts = []
            try:
                internal_contacts = self.get_all_internal_contacts(
                    guid=guid,
                    license_code=license_code,
                    use_cache=False  # 强制重新获取
                )
                logger.info(f"获取到内部联系人: {len(internal_contacts)} 个")
            except Exception as e:
                logger.error(f"获取内部联系人失败: {e}", exc_info=True)
            
            # 获取外部联系人
            external_contacts = []
            try:
                external_contacts = self.get_all_external_contacts(
                    guid=guid,
                    license_code=license_code,
                    use_cache=False  # 强制重新获取
                )
                logger.info(f"获取到外部联系人: {len(external_contacts)} 个")
            except Exception as e:
                logger.error(f"获取外部联系人失败: {e}", exc_info=True)
            
            # 保存内部联系人
            internal_stats = {'created': 0, 'updated': 0, 'failed': 0}
            if internal_contacts:
                try:
                    internal_stats = self.save_contacts_to_database(
                        contacts=internal_contacts,
                        config_id=config_id,
                        contact_type='internal'
                    )
                except Exception as e:
                    logger.error(f"保存内部联系人失败: {e}", exc_info=True)
            
            # 保存外部联系人
            external_stats = {'created': 0, 'updated': 0, 'failed': 0}
            if external_contacts:
                try:
                    external_stats = self.save_contacts_to_database(
                        contacts=external_contacts,
                        config_id=config_id,
                        contact_type='external'
                    )
                except Exception as e:
                    logger.error(f"保存外部联系人失败: {e}", exc_info=True)
            
            # 刷新缓存
            self.refresh_contact_cache(guid)
            
            result = {
                'internal_count': len(internal_contacts),
                'external_count': len(external_contacts),
                'internal_stats': internal_stats,
                'external_stats': external_stats
            }
            
            logger.info(f"获取并保存联系人完成: {result}")
            return result
            
        except Exception as e:
            logger.error(f"获取并保存联系人失败: {e}", exc_info=True)
            raise

