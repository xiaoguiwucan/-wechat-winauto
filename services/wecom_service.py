"""
企业微信业务服务

提供企业微信API的封装和业务逻辑处理。
"""

import logging
import time
import threading
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
import requests
from sqlalchemy.orm import Session

from utils.config_manager import get_config_manager, ConfigCategory
from utils.CorpApi import CorpApi, ApiException
from schemas.wecom import WeComSystemConfigInDB, WeComSystemConfigUpdate

logger = logging.getLogger(__name__)

# 配置键名
CORPID_KEY = "corpid"
CORPSECRET_KEY = "corpsecret"
AGENT_ID_KEY = "agentId"
ENCODING_AES_KEY = "encodingAESKey"

# 企业微信系统配置默认值
WECOM_SYSTEM_CONFIG_DEFAULTS = {
    "corpid": None,
    "corpsecret": None,
    "agentId": None,
    "encodingAESKey": None
}


class AccessTokenCache:
    """访问令牌缓存管理器"""
    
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
        """设置令牌和过期时间
        
        Args:
            token: 访问令牌
            expires_in: 有效期（秒）
        """
        with self._lock:
            self._token = token
            self._expires_at = datetime.now() + timedelta(seconds=expires_in)
            logger.info(f"企业微信访问令牌已缓存，过期时间: {self._expires_at}")
    
    def clear(self):
        """清除缓存的令牌"""
        with self._lock:
            self._token = None
            self._expires_at = None
            logger.info("企业微信访问令牌缓存已清除")
    
    def is_valid(self) -> bool:
        """检查缓存的令牌是否有效"""
        return self.get_token() is not None


