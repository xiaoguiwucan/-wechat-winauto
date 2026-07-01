"""
定时发送管理服务
"""
import logging
import time
from typing import Optional

from sqlalchemy.exc import InvalidRequestError, OperationalError
from sqlalchemy.orm import Session

from database.base import SessionLocal
from models.external_api_config import ExternalApiConfig
from models.wechat_group import BroadcastConfig
from services.queue_processor_service import QueueProcessorService
from services.scheduler_service import SchedulerService
from services.unified_broadcast_service import UnifiedBroadcastService

logger = logging.getLogger(__name__)


class ScheduleManageService:
    """定时发送管理服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.queue_processor: Optional[QueueProcessorService] = None
        self.broadcast_service: Optional[UnifiedBroadcastService] = None
        self.scheduler_service: Optional[SchedulerService] = None
        self._initialized = False
    
    def initialize(self):
        """初始化定时发送管理服务"""
        if self._initialized:
            logger.warning("定时发送管理服务已经初始化")
            return
        
        try:
            logger.info("正在初始化定时发送管理服务...")
            
            # 初始化统一群发服务（传递自己作为调度管理器）
            self.broadcast_service = UnifiedBroadcastService(self.db, schedule_manager=self)
            
            # 初始化队列处理服务
            self.queue_processor = QueueProcessorService(self.db)
            
            # 初始化定时任务调度器服务
            self.scheduler_service = SchedulerService(self.db)
            
            # 启动队列处理服务
            self.queue_processor.start_background_processing()
            
            # 检查是否有需要调度的任务，只有在明确有任务时才启动调度器
            has_tasks = self._has_scheduled_tasks()
            if has_tasks is True:
                logger.info("检测到有需要调度的任务，启动定时任务调度器")
                self.scheduler_service.start_scheduler()
            elif has_tasks is False:
                logger.info("未检测到需要调度的任务，暂不启动定时任务调度器")
            else:
                logger.warning("启动时无法确认是否有定时任务，暂不启动定时任务调度器")
            
            self._initialized = True
            logger.info("定时发送管理服务初始化完成")
            
        except Exception as e:
            logger.error(f"定时发送管理服务初始化失败: {str(e)}")
            raise
    
    def shutdown(self):
        """关闭定时发送管理服务"""
        if not self._initialized:
            return
        
        try:
            logger.info("正在关闭定时发送管理服务...")
            
            # 停止定时任务调度器
            if self.scheduler_service:
                self.scheduler_service.stop_scheduler()
            
            # 停止队列处理服务
            if self.queue_processor:
                self.queue_processor.stop_background_processing()
            
            self._initialized = False
            logger.info("定时发送管理服务已关闭")
            
        except Exception as e:
            logger.error(f"关闭定时发送管理服务时出错: {str(e)}")
    
    def get_status(self) -> dict:
        """获取定时发送管理服务状态"""
        try:
            has_tasks = self._has_scheduled_tasks() if self._initialized else False
            
            status = {
                "initialized": self._initialized,
                "has_scheduled_tasks": has_tasks,
                "queue_processor": None,
                "broadcast_service": None,
                "scheduler_service": None,
                "scheduler_auto_managed": True  # 标识调度器是自动管理的
            }
            
            if self.queue_processor:
                status["queue_processor"] = self.queue_processor.get_queue_status()
            
            if self.broadcast_service:
                # 获取群发配置统计
                configs_result = self.broadcast_service.get_configs(limit=None)
                if configs_result.get("code") == 200:
                    configs = configs_result.get("data", [])
                    status["broadcast_service"] = {
                        "total_configs": len(configs),
                        "enabled_configs": len([c for c in configs if c.get('enabled')]),
                        "active_configs": len([c for c in configs if c.get('status') == "active"])
                    }
                else:
                    status["broadcast_service"] = {"error": "获取统计信息失败"}
            
            if self.scheduler_service:
                scheduler_status = self.scheduler_service.get_scheduler_status()
                scheduler_status["should_be_running"] = has_tasks
                status["scheduler_service"] = scheduler_status
            
            return status
            
        except Exception as e:
            logger.error(f"获取定时发送管理服务状态失败: {str(e)}")
            return {
                "error": str(e),
                "initialized": False
            }
    
    def is_healthy(self) -> bool:
        """检查定时发送管理服务是否健康"""
        try:
            if not self._initialized:
                return False
            
            if not self.queue_processor:
                return False
            
            if not self.scheduler_service:
                return False
            
            # 检查队列处理服务是否正在运行
            queue_healthy = self.queue_processor.is_running()
            
            # 检查调度器服务状态：如果有任务需要调度，则调度器应该在运行
            has_tasks = self._has_scheduled_tasks()
            scheduler_healthy = True

            if has_tasks is None:
                logger.warning("无法确认是否有定时任务，跳过调度器健康状态判定")
            elif has_tasks:
                scheduler_healthy = self.scheduler_service.is_running()
            else:
                logger.debug("无需要调度的任务，调度器停止是正常状态")
            
            return queue_healthy and scheduler_healthy
            
        except Exception as e:
            logger.error(f"检查定时发送管理服务健康状态失败: {str(e)}")
            return False
    
    def restart_queue_processor(self):
        """重启队列处理服务"""
        try:
            if self.queue_processor:
                logger.info("正在重启队列处理服务...")
                self.queue_processor.stop_background_processing()
                self.queue_processor.start_background_processing()
                logger.info("队列处理服务重启完成")
            else:
                logger.warning("队列处理服务未初始化")
                
        except Exception as e:
            logger.error(f"重启队列处理服务失败: {str(e)}")
            raise
    
    def restart_scheduler(self):
        """重启定时任务调度器"""
        try:
            if self.scheduler_service:
                logger.info("正在重启定时任务调度器...")
                self.scheduler_service.stop_scheduler()
                self.scheduler_service.start_scheduler()
                logger.info("定时任务调度器重启完成")
            else:
                logger.warning("定时任务调度器未初始化")
                
        except Exception as e:
            logger.error(f"重启定时任务调度器失败: {str(e)}")
            raise
    
    def refresh_configs(self):
        """刷新定时配置"""
        try:
            if self.scheduler_service:
                self.scheduler_service.refresh_configs()
                logger.info("定时配置刷新完成")
            else:
                logger.warning("定时任务调度器未初始化")
                
        except Exception as e:
            logger.error(f"刷新定时配置失败: {str(e)}")
            raise
    
    def get_queue_processor(self) -> Optional[QueueProcessorService]:
        """获取队列处理服务实例"""
        return self.queue_processor
    
    def get_broadcast_service(self) -> Optional[UnifiedBroadcastService]:
        """获取统一群发服务实例"""
        return self.broadcast_service
    
    def get_scheduler_service(self) -> Optional[SchedulerService]:
        """获取定时任务调度器服务实例"""
        return self.scheduler_service
    
    @staticmethod
    def _count_active_scheduled_tasks(db: Session) -> int:
        """统计 enabled 且 status=active 的群发与外部 API 配置数量。"""
        active_configs_count = db.query(BroadcastConfig).filter(
            BroadcastConfig.enabled == True,
            BroadcastConfig.status == "active",
        ).count()
        active_external_api_count = db.query(ExternalApiConfig).filter(
            ExternalApiConfig.enabled == True,
            ExternalApiConfig.status == "active",
        ).count()
        logger.info(
            f"当前有 {active_configs_count} 个活跃的定时配置，"
            f"{active_external_api_count} 个活跃的外部API配置"
        )
        return active_configs_count + active_external_api_count

    def _has_scheduled_tasks(self) -> Optional[bool]:
        """检查是否有需要调度的任务。

        Returns:
            True: 存在活跃任务
            False: 确认无活跃任务
            None: 查询失败，状态未知（调用方不得据此停止调度器）
        """
        max_retries = 3
        retry_delay = 0.5

        for attempt in range(max_retries):
            db = SessionLocal()
            try:
                total_count = self._count_active_scheduled_tasks(db)
                return total_count > 0
            except (OperationalError, InvalidRequestError) as e:
                db.rollback()
                error_msg = str(e)
                retriable = (
                    "concurrent operations" in error_msg.lower()
                    or "provisioning a new connection" in error_msg.lower()
                    or "database is locked" in error_msg.lower()
                )
                if retriable and attempt < max_retries - 1:
                    logger.warning(
                        f"检查定时任务时遇到数据库并发/锁错误"
                        f"（尝试 {attempt + 1}/{max_retries}），{retry_delay}秒后重试: {error_msg}"
                    )
                    time.sleep(retry_delay)
                    retry_delay *= 2
                    continue
                logger.error(f"检查是否有定时任务失败（数据库错误）: {error_msg}")
                return None
            except Exception as e:
                db.rollback()
                logger.error(f"检查是否有定时任务失败（未知错误）: {e}", exc_info=True)
                return None
            finally:
                db.close()

        logger.error("检查定时任务失败，所有重试均失败")
        return None
    
    def check_and_manage_scheduler(self):
        """检查并管理调度器状态（动态启动/停止）"""
        if not self._initialized:
            logger.warning("定时发送管理服务未初始化")
            return
        
        try:
            has_tasks = self._has_scheduled_tasks()
            is_scheduler_running = self.scheduler_service and self.scheduler_service.is_running()

            if has_tasks is None:
                logger.warning("无法确认是否有定时任务，保持调度器当前状态不变")
                return

            if has_tasks and not is_scheduler_running:
                logger.info("检测到有需要调度的任务，启动定时任务调度器")
                if self.scheduler_service:
                    self.scheduler_service.start_scheduler()
                else:
                    logger.error("调度器服务未初始化")

            elif has_tasks is False and is_scheduler_running:
                logger.info("未检测到需要调度的任务，停止定时任务调度器")
                self.scheduler_service.stop_scheduler()

            elif has_tasks and is_scheduler_running:
                logger.debug("有需要调度的任务且调度器正在运行，无需操作")

            else:
                logger.debug("无需要调度的任务且调度器未运行，无需操作")
                
        except Exception as e:
            logger.error(f"检查并管理调度器状态失败: {str(e)}")
    
    def refresh_and_check_scheduler(self):
        """刷新配置并检查调度器状态"""
        try:
            # 刷新配置
            self.refresh_configs()
            
            # 检查并管理调度器状态
            self.check_and_manage_scheduler()
            
            logger.info("刷新配置并检查调度器状态完成")
            
        except Exception as e:
            logger.error(f"刷新配置并检查调度器状态失败: {str(e)}")
            raise
