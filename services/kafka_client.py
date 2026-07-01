"""
Kafka客户端管理器
使用aiokafka异步发送消息到Kafka
"""
import asyncio
import json
import logging
import threading
import hashlib
import hmac
import base64
from typing import Optional

try:
    from aiokafka import AIOKafkaProducer
    AIOKAFKA_AVAILABLE = True
except ImportError:
    AIOKAFKA_AVAILABLE = False

from config.settings import settings

logger = logging.getLogger(__name__)


class KafkaClient:
    """Kafka客户端管理器"""
    
    _instance: Optional['KafkaClient'] = None
    _producer: Optional[AIOKafkaProducer] = None
    _initialized = False
    _background_loop: Optional[asyncio.AbstractEventLoop] = None
    _background_thread: Optional[threading.Thread] = None
    _loop_lock = threading.Lock()
    
    def __new__(cls):
        """单例模式"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        """初始化Kafka客户端"""
        if self._initialized:
            return
        
        # 初始化实例变量
        self.bootstrap_servers = None
        self.topic = None
        self.bot_id = None
        self.key = None
        self.sign_secret = None
        
        # 检查Kafka服务器配置
        if not settings.kafka_bootstrap_servers:
            logger.info("Kafka服务器地址未配置，Kafka功能将不可用")
            self._initialized = True
            return
        
        # 检查aiokafka是否可用
        if not AIOKAFKA_AVAILABLE:
            logger.warning("aiokafka库未安装，Kafka功能将不可用。请运行: pip install aiokafka")
            self._initialized = True
            return
        
        # 检查必要的配置
        if not settings.kafka_topic:
            logger.warning("Kafka主题未配置，Kafka功能将不可用")
            self._initialized = True
            return
        
        if not settings.kafka_bot_id:
            logger.warning("Kafka Bot ID未配置，Kafka功能将不可用")
            self._initialized = True
            return
        
        # 初始化配置
        self.bootstrap_servers = settings.kafka_bootstrap_servers
        self.topic = settings.kafka_topic
        self.bot_id = settings.kafka_bot_id
        self.key = settings.kafka_key
        self.sign_secret = settings.kafka_sign_secret
        
        logger.info(
            f"初始化Kafka客户端 - 服务器: {self.bootstrap_servers}, "
            f"主题: {self.topic}, Bot ID: {self.bot_id}, "
            f"签名密钥: {'已配置' if self.sign_secret else '未配置'}"
        )
        
        self._initialized = True
    
    @property
    def is_available(self) -> bool:
        """检查Kafka是否可用"""
        return (self._initialized and 
                settings.kafka_bootstrap_servers and 
                AIOKAFKA_AVAILABLE and
                settings.kafka_topic and
                settings.kafka_bot_id)
    
    def _ensure_background_loop(self):
        """确保后台事件循环和线程存在"""
        with KafkaClient._loop_lock:
            if KafkaClient._background_loop is None or not KafkaClient._background_loop.is_running():
                if KafkaClient._background_thread and KafkaClient._background_thread.is_alive():
                    return  # 线程正在运行，等待循环就绪
                
                # 创建后台线程和事件循环
                loop_ready = threading.Event()
                
                def run_background_loop():
                    """在后台线程中运行事件循环"""
                    try:
                        new_loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(new_loop)
                        KafkaClient._background_loop = new_loop
                        loop_ready.set()
                        new_loop.run_forever()
                    except Exception as e:
                        logger.error(f"后台事件循环错误: {e}", exc_info=True)
                
                KafkaClient._background_thread = threading.Thread(target=run_background_loop, daemon=True)
                KafkaClient._background_thread.start()
                loop_ready.wait(timeout=5)  # 等待循环启动
    
    def _generate_signature(self, message_data: dict) -> str:
        """
        生成消息签名
        
        签名算法（参考wsVaildator.js）:
        1. 将message_data序列化为JSON字符串
        2. 对JSON字符串计算SHA256哈希（十六进制）
        3. 使用HMAC-SHA256对哈希值进行签名，密钥为kafka_sign_secret
        4. 将签名结果编码为Base64字符串
        
        Args:
            message_data: 消息数据字典
            
        Returns:
            Base64编码的签名字符串，如果未配置密钥则返回空字符串
        """
        if not self.sign_secret:
            logger.debug("未配置Kafka签名密钥，返回空签名")
            return ""
        
        try:
            # 1. 将message_data序列化为JSON字符串
            # 注意：JavaScript的JSON.stringify不会排序键，所以Python也不应该排序
            # 这样才能与JavaScript生成的签名一致
            json_str = json.dumps(message_data, separators=(',', ':'), ensure_ascii=False)
            
            # 2. 计算SHA256哈希（十六进制）
            msg_bytes = json_str.encode('utf-8')
            msg_hash = hashlib.sha256(msg_bytes).hexdigest()
            
            # 3. 使用HMAC-SHA256对哈希值进行签名
            secret_bytes = self.sign_secret.encode('utf-8')
            hmac_obj = hmac.new(secret_bytes, msg_hash.encode('utf-8'), hashlib.sha256)
            signature_bytes = hmac_obj.digest()
            
            # 4. 将签名编码为Base64字符串
            signature_b64 = base64.b64encode(signature_bytes).decode('utf-8')
            
            logger.debug(f"生成Kafka消息签名成功")
            return signature_b64
            
        except Exception as e:
            logger.error(f"生成Kafka消息签名失败: {e}", exc_info=True)
            return ""
    
    async def _get_producer(self) -> Optional[AIOKafkaProducer]:
        """获取Kafka生产者实例"""
        if not self.is_available:
            return None
        
        if KafkaClient._producer is None:
            try:
                # 解析bootstrap_servers
                if ',' in self.bootstrap_servers:
                    servers = [s.strip() for s in self.bootstrap_servers.split(',')]
                else:
                    servers = [self.bootstrap_servers]
                
                KafkaClient._producer = AIOKafkaProducer(
                    bootstrap_servers=servers,
                    value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode('utf-8'),
                    key_serializer=lambda k: k.encode('utf-8') if k and isinstance(k, str) else (k if k else None)
                )
                
                await KafkaClient._producer.start()
                logger.info("Kafka生产者已启动")
            except Exception as e:
                logger.error(f"启动Kafka生产者失败: {e}", exc_info=True)
                KafkaClient._producer = None
        
        return KafkaClient._producer
    
    async def send_message_async(self, message_data: dict) -> bool:
        """异步发送消息到Kafka"""
        if not self.is_available:
            logger.warning("Kafka不可用，消息未发送")
            return False
        
        try:
            producer = await self._get_producer()
            if producer is None:
                logger.error("无法获取Kafka生产者实例")
                return False
            
            # 生成消息签名
            signature = self._generate_signature(message_data)
            
            # 构建Kafka消息格式（符合用户要求的格式）
            # 格式: { data: {...}, sign: "<signature>" }
            kafka_message = {
                "data": message_data,
                "sign": signature
            }
            
            # 发送消息并等待确认（value_serializer会自动将dict序列化为JSON字符串并编码为bytes）
            # key_serializer会自动处理字符串和bytes类型
            key = self.key  # key_serializer会处理编码
            record_metadata = await producer.send_and_wait(self.topic, value=kafka_message, key=key)
            
            logger.debug(
                f"消息已成功发送到Kafka - Topic: {record_metadata.topic}, "
                f"Partition: {record_metadata.partition}, Offset: {record_metadata.offset}"
            )
            return True
            
        except Exception as e:
            logger.error(f"发送消息到Kafka失败: {e}", exc_info=True)
            return False
    
    def send_message(self, message_data: dict) -> bool:
        """
        同步发送消息到Kafka（内部使用异步）
        
        使用持久化的后台事件循环来发送消息，确保producer始终在正确的循环中运行。
        """
        if not self.is_available:
            logger.warning("Kafka不可用，消息未发送")
            return False
        
        try:
            # 确保后台事件循环存在
            self._ensure_background_loop()
            
            if KafkaClient._background_loop is None:
                logger.error("无法创建后台事件循环")
                return False
            
            # 在后台循环中运行异步任务
            try:
                future = asyncio.run_coroutine_threadsafe(
                    self.send_message_async(message_data),
                    KafkaClient._background_loop
                )
                result = future.result(timeout=30)  # 最多等待30秒
                return result if result is not None else False
            except asyncio.TimeoutError:
                logger.error("发送Kafka消息超时（30秒）")
                return False
            except Exception as e:
                logger.error(f"发送消息到Kafka失败: {e}", exc_info=True)
                return False
            
        except Exception as e:
            logger.error(f"发送消息到Kafka失败: {e}", exc_info=True)
            return False
    
    async def close(self):
        """关闭Kafka生产者"""
        if KafkaClient._producer:
            try:
                await KafkaClient._producer.stop()
                logger.info("Kafka生产者已关闭")
            except Exception as e:
                logger.error(f"关闭Kafka生产者失败: {e}", exc_info=True)
            finally:
                KafkaClient._producer = None


# 全局Kafka客户端实例
kafka_client = KafkaClient()

