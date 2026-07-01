"""
队列处理服务 - 集成到主程序中
"""
import asyncio
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from models.wechat_group import BroadcastMessageQueue

logger = logging.getLogger(__name__)


class QueueProcessorService:
    """队列处理服务类 - 集成到主程序"""
    
    def __init__(self, db: Session):
        self.db = db
        from services.unified_broadcast_service import UnifiedBroadcastService
        self.broadcast_service = UnifiedBroadcastService(db)
        self.running = False
        self.process_interval = 10  # 处理间隔（秒）
        self._processor_thread = None
        self._stop_event = threading.Event()
    
    def start_background_processing(self):
        """启动后台队列处理（非阻塞）"""
        if self.running:
            logger.warning("队列处理服务已在运行")
            return
        
        self.running = True
        self._stop_event.clear()
        
        # 在后台线程中启动处理
        self._processor_thread = threading.Thread(
            target=self._background_processing_loop,
            daemon=True,
            name="QueueProcessor"
        )
        self._processor_thread.start()
        
        logger.info("队列处理服务已在后台启动")
    
    def stop_background_processing(self):
        """停止后台队列处理"""
        if not self.running:
            return
        
        logger.info("正在停止队列处理服务...")
        self.running = False
        self._stop_event.set()
        
        if self._processor_thread and self._processor_thread.is_alive():
            self._processor_thread.join(timeout=5)
            if self._processor_thread.is_alive():
                logger.warning("队列处理线程未能在5秒内停止")
        
        logger.info("队列处理服务已停止")
    
    def _background_processing_loop(self):
        """后台处理循环"""
        logger.info("队列处理线程已启动")
        
        try:
            while self.running and not self._stop_event.is_set():
                try:
                    self._process_pending_items()
                    # 使用事件等待，支持优雅停止
                    if self._stop_event.wait(self.process_interval):
                        break
                except Exception as e:
                    logger.error(f"队列处理循环异常: {str(e)}")
                    time.sleep(5)  # 异常后等待5秒再继续
                    
        except Exception as e:
            logger.error(f"队列处理线程异常: {str(e)}")
        finally:
            logger.info("队列处理线程已退出")
    
    def _process_pending_items(self):
        """处理待发送的消息"""
        from core.license_guard import require_worker_capability
        if not require_worker_capability("queue_processor._process_pending_items"):
            return
        try:
            # 获取待处理的消息
            pending_items = self._get_pending_items()
            
            if not pending_items:
                return
            
            logger.info(f"找到 {len(pending_items)} 条待处理消息")
            
            for item in pending_items:
                if not self.running or self._stop_event.is_set():
                    break
                    
                try:
                    # 检查是否到了发送时间
                    if self._should_process_item(item):
                        self._process_single_item(item)
                    else:
                        logger.debug(f"消息 {item['id']} 还未到发送时间")
                        
                except Exception as e:
                    logger.error(f"处理消息 {item['id']} 失败: {str(e)}")
                    self._mark_item_failed(item, str(e))
                    
        except Exception as e:
            logger.error(f"获取待处理消息失败: {str(e)}")
    
    def _get_pending_items(self) -> List[Dict[str, Any]]:
        """获取待处理的消息"""
        try:
            result = self.broadcast_service.get_queue_items(status="pending", limit=50)
            if result.get("code") == 200:
                return result.get("data", [])
            else:
                logger.error(f"获取待处理消息失败: {result.get('message')}")
                return []
        except Exception as e:
            logger.error(f"查询待处理消息失败: {str(e)}")
            return []
    
    def _should_process_item(self, item: Dict[str, Any]) -> bool:
        """检查消息是否应该被处理"""
        now = datetime.now()  # 使用本地时间，与scheduler_service保持一致
        
        # 如果消息已经过期，直接处理
        scheduled_time_str = item.get('scheduled_time')
        if scheduled_time_str:
            if isinstance(scheduled_time_str, str):
                # 解析时间字符串，统一为本地时间
                if scheduled_time_str.endswith('Z'):
                    # UTC时间，转换为本地时间
                    scheduled_time = datetime.fromisoformat(scheduled_time_str[:-1]).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
                elif '+' in scheduled_time_str or '-' in scheduled_time_str[10:]:
                    # 有时区信息，转换为本地时间
                    scheduled_time = datetime.fromisoformat(scheduled_time_str).astimezone().replace(tzinfo=None)
                else:
                    # 没有时区信息，假设是本地时间
                    scheduled_time = datetime.fromisoformat(scheduled_time_str)
            else:
                scheduled_time = scheduled_time_str
                # 确保scheduled_time是naive datetime对象
                if hasattr(scheduled_time, 'tzinfo') and scheduled_time.tzinfo is not None:
                    scheduled_time = scheduled_time.replace(tzinfo=None)
            
            if scheduled_time <= now:
                return True
        
        # 如果消息时间还没到，跳过
        return False
    
    def _process_single_item(self, item: Dict[str, Any]):
        """处理单个消息项"""
        try:
            logger.info(f"开始处理消息 {item['id']}")
            
            # 调用统一服务处理队列项
            result = self.broadcast_service.process_queue_item(item['id'])
            
            if result.get("code") == 200:
                logger.info(f"消息 {item['id']} 处理成功")
            else:
                logger.error(f"消息 {item['id']} 处理失败: {result.get('message')}")
                
        except Exception as e:
            logger.error(f"处理消息 {item['id']} 异常: {str(e)}")
            self._mark_item_failed(item, str(e))
    
    def _mark_item_failed(self, item: Dict[str, Any], error_message: str):
        """标记消息为失败状态"""
        try:
            # 这里需要更新队列项的状态
            # 由于我们使用统一服务，这里暂时只记录日志
            logger.error(f"消息 {item['id']} 标记为失败: {error_message}")
            
        except Exception as e:
            logger.error(f"标记消息失败状态时出错: {str(e)}")
    
    def get_queue_status(self) -> Dict[str, Any]:
        """获取队列状态"""
        try:
            # 获取队列统计信息
            pending_result = self.broadcast_service.get_queue_items(status="pending")
            processing_result = self.broadcast_service.get_queue_items(status="processing")
            completed_result = self.broadcast_service.get_queue_items(status="completed")
            failed_result = self.broadcast_service.get_queue_items(status="failed")
            
            total_pending = len(pending_result.get("data", [])) if pending_result.get("code") == 200 else 0
            total_processing = len(processing_result.get("data", [])) if processing_result.get("code") == 200 else 0
            total_completed = len(completed_result.get("data", [])) if completed_result.get("code") == 200 else 0
            total_failed = len(failed_result.get("data", [])) if failed_result.get("code") == 200 else 0
            
            return {
                "status": "running" if self.running else "stopped",
                "thread_alive": self._processor_thread.is_alive() if self._processor_thread else False,
                "total_pending": total_pending,
                "total_processing": total_processing,
                "total_completed": total_completed,
                "total_failed": total_failed,
                "last_check": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"获取队列状态失败: {str(e)}")
            return {
                "status": "error",
                "error": str(e)
            }
    
    def clear_completed_items(self, days: int = 7) -> Dict[str, Any]:
        """清理已完成的消息（保留指定天数）"""
        try:
            # 这里需要实现清理逻辑
            # 由于我们使用统一服务，这里暂时只记录日志
            logger.info(f"清理已完成消息功能待实现，保留天数: {days}")
            
            return {
                "success": True,
                "message": "清理功能待实现",
                "deleted_count": 0
            }
            
        except Exception as e:
            logger.error(f"清理已完成消息失败: {str(e)}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def is_running(self) -> bool:
        """检查服务是否正在运行"""
        return self.running and self._processor_thread and self._processor_thread.is_alive()

