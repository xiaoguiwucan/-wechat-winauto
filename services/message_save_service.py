"""
消息保存服务
处理微信群组消息的保存逻辑
"""
import os
import csv
import json
import time
import asyncio
from typing import Dict, List, Optional, Any
from datetime import datetime
from pathlib import Path
import threading
import logging
from sqlalchemy.orm import Session

from models.wechat_group import WeChatGroup, WeChatMessage
from database.base import SessionLocal
from schemas.wechat import MessageCreate
from schemas.keyword import KeywordSearchRequest
from services.keyword_service import KeywordService
from services.kafka_client import kafka_client
from config.settings import settings
from utils.datetime_utc import format_local_datetime

logger = logging.getLogger(__name__)


class MessageSaveService:
    """消息保存服务"""
    
    def __init__(self):
        logger.info("初始化 MessageSaveService")
        self.file_cache: Dict[str, List[Dict[str, Any]]] = {}
        self.last_write_time: Dict[str, float] = {}
        self.cache_lock = threading.Lock()
        # 不再在 __init__ 中用 next(get_db()) 持有连接，改为在 should_save_message 中按需创建 session
        # 确保消息保存目录存在
        self.message_save_dir = Path("自动保存的消息文件")
        self.message_save_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"消息保存目录: {self.message_save_dir.absolute()}")
        logger.info("MessageSaveService 初始化完成")
        
    def should_save_message(self, group: WeChatGroup, message_content: str) -> bool:
        """判断是否应该保存消息"""
        logger.debug(f"检查是否应该保存消息 - 群组: {group.group_name}, 消息长度: {len(message_content)}")
        logger.debug(f"群组配置 - message_save_enabled: {group.message_save_enabled}, message_save_type: {group.message_save_type}, message_save_scope: {group.message_save_scope}")
        
        if not group.message_save_enabled:
            logger.debug(f"群组 {group.group_name} 消息保存功能已禁用")
            return False
        
        if group.message_save_type == "none":
            logger.debug(f"群组 {group.group_name} 消息保存类型为 none")
            return False
        
        if group.message_save_scope == "keyword_only":
            logger.debug(f"群组 {group.group_name} 使用关键词匹配模式，开始搜索关键词")
            search_request = KeywordSearchRequest(
                text=message_content,
                limit=1,
                enabled_only=True
            )
            logger.debug(f"关键词搜索请求: {search_request}")
            db = SessionLocal()
            try:
                keyword_service = KeywordService(db)
                matches = keyword_service.search_text(search_request)
            finally:
                db.close()
            logger.debug(f"关键词匹配结果: {matches}")
            if not matches or len(matches) == 0:
                logger.debug(f"群组 {group.group_name} 消息未匹配任何关键词，不保存")
                return False
            else:
                logger.debug(f"群组 {group.group_name} 消息匹配关键词，将保存")
        
        logger.debug(f"群组 {group.group_name} 消息符合保存条件")
        return True
    
    def save_message(self, group: WeChatGroup, message_data: MessageCreate, 
                    is_keyword_match: bool = False) -> bool:
        """保存消息"""
        logger.info(f"开始保存消息 - 群组: {group.group_name}, 发送者: {message_data.sender_name}, 消息类型: {message_data.message_type}")
        logger.debug(f"消息详情 - ID: {message_data.chat_id}, 时间: {message_data.timestamp}, 内容长度: {len(message_data.content)}")
        logger.debug(f"关键词匹配状态: {is_keyword_match}")
        
        try:
            if not self.should_save_message(group, message_data.content):
                logger.info(f"群组 {group.group_name} 消息不符合保存条件，跳过保存")
                return False
            
            logger.info(f"群组 {group.group_name} 消息符合保存条件，开始保存")
            
            if group.message_save_type == "database":
                logger.debug(f"使用数据库保存模式保存消息到群组 {group.group_name}")
                result = self._save_to_database(group, message_data)
                logger.info(f"数据库保存结果: {result}")
                return result
            elif group.message_save_type == "file":
                logger.debug(f"使用文件保存模式保存消息到群组 {group.group_name}")
                result = self._save_to_file(group, message_data)
                logger.info(f"文件保存结果: {result}")
                return result
            elif group.message_save_type == "kafka":
                logger.debug(f"使用Kafka保存模式保存消息到群组 {group.group_name}")
                result = self._save_to_kafka(group, message_data)
                logger.info(f"Kafka保存结果: {result}")
                return result
            else:
                logger.warning(f"群组 {group.group_name} 未知的消息保存类型: {group.message_save_type}")
                return False
        except Exception as e:
            logger.error(f"保存消息失败 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
            return False
    
    def _save_to_database(self, group: WeChatGroup, message_data: MessageCreate) -> bool:
        """保存消息到数据库（使用 SessionLocal 并 finally close，避免 next(get_db()) 泄漏连接）"""
        logger.debug(f"开始保存消息到数据库 - 群组: {group.group_name}")
        db = None
        try:
            db = SessionLocal()
            logger.debug(f"获取数据库连接成功")
            
            # 创建消息记录
            message_id = f"{message_data.chat_id}_{int(message_data.timestamp.timestamp())}"
            logger.debug(f"生成消息ID: {message_id}")
            
            message = WeChatMessage(
                config_id=group.config_id,
                message_id=message_id,
                sender_id=message_data.sender_id or '',
                sender_name=message_data.sender_name or '',
                receiver_id=message_data.chat_id,
                message_type=message_data.message_type.value,
                content=message_data.content,
                direction=message_data.direction.value,
                group_id=message_data.chat_id, # group.group_id,
                timestamp=message_data.timestamp,
                processed=False,
                auto_reply=False,
                status='sent'
            )
            
            logger.debug(f"创建消息记录对象: {message}")
            db.add(message)
            logger.debug("消息记录已添加到数据库会话")
            
            db.commit()
            logger.info(f"消息已成功保存到数据库，消息ID: {message.id}")
            
            # 更新群组统计信息
            logger.debug(f"更新群组统计信息 - 原消息数量: {group.message_count}")
            group.message_count += 1
            group.last_message_time = message.timestamp
            logger.debug(f"更新后消息数量: {group.message_count}, 最后消息时间: {group.last_message_time}")
            
            db.commit()
            logger.info(f"群组统计信息更新成功")
            
            return True
            
        except Exception as e:
            logger.error(f"保存消息到数据库失败 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
            if db:
                db.rollback()
                logger.debug("数据库事务已回滚")
            return False
        finally:
            if db:
                db.close()
                logger.debug("数据库连接已关闭")
    
    def _save_to_file(self, group: WeChatGroup, message_data: MessageCreate) -> bool:
        """保存消息到文件"""
        logger.debug(f"开始保存消息到文件 - 群组: {group.group_name}")
        try:
            # 生成文件名
            filename = self._get_filename(group)
            filepath = self.message_save_dir / filename
            logger.debug(f"生成文件名: {filename}, 完整路径: {filepath.absolute()}")
            
            # 准备消息数据
            message_record = {
                'timestamp': format_local_datetime(message_data.timestamp),
                'sender_id': message_data.sender_id or '',
                'sender_name': message_data.sender_name or '',
                'message_type': message_data.message_type.value,
                'content': message_data.content
            }
            logger.debug(f"准备消息记录: {message_record}")
            
            # 添加到缓存并检查是否需要写入文件
            should_flush = False
            with self.cache_lock:
                logger.debug(f"获取缓存锁，开始处理缓存")
                if filename not in self.file_cache:
                    logger.debug(f"文件 {filename} 的缓存不存在，创建新缓存")
                    self.file_cache[filename] = []
                    self.last_write_time[filename] = 0
                
                self.file_cache[filename].append(message_record)
                logger.debug(f"消息已添加到缓存，当前缓存大小: {len(self.file_cache[filename])}")
                
                # 检查是否需要写入文件
                cache_size = len(self.file_cache[filename])
                cache_age = time.time() - self.last_write_time[filename]
                logger.debug(f"缓存检查 - 大小: {cache_size}, 年龄: {cache_age:.2f}秒, 阈值: {group.message_save_cache_size}/{group.message_save_cache_timeout}")
                
                if (cache_size >= group.message_save_cache_size or 
                    cache_age >= group.message_save_cache_timeout):
                    should_flush = True
                    logger.info(f"触发文件写入条件，将在锁外刷新缓存到文件: {filename}")
                else:
                    logger.debug(f"缓存未达到写入条件，继续累积")
            
            # 在锁外执行文件写入操作
            if should_flush:
                self._flush_cache_to_file(filename, filepath)
            
            logger.debug(f"消息已成功添加到文件缓存: {filename}")
            return True
            
        except Exception as e:
            logger.error(f"保存消息到文件失败 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
            return False
    
    def _save_to_kafka(self, group: WeChatGroup, message_data: MessageCreate) -> bool:
        """保存消息到Kafka（同步方法，内部会智能选择同步或异步发送）"""
        logger.debug(f"开始保存消息到Kafka - 群组: {group.group_name}")
        
        # 检查Kafka是否可用
        if not kafka_client.is_available:
            logger.warning(f"Kafka不可用，无法保存消息到Kafka - 群组: {group.group_name}")
            return False
        
        try:
            # 获取当前时间戳（毫秒级）- 这是消息入队前的时间戳
            timestamp_ms = int(time.time() * 1000)
            
            # 消息发送时间戳（毫秒级）
            msg_send_time_ms = int(message_data.timestamp.timestamp() * 1000)
            
            # 只保留文字内容，图片等非文字消息不处理
            msg_content = message_data.content if message_data.message_type.value == "text" else ""
            
            # 如果消息类型不是文本且没有内容，跳过发送
            if message_data.message_type.value != "text" and not msg_content:
                logger.debug(f"非文本消息且无文字内容，跳过Kafka发送 - 群组: {group.group_name}, 消息类型: {message_data.message_type.value}")
                return True
            
            # 按照用户指定的格式构建消息数据
            kafka_message_data = {
                "timeStamp": timestamp_ms,  # 毫秒级时间戳，消息入队前生成
                "groupId": group.group_id,
                "group": group.group_name,
                "msgSendTime": msg_send_time_ms,  # 消息发送时间戳（毫秒）
                "senderName": message_data.sender_name or "",
                "role": "WECHATBOT",
                "botId": settings.kafka_bot_id or "",
                "msg": msg_content
            }
            
            logger.debug(f"准备发送Kafka消息 - 群组: {group.group_name}")
            logger.debug(f"Kafka消息数据: {json.dumps(kafka_message_data, ensure_ascii=False, indent=2)}")
            
            # 优先使用异步方法（性能更好），但需要确保后台循环存在
            from services.kafka_client import KafkaClient
            
            # 确保后台循环存在
            kafka_client._ensure_background_loop()
            
            if KafkaClient._background_loop and KafkaClient._background_loop.is_running():
                # 使用异步方法，在后台循环中运行（更高效）
                future = asyncio.run_coroutine_threadsafe(
                    kafka_client.send_message_async(kafka_message_data),
                    KafkaClient._background_loop
                )
                
                # 在后台线程中异步检查结果（非阻塞）
                def check_result():
                    try:
                        result = future.result(timeout=10)
                        if result:
                            logger.debug(f"Kafka异步发送成功 - 群组: {group.group_name}")
                        else:
                            logger.warning(f"Kafka异步发送失败 - 群组: {group.group_name}")
                    except Exception as e:
                        logger.error(f"Kafka异步发送异常 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
                
                # 在后台线程中检查结果，不阻塞当前调用
                threading.Thread(target=check_result, daemon=True).start()
                
                # 立即返回True，消息在后台异步发送
                logger.debug(f"已提交Kafka异步发送任务 - 群组: {group.group_name}")
                return True
            else:
                # 后台循环不可用，使用同步方法
                logger.debug(f"后台循环不可用，使用同步方法发送 - 群组: {group.group_name}")
                result = kafka_client.send_message(kafka_message_data)
                
                if result:
                    logger.info(f"消息已成功发送到Kafka - 群组: {group.group_name}, 消息类型: {message_data.message_type.value}")
                else:
                    logger.error(f"发送消息到Kafka失败 - 群组: {group.group_name}")
                
                return result
            
        except Exception as e:
            logger.error(f"保存消息到Kafka失败 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
            return False
    
    def _get_filename(self, group: WeChatGroup) -> str:
        """获取文件名"""
        logger.debug(f"生成文件名 - 群组: {group.group_name}")
        
        if group.message_save_filename:
            # 用户指定的文件名
            filename = group.message_save_filename
            if not filename.endswith('.csv'):
                filename += '.csv'
            logger.debug(f"使用用户指定文件名: {filename}")
            return filename
        else:
            # 使用群组/私聊名称生成文件名
            safe_name = self._sanitize_filename(group.group_name)
            filename = f"{safe_name}.csv"
            logger.debug(f"使用群组/私聊名称生成文件名: {filename}")
            return filename
    
    def _sanitize_filename(self, filename: str) -> str:
        """清理文件名，移除不能用作文件名的字符"""
        logger.debug(f"清理文件名: {filename}")
        original_name = filename
        
        # Windows文件名不能包含的字符
        invalid_chars = r'<>:"/\|?*'
        for char in invalid_chars:
            filename = filename.replace(char, '_')
        
        # 移除前后空格和点
        filename = filename.strip(' .')
        
        # 如果文件名为空，使用默认名称
        if not filename:
            filename = "wechat_group"
        
        if original_name != filename:
            logger.debug(f"文件名已清理: '{original_name}' -> '{filename}'")
        else:
            logger.debug(f"文件名无需清理: {filename}")
        
        return filename
    
    def _flush_cache_to_file(self, filename: str, filepath: Path) -> None:
        """将缓存写入文件"""
        logger.info(f"开始刷新缓存到文件: {filename}")
        messages = []
        logger.info(f"缓存文件： {self.file_cache[filename]}")
        
        try:
            # 一次性获取锁，取出消息后立即释放
            with self.cache_lock:
                logger.info(f"开始cache_lock {self.file_cache[filename]}")
                if filename not in self.file_cache or not self.file_cache[filename]:
                    logger.debug(f"文件 {filename} 的缓存为空，无需写入")
                    return
                logger.info(f"开始取出消息 {self.file_cache[filename]}")
                messages = self.file_cache[filename].copy()
                logger.info(f"取出消息 {messages}")
                self.file_cache[filename] = []
                self.last_write_time[filename] = time.time()
                logger.debug(f"从缓存中取出 {len(messages)} 条消息，清空缓存")
            
            # 在锁外执行文件写入操作
            # 检查文件是否存在，如果不存在则创建并写入表头
            file_exists = filepath.exists()
            logger.debug(f"文件 {filepath} 存在状态: {file_exists}")
            
            with open(filepath, 'a', newline='', encoding='utf-8-sig') as csvfile:
                fieldnames = ['timestamp', 'sender_id', 'sender_name', 'message_type', 
                             'content']
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                
                if not file_exists:
                    logger.debug(f"文件不存在，写入CSV表头: {fieldnames}")
                    writer.writeheader()
                
                logger.debug(f"开始写入 {len(messages)} 条消息记录")
                writer.writerows(messages)
            
            logger.info(f"成功将 {len(messages)} 条消息写入文件: {filepath}")
            
        except Exception as e:
            logger.error(f"写入文件失败 - 文件: {filename}, 错误: {e}", exc_info=True)
            # 如果写入失败，将消息重新放回缓存
            logger.warning(f"写入失败，将 {len(messages)} 条消息重新放回缓存")
            with self.cache_lock:
                if filename not in self.file_cache:
                    self.file_cache[filename] = []
                self.file_cache[filename].extend(messages)
                logger.debug(f"消息已重新放回缓存，当前缓存大小: {len(self.file_cache[filename])}")
    
    def flush_all_caches(self) -> None:
        """刷新所有缓存到文件"""
        logger.info("开始刷新所有缓存到文件")
        try:
            # 一次性获取锁，获取所有文件名后立即释放
            with self.cache_lock:
                filenames = list(self.file_cache.keys())
            
            logger.info(f"发现 {len(filenames)} 个缓存文件需要刷新: {filenames}")
            
            # 在锁外逐个刷新缓存
            for filename in filenames:
                logger.debug(f"刷新缓存文件: {filename}")
                filepath = self.message_save_dir / filename
                self._flush_cache_to_file(filename, filepath)
                
            logger.info("所有缓存刷新完成")
                
        except Exception as e:
            logger.error(f"刷新所有缓存失败: {e}", exc_info=True)
    
    def get_save_stats(self) -> Dict[str, Any]:
        """获取保存统计信息"""
        logger.debug("获取保存统计信息")
        
        # 一次性获取锁，复制数据后立即释放
        with self.cache_lock:
            stats = {
                'total_cached_files': len(self.file_cache),
                'total_cached_messages': sum(len(messages) for messages in self.file_cache.values()),
                'cached_files': {}
            }
            
            for filename, messages in self.file_cache.items():
                stats['cached_files'][filename] = {
                    'message_count': len(messages),
                    'last_write_time': self.last_write_time.get(filename, 0)
                }
        
        logger.debug(f"统计信息: {stats}")
        return stats


# 全局实例
logger.info("创建 MessageSaveService 全局实例")
message_save_service = MessageSaveService()
logger.info("MessageSaveService 全局实例创建完成")