class WeComService:
    """企业微信服务"""
    
    # 企业微信API基础URL
    API_BASE_URL = "https://qyapi.weixin.qq.com/cgi-bin"
    
    def __init__(self, db: Session):
        """初始化企业微信服务
        
        Args:
            db: 数据库会话
        """
        self.db = db
        self.config_manager = get_config_manager(db)
        self._token_cache = AccessTokenCache()
        self._corp_api: Optional[CorpApi] = None
    
    def _get_corpid(self) -> Optional[str]:
        """从配置中获取企业ID"""
        corpid = self.config_manager.get_config(CORPID_KEY)
        if not corpid:
            logger.warning("未配置企业微信 corpid")
        return corpid
    
    def _get_corpsecret(self) -> Optional[str]:
        """从配置中获取应用密钥"""
        corpsecret = self.config_manager.get_config(CORPSECRET_KEY)
        if not corpsecret:
            logger.warning("未配置企业微信 corpsecret")
        return corpsecret
    
    def is_enabled(self) -> bool:
        """检查企业微信功能是否启用
        
        企业微信如果配置了corpid和corpsecret，就认为是启用的
        """
        corpid = self._get_corpid()
        corpsecret = self._get_corpsecret()
        return bool(corpid and corpsecret)
    
    def _get_corp_api(self) -> Optional[CorpApi]:
        """获取或创建 CorpApi 实例
        
        Returns:
            CorpApi 实例，如果配置不完整则返回 None
        """
        corpid = self._get_corpid()
        corpsecret = self._get_corpsecret()
        
        if not corpid or not corpsecret:
            return None
        
        # 如果已有实例，检查配置是否变化
        if self._corp_api:
            if self._corp_api.corpid == corpid and self._corp_api.secret == corpsecret:
                return self._corp_api
            else:
                # 配置已更改，创建新实例
                logger.info("企业微信配置已更改，重新创建 CorpApi 实例")
                self._token_cache.clear()
        
        # 创建新的 CorpApi 实例
        self._corp_api = CorpApi(corpid, corpsecret)
        return self._corp_api
    
    def get_access_token(self, force_refresh: bool = False) -> Optional[str]:
        """获取访问令牌
        
        获取企业微信API访问令牌。优先从缓存获取，如果缓存过期或不存在，
        则使用 CorpApi 从企业微信服务器请求新令牌。
        
        Args:
            force_refresh: 是否强制刷新令牌，忽略缓存
        
        Returns:
            访问令牌字符串，获取失败返回 None
        
        注意:
            - 令牌有效期为7200秒（2小时）
            - 为避免频繁请求，令牌会被缓存
            - 缓存令牌会提前5分钟过期，避免使用过期令牌
            - 请勿将access_token返回给前端
        """
        # 检查是否启用
        if not self.is_enabled():
            logger.warning("企业微信功能未启用")
            return None
        
        # 如果不强制刷新，先尝试从缓存获取
        if not force_refresh:
            cached_token = self._token_cache.get_token()
            if cached_token:
                logger.debug("使用缓存的企业微信访问令牌")
                return cached_token
        
        # 获取 CorpApi 实例
        corp_api = self._get_corp_api()
        if not corp_api:
            logger.error("企业微信认证信息不完整，无法获取访问令牌")
            return None
        
        # 使用 CorpApi 获取访问令牌
        try:
            logger.info("正在从企业微信服务器获取访问令牌...")
            
            if force_refresh:
                # 强制刷新，清除 CorpApi 内部缓存
                corp_api.access_token = None
                corp_api.refreshAccessToken()
            
            access_token = corp_api.getAccessToken()
            
            if not access_token:
                logger.error("CorpApi 返回的访问令牌为空")
                return None
            
            # 缓存令牌（默认有效期7200秒）
            expires_in = 7200
            self._token_cache.set_token(access_token, expires_in)
            logger.info(f"成功获取企业微信访问令牌，有效期: {expires_in}秒")
            
            return access_token
            
        except ApiException as e:
            logger.error(f"获取企业微信访问令牌失败: errcode={e.errCode}, errmsg={e.errMsg}")
            return None
        except Exception as e:
            logger.error(f"获取企业微信访问令牌时发生未知错误: {e}", exc_info=True)
            return None
    
    def ensure_access_token(self) -> Optional[str]:
        """确保获取有效的访问令牌
        
        这是 get_access_token 的别名方法，提供更语义化的接口。
        在调用其他企业微信API前，建议使用此方法确保令牌有效。
        
        Returns:
            访问令牌字符串，获取失败返回 None
        """
        return self.get_access_token(force_refresh=False)
    
    def refresh_access_token(self) -> Optional[str]:
        """刷新访问令牌
        
        强制从企业微信服务器获取新令牌，忽略缓存。
        
        Returns:
            访问令牌字符串，获取失败返回 None
        """
        logger.info("强制刷新企业微信访问令牌")
        return self.get_access_token(force_refresh=True)
    
    def clear_token_cache(self):
        """清除令牌缓存
        
        在修改企业ID或应用密钥后，应调用此方法清除旧令牌缓存。
        """
        self._token_cache.clear()
    
    def get_token_status(self) -> Dict[str, Any]:
        """获取令牌状态信息
        
        Returns:
            包含令牌状态的字典，包括是否有效、过期时间等
        """
        is_valid = self._token_cache.is_valid()
        status = {
            "is_valid": is_valid,
            "is_enabled": self.is_enabled(),
            "has_corpid": bool(self._get_corpid()),
            "has_corpsecret": bool(self._get_corpsecret())
        }
        
        if is_valid and self._token_cache._expires_at:
            status["expires_at"] = self._token_cache._expires_at.isoformat()
            remaining = (self._token_cache._expires_at - datetime.now()).total_seconds()
            status["remaining_seconds"] = max(0, int(remaining))
        
        return status
    
    def test_connection(self) -> Dict[str, Any]:
        """测试企业微信连接
        
        尝试获取访问令牌以测试配置是否正确。
        
        Returns:
            测试结果字典，包含成功状态和相关信息
        """
        result = {
            "success": False,
            "message": "",
            "details": {}
        }
        
        # 检查是否启用
        if not self.is_enabled():
            result["message"] = "企业微信功能未启用"
            return result
        
        # 检查配置
        if not self._get_corpid():
            result["message"] = "未配置企业ID (corpid)"
            return result
        
        if not self._get_corpsecret():
            result["message"] = "未配置应用密钥 (corpsecret)"
            return result
        
        # 尝试获取令牌
        token = self.get_access_token(force_refresh=True)
        
        if token:
            result["success"] = True
            result["message"] = "企业微信连接测试成功"
            result["details"] = self.get_token_status()
        else:
            result["message"] = "无法获取访问令牌，请检查企业ID和应用密钥是否正确"
        
        return result
    
    def get_system_config(self) -> Optional[WeComSystemConfigInDB]:
        """获取企业微信系统配置"""
        try:
            # 定义企业微信配置的默认值
            default_config = WECOM_SYSTEM_CONFIG_DEFAULTS.copy()
            
            # 从统一配置系统获取配置值
            config_data = {}
            for key, default_value in default_config.items():
                config_key = f"wecom.{key}"
                value = self.config_manager.get_config(config_key, default_value)
                config_data[key] = value
            
            # 创建配置对象
            config = WeComSystemConfigInDB(
                id=1,  # 使用固定ID，因为企业微信系统配置通常只有一条记录
                created_at=datetime.utcnow().isoformat(),
                updated_at=datetime.utcnow().isoformat(),
                **config_data
            )
            
            return config
        except Exception as e:
            logger.error(f"获取企业微信系统配置失败: {e}")
            return None
    
    def update_system_config(self, config_data: WeComSystemConfigUpdate) -> Optional[WeComSystemConfigInDB]:
        """更新企业微信系统配置"""
        try:
            # 获取更新数据
            update_data = config_data.dict(exclude_unset=True)
            
            # 更新每个配置项
            for field, value in update_data.items():
                config_key = f"wecom.{field}"
                success = self.config_manager.set_config(
                    key=config_key,
                    value=value,
                    user_id=1,  # 使用系统用户ID
                    reason=f"更新企业微信系统配置: {field}"
                )
                if not success:
                    logger.error(f"更新配置失败: {config_key}")
                    return None
            
            # 如果更新了corpid或corpsecret，清除令牌缓存
            if 'corpid' in update_data or 'corpsecret' in update_data:
                self.clear_token_cache()
                self._corp_api = None  # 重置CorpApi实例
                logger.info("企业微信认证信息已更新，已清除令牌缓存")
            
            # 返回更新后的配置
            return self.get_system_config()
            
        except Exception as e:
            logger.error(f"更新企业微信系统配置失败: {e}")
            raise


# 全局服务实例缓存（可选，用于单例模式）
_wecom_service_instance: Optional[WeComService] = None
_instance_lock = threading.Lock()


def get_wecom_service(db: Session) -> WeComService:
    """获取企业微信服务实例
    
    使用单例模式，确保令牌缓存在整个应用中共享。
    
    Args:
        db: 数据库会话
    
    Returns:
        企业微信服务实例
    """
    global _wecom_service_instance
    
    # 注意：这里的单例实现比较简单，在生产环境中可能需要考虑
    # 多进程、多线程等场景下的更复杂的缓存策略
    with _instance_lock:
        if _wecom_service_instance is None:
            _wecom_service_instance = WeComService(db)
        else:
            # 更新数据库会话
            _wecom_service_instance.db = db
            _wecom_service_instance.config_manager = get_config_manager(db)
        
        return _wecom_service_instance





