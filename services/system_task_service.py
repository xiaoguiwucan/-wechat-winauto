"""
系统任务服务

提供系统任务的创建、执行、管理等功能。
"""

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

from models.system_config import SystemTask
from schemas.system_config import *
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class SystemTaskService:
    """系统任务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.running_tasks = {}  # 正在运行的任务
        self.task_threads = {}   # 任务线程
    
    def create_task(self, task_data: SystemTaskCreate, user_id: int) -> SystemTask:
        """创建系统任务"""
        try:
            # 创建任务记录
            task = SystemTask(
                task_type=task_data.task_type,
                task_name=task_data.task_name,
                parameters=task_data.parameters or {},
                status="pending",
                progress=0.0,
                created_by=user_id
            )
            
            self.db.add(task)
            self.db.commit()
            self.db.refresh(task)
            
            logger.info(f"系统任务创建成功: {task.task_name} (ID: {task.id})")
            return task
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建系统任务失败: {e}")
            raise
    
    def execute_task(self, task_id: int, execute_async: bool = True) -> Tuple[bool, str]:
        """执行系统任务"""
        try:
            task = self.db.query(SystemTask).filter(
                SystemTask.id == task_id
            ).first()
            
            if not task:
                return False, "任务不存在"
            
            if task.status == "running":
                return False, "任务正在运行中"
            
            if execute_async:
                # 异步执行
                thread = threading.Thread(
                    target=self._execute_task_async,
                    args=(task_id,)
                )
                thread.start()
                self.task_threads[task_id] = thread
                
                return True, "任务已开始异步执行"
            else:
                # 同步执行
                return self._execute_task_sync(task_id)
                
        except Exception as e:
            logger.error(f"执行系统任务失败: {e}")
            return False, f"执行任务失败: {str(e)}"
    
    def _execute_task_async(self, task_id: int):
        """异步执行任务"""
        success, message = self._execute_task_sync(task_id)
        
        # 清理线程记录
        if task_id in self.task_threads:
            del self.task_threads[task_id]
        
        logger.info(f"异步任务完成 {task_id}: {message}")
    
    def _execute_task_sync(self, task_id: int) -> Tuple[bool, str]:
        """同步执行任务"""
        # 获取新的数据库会话
        from database.base import SessionLocal
        db = SessionLocal()
        
        try:
            task = db.query(SystemTask).filter(
                SystemTask.id == task_id
            ).first()
            
            if not task:
                return False, "任务不存在"
            
            # 更新任务状态
            task.status = "running"
            task.progress = 0.0
            task.started_at = datetime.utcnow()
            db.commit()
            
            self.running_tasks[task_id] = task
            
            # 根据任务类型执行不同的逻辑
            success, result = self._execute_task_by_type(task, db)
            
            # 更新任务结果
            task.status = "completed" if success else "failed"
            task.progress = 100.0 if success else task.progress
            task.completed_at = datetime.utcnow()
            
            if success:
                task.result = result if isinstance(result, dict) else {"message": str(result)}
            else:
                task.error_message = str(result)
            
            db.commit()
            
            # 清理运行中任务记录
            if task_id in self.running_tasks:
                del self.running_tasks[task_id]
            
            return success, str(result)
            
        except Exception as e:
            # 更新任务为失败状态
            try:
                task = db.query(SystemTask).filter(
                    SystemTask.id == task_id
                ).first()
                if task:
                    task.status = "failed"
                    task.error_message = str(e)
                    task.completed_at = datetime.utcnow()
                    db.commit()
            except:
                pass
            
            logger.error(f"执行任务失败 {task_id}: {e}")
            return False, str(e)
            
        finally:
            db.close()
    
    def _execute_task_by_type(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """根据任务类型执行任务"""
        try:
            if task.task_type == "database_backup":
                return self._execute_database_backup(task, db)
            elif task.task_type == "database_cleanup":
                return self._execute_database_cleanup(task, db)
            elif task.task_type == "log_cleanup":
                return self._execute_log_cleanup(task, db)
            elif task.task_type == "cache_clear":
                return self._execute_cache_clear(task, db)
            elif task.task_type == "system_health_check":
                return self._execute_system_health_check(task, db)
            elif task.task_type == "file_cleanup":
                return self._execute_file_cleanup(task, db)
            elif task.task_type == "config_export":
                return self._execute_config_export(task, db)
            elif task.task_type == "statistics_calculation":
                return self._execute_statistics_calculation(task, db)
            else:
                return False, f"不支持的任务类型: {task.task_type}"
                
        except Exception as e:
            logger.error(f"执行任务失败 {task.task_type}: {e}")
            return False, str(e)
    
    def _execute_database_backup(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行数据库备份"""
        try:
            from utils.backup_manager import BackupManager
            from schemas.system_config import BackupRequest
            
            backup_manager = BackupManager(db)
            
            # 更新进度
            task.progress = 10.0
            db.commit()
            
            # 创建备份请求
            backup_request = BackupRequest(
                backup_type="database",
                compression=task.parameters.get("compression", True),
                encrypt=task.parameters.get("encrypt", False)
            )
            
            # 执行备份
            success, message, backup_id = backup_manager.create_backup(
                backup_request, 
                task.created_by
            )
            
            task.progress = 100.0
            db.commit()
            
            return success, {
                "message": message,
                "backup_id": backup_id
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_database_cleanup(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行数据库清理"""
        try:
            # 清理旧的监控数据
            from services.system_monitor_service import SystemMonitorService
            monitor_service = SystemMonitorService(db)
            
            task.progress = 25.0
            db.commit()
            
            days = task.parameters.get("days", 30)
            deleted_metrics, _ = monitor_service.cleanup_old_metrics(days)
            
            task.progress = 50.0
            db.commit()
            
            # 清理旧的任务记录
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            deleted_tasks = db.query(SystemTask).filter(
                SystemTask.created_at < cutoff_date,
                SystemTask.status.in_(["completed", "failed"])
            ).delete()
            
            task.progress = 75.0
            db.commit()
            
            # 优化数据库（SQLite）
            try:
                db.execute("VACUUM")
                db.commit()
            except:
                pass
            
            task.progress = 100.0
            db.commit()
            
            return True, {
                "deleted_metrics": deleted_metrics,
                "deleted_tasks": deleted_tasks,
                "message": f"数据库清理完成，删除了 {deleted_metrics} 条监控记录和 {deleted_tasks} 个任务记录"
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_log_cleanup(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行日志清理"""
        try:
            from services.log_management_service import LogManagementService
            
            log_service = LogManagementService(db)
            
            task.progress = 50.0
            db.commit()
            
            days = task.parameters.get("days", 30)
            deleted_files, freed_bytes = log_service.cleanup_old_logs(days)
            
            task.progress = 100.0
            db.commit()
            
            return True, {
                "deleted_files": deleted_files,
                "freed_bytes": freed_bytes,
                "message": f"日志清理完成，删除了 {deleted_files} 个文件，释放了 {freed_bytes} 字节空间"
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_cache_clear(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行缓存清理"""
        try:
            from services.system_config_service import SystemConfigService
            
            config_service = SystemConfigService(db)
            
            task.progress = 50.0
            db.commit()
            
            # 清理配置缓存
            config_service.clear_config_cache()
            
            task.progress = 100.0
            db.commit()
            
            return True, {"message": "缓存清理完成"}
            
        except Exception as e:
            return False, str(e)
    
    def _execute_system_health_check(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行系统健康检查"""
        try:
            from services.system_monitor_service import SystemMonitorService
            
            monitor_service = SystemMonitorService(db)
            
            task.progress = 25.0
            db.commit()
            
            # 获取系统健康状态
            health = monitor_service.get_system_health()
            
            task.progress = 50.0
            db.commit()
            
            # 检查预警
            alerts = monitor_service.check_system_alerts()
            
            task.progress = 75.0
            db.commit()
            
            # 记录系统指标
            metrics = monitor_service.get_system_metrics()
            monitor_service.record_system_metrics(metrics)
            
            task.progress = 100.0
            db.commit()
            
            return True, {
                "overall_status": health.overall_status,
                "services_count": len(health.services),
                "alerts_count": len(alerts),
                "uptime": health.uptime,
                "message": f"系统健康检查完成，状态: {health.overall_status}"
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_file_cleanup(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行文件清理"""
        try:
            import os
            import shutil
            
            cleanup_dirs = task.parameters.get("directories", ["./temp", "./cache"])
            deleted_files = 0
            freed_bytes = 0
            
            task.progress = 20.0
            db.commit()
            
            for directory in cleanup_dirs:
                if os.path.exists(directory):
                    for root, dirs, files in os.walk(directory):
                        for file in files:
                            file_path = os.path.join(root, file)
                            try:
                                file_size = os.path.getsize(file_path)
                                os.remove(file_path)
                                deleted_files += 1
                                freed_bytes += file_size
                            except Exception as e:
                                logger.warning(f"删除文件失败 {file_path}: {e}")
            
            task.progress = 100.0
            db.commit()
            
            return True, {
                "deleted_files": deleted_files,
                "freed_bytes": freed_bytes,
                "message": f"文件清理完成，删除了 {deleted_files} 个文件"
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_config_export(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行配置导出"""
        try:
            from services.system_config_service import SystemConfigService
            from schemas.system_config import ConfigExportData, ConfigCategory
            
            config_service = SystemConfigService(db)
            
            task.progress = 50.0
            db.commit()
            
            # 导出配置
            export_data = ConfigExportData(
                category=ConfigCategory(task.parameters.get("category")) if task.parameters.get("category") else None,
                include_sensitive=task.parameters.get("include_sensitive", False),
                format=task.parameters.get("format", "json")
            )
            
            exported_data = config_service.export_configs(export_data)
            
            # 保存到文件
            import tempfile
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"config_export_{timestamp}.{export_data.format}"
            
            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix=f'.{export_data.format}') as f:
                f.write(exported_data)
                file_path = f.name
            
            task.progress = 100.0
            db.commit()
            
            return True, {
                "file_path": file_path,
                "filename": filename,
                "message": f"配置导出完成，文件保存为: {filename}"
            }
            
        except Exception as e:
            return False, str(e)
    
    def _execute_statistics_calculation(self, task: SystemTask, db: Session) -> Tuple[bool, Any]:
        """执行统计计算"""
        try:
            # 这里可以触发统计数据的重新计算
            task.progress = 50.0
            db.commit()
            
            # 模拟统计计算
            time.sleep(2)
            
            task.progress = 100.0
            db.commit()
            
            return True, {"message": "统计计算完成"}
            
        except Exception as e:
            return False, str(e)
    
    def get_tasks(self, skip: int = 0, limit: int = 100, 
                  status: Optional[str] = None,
                  task_type: Optional[str] = None,
                  user_id: Optional[int] = None) -> List[SystemTask]:
        """获取任务列表"""
        try:
            query = self.db.query(SystemTask)
            
            if status:
                query = query.filter(SystemTask.status == status)
            
            if task_type:
                query = query.filter(SystemTask.task_type == task_type)
            
            if user_id:
                query = query.filter(SystemTask.created_by == user_id)
            
            return query.order_by(desc(SystemTask.created_at)).offset(skip).limit(limit).all()
            
        except Exception as e:
            logger.error(f"获取任务列表失败: {e}")
            return []
    
    def get_task_by_id(self, task_id: int) -> Optional[SystemTask]:
        """根据ID获取任务"""
        try:
            return self.db.query(SystemTask).filter(
                SystemTask.id == task_id
            ).first()
        except Exception as e:
            logger.error(f"获取任务失败: {e}")
            return None
    
    def cancel_task(self, task_id: int) -> bool:
        """取消任务"""
        try:
            task = self.db.query(SystemTask).filter(
                SystemTask.id == task_id
            ).first()
            
            if not task:
                return False
            
            if task.status == "running":
                # 尝试停止线程（实际实现可能需要更复杂的逻辑）
                if task_id in self.task_threads:
                    # 注意：这里只是标记，实际的线程停止需要在任务执行中检查
                    pass
                
                task.status = "cancelled"
                task.completed_at = datetime.utcnow()
                task.error_message = "任务被用户取消"
            elif task.status == "pending":
                task.status = "cancelled"
                task.error_message = "任务被用户取消"
            else:
                return False  # 已完成或失败的任务不能取消
            
            self.db.commit()
            
            logger.info(f"任务取消成功: {task.task_name} (ID: {task_id})")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"取消任务失败: {e}")
            return False
    
    def get_running_tasks(self) -> List[SystemTask]:
        """获取正在运行的任务"""
        try:
            return list(self.running_tasks.values())
        except Exception as e:
            logger.error(f"获取运行中任务失败: {e}")
            return []
    
    def get_task_statistics(self) -> Dict[str, Any]:
        """获取任务统计"""
        try:
            total_tasks = self.db.query(SystemTask).count()
            
            # 按状态统计
            status_stats = {}
            statuses = ["pending", "running", "completed", "failed", "cancelled"]
            
            for status in statuses:
                count = self.db.query(SystemTask).filter(
                    SystemTask.status == status
                ).count()
                status_stats[status] = count
            
            # 最近24小时的任务
            day_ago = datetime.utcnow() - timedelta(hours=24)
            recent_tasks = self.db.query(SystemTask).filter(
                SystemTask.created_at >= day_ago
            ).count()
            
            # 成功率
            completed_tasks = status_stats.get("completed", 0)
            success_rate = (completed_tasks / total_tasks * 100) if total_tasks > 0 else 0
            
            return {
                "total_tasks": total_tasks,
                "status_distribution": status_stats,
                "recent_tasks_24h": recent_tasks,
                "success_rate": round(success_rate, 2),
                "running_tasks_count": len(self.running_tasks)
            }
            
        except Exception as e:
            logger.error(f"获取任务统计失败: {e}")
            return {}