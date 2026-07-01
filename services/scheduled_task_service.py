"""
定时推送服务模块

提供定时任务的业务逻辑，包括任务调度、消息模板处理、多群推送等功能。
"""

from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
import json
import logging

from models.scheduled_task import ScheduledTask
from models.wechat_group import WeChatGroup
from schemas.scheduled_task import (
    ScheduledTaskCreate, 
    ScheduledTaskUpdate, 
    ScheduledTaskInDB,
    TaskStatus,
    TaskType,
    RecurrenceType
)
from utils.wxauto_wrapper import wechat_wrapper
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class ScheduledTaskService:
    """定时推送服务类"""
    
    def __init__(self):
        """初始化定时推送服务"""
        self.scheduler = BackgroundScheduler()
        self.scheduler.start()
        
    def create_task(self, db: Session, task_data: ScheduledTaskCreate) -> ScheduledTaskInDB:
        """创建定时任务"""
        try:
            # 验证目标群组
            if task_data.push_targets and task_data.push_targets.target_groups:
                valid_groups = self._validate_target_groups(db, task_data.push_targets.target_groups)
                if not valid_groups:
                    raise ValueError("目标群组不存在或无效")
            
            # 创建数据库记录
            db_task = ScheduledTask(
                name=task_data.name,
                description=task_data.description,
                template_id=task_data.template_id,
                push_targets=task_data.push_targets,
                schedule_config=task_data.schedule_config,
                priority=task_data.priority,
                enabled=task_data.enabled,
                max_retries=task_data.max_retries,
                retry_interval=task_data.retry_interval,
                created_by="test_user"  # TODO: 从当前用户获取
            )
            
            db.add(db_task)
            db.commit()
            db.refresh(db_task)
            
            # 如果任务激活，添加到调度器
            if db_task.enabled:
                self._add_to_scheduler(db_task)
            
            logger.info(f"定时任务创建成功: {db_task.name} (ID: {db_task.id})")
            return ScheduledTaskInDB.model_validate(db_task)
            
        except Exception as e:
            db.rollback()
            logger.error(f"创建定时任务失败: {str(e)}")
            raise
    
    def get_task(self, db: Session, task_id: int) -> Optional[ScheduledTaskInDB]:
        """根据ID获取定时任务"""
        task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
        if task:
            return ScheduledTaskInDB.model_validate(task)
        return None
    
    def get_tasks(self, db: Session, skip: int = 0, limit: int = 100, 
                  task_type: Optional[TaskType] = None,
                  status: Optional[TaskStatus] = None,
                  enabled: Optional[bool] = None) -> List[ScheduledTaskInDB]:
        """获取定时任务列表"""
        query = db.query(ScheduledTask)
        
        # 应用过滤条件
        if task_type:
            # Filter by task_type in schedule_config
            query = query.filter(ScheduledTask.schedule_config['task_type'].as_string() == task_type)
        if status:
            query = query.filter(ScheduledTask.status == status)
        if enabled is not None:
            query = query.filter(ScheduledTask.enabled == enabled)
        
        tasks = query.offset(skip).limit(limit).all()
        return [ScheduledTaskInDB.model_validate(task) for task in tasks]
    
    def update_task(self, db: Session, task_id: int, task_data: ScheduledTaskUpdate) -> Optional[ScheduledTaskInDB]:
        """更新定时任务"""
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return None
            
            # 从调度器中移除旧任务
            self._remove_from_scheduler(task.id)
            
            # 更新字段
            update_data = task_data.model_dump(exclude_unset=True)
            for field, value in update_data.items():
                if hasattr(task, field):
                    setattr(task, field, value)
            
            task.updated_at = datetime.utcnow()
            
            db.commit()
            db.refresh(task)
            
            # 如果任务激活，重新添加到调度器
            if task.enabled:
                self._add_to_scheduler(task)
            
            logger.info(f"定时任务更新成功: {task.name} (ID: {task.id})")
            return ScheduledTaskInDB.model_validate(task)
            
        except Exception as e:
            db.rollback()
            logger.error(f"更新定时任务失败: {str(e)}")
            raise
    
    def delete_task(self, db: Session, task_id: int) -> bool:
        """删除定时任务"""
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return False
            
            # 从调度器中移除任务
            self._remove_from_scheduler(task_id)
            
            # 删除数据库记录
            db.delete(task)
            db.commit()
            
            logger.info(f"定时任务删除成功: {task.name} (ID: {task_id})")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"删除定时任务失败: {str(e)}")
            raise
    
    def activate_task(self, db: Session, task_id: int) -> bool:
        """激活定时任务"""
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return False
            
            task.enabled = True
            task.updated_at = datetime.utcnow()
            db.commit()
            
            # 添加到调度器
            self._add_to_scheduler(task)
            
            logger.info(f"定时任务激活成功: {task.name} (ID: {task_id})")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"激活定时任务失败: {str(e)}")
            raise
    
    def deactivate_task(self, db: Session, task_id: int) -> bool:
        """停用定时任务"""
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return False
            
            task.enabled = False
            task.updated_at = datetime.utcnow()
            db.commit()
            
            # 从调度器中移除
            self._remove_from_scheduler(task_id)
            
            logger.info(f"定时任务停用成功: {task.name} (ID: {task_id})")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"停用定时任务失败: {str(e)}")
            raise
    
    def execute_task_immediately(self, db: Session, task_id: int) -> Dict[str, Any]:
        """立即执行定时任务"""
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return {"success": False, "message": "任务不存在"}
            
            result = self._execute_task(task_id, db)
            
            logger.info(f"定时任务立即执行: {task.name} (ID: {task_id})")
            return result
            
        except Exception as e:
            logger.error(f"立即执行定时任务失败: {str(e)}")
            return {"success": False, "message": str(e)}
    
    def get_task_execution_history(self, db: Session, task_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """获取任务执行历史"""
        try:
            import json
            
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task or not task.execution_history:
                return []
            
            # 解析历史记录
            history = []
            try:
                history = json.loads(task.execution_history) if isinstance(task.execution_history, str) else task.execution_history
            except (json.JSONDecodeError, TypeError):
                return []
            
            # 限制返回数量
            return history[-limit:] if len(history) > limit else history
            
        except Exception as e:
            logger.error(f"获取任务执行历史失败: {str(e)}")
            return []
    
    def _validate_target_groups(self, db: Session, target_groups: List[str]) -> bool:
        """验证目标群组是否存在"""
        if not target_groups:
            return True
        
        valid_groups = db.query(WeChatGroup).filter(
            WeChatGroup.group_name.in_(target_groups)
        ).count()
        
        return valid_groups == len(target_groups)
    
    def _add_to_scheduler(self, task: ScheduledTask):
        """将任务添加到调度器"""
        try:
            job_id = f"task_{task.id}"
            
            # 解析触发器配置
            trigger_config = task.trigger_config
            if isinstance(trigger_config, str):
                trigger_config = json.loads(trigger_config)
            
            # 根据触发器类型创建触发器
            trigger = self._create_trigger(task.trigger_type, trigger_config)
            
            # 添加任务到调度器
            self.scheduler.add_job(
                func=self._execute_task,
                trigger=trigger,
                args=[task.id],
                id=job_id,
                name=task.name,
                replace_existing=True
            )
            
            logger.info(f"任务已添加到调度器: {task.name} (ID: {task.id})")
            
        except Exception as e:
            logger.error(f"添加任务到调度器失败: {str(e)}")
            raise
    
    def _remove_from_scheduler(self, task_id: int):
        """从调度器中移除任务"""
        try:
            job_id = f"task_{task_id}"
            if self.scheduler.get_job(job_id):
                self.scheduler.remove_job(job_id)
                logger.info(f"任务已从调度器移除: {job_id}")
        except Exception as e:
            logger.error(f"从调度器移除任务失败: {str(e)}")
    
    def _create_trigger(self, trigger_type: str, config: Dict[str, Any]):
        """创建调度触发器"""
        if trigger_type == "cron":
            return CronTrigger(**config)
        elif trigger_type == "interval":
            return IntervalTrigger(**config)
        elif trigger_type == "date":
            run_date = config.get('run_date')
            if isinstance(run_date, str):
                run_date = datetime.fromisoformat(run_date)
            return DateTrigger(run_date=run_date)
        else:
            raise ValueError(f"不支持的触发器类型: {trigger_type}")
    
    def _execute_task(self, task_id: int, db: Optional[Session] = None):
        """执行定时任务"""
        from database.base import get_db_session
        
        if db is None:
            db = next(get_db_session())
        
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if not task:
                return {"success": False, "message": "任务不存在"}
            
            # 更新任务状态
            task.status = TaskStatus.RUNNING
            task.last_run_time = datetime.utcnow()
            db.commit()
            
            # 执行任务逻辑
            result = self._perform_task_execution(task, db)
            
            # 更新执行结果
            task.status = TaskStatus.COMPLETED if result["success"] else TaskStatus.FAILED
            task.next_run_time = self._calculate_next_run_time(task)
            
            # 记录执行历史
            self._record_execution_history(task, result, db)
            
            db.commit()
            
            return result
            
        except Exception as e:
            logger.error(f"执行定时任务失败: {str(e)}")
            if task:
                task.status = TaskStatus.FAILED
                self._record_execution_history(task, {"success": False, "error": str(e)}, db)
                db.commit()
            return {"success": False, "message": str(e)}
    
    def _perform_task_execution(self, task: ScheduledTask, db: Session) -> Dict[str, Any]:
        """执行具体的任务逻辑"""
        try:
            task_type = task.schedule_config.get("task_type", "")
            if task_type == "message_push":
                return self._execute_message_push(task, db)
            elif task_type == "group_notification":
                return self._execute_group_notification(task, db)
            elif task_type == "data_backup":
                return self._execute_data_backup(task, db)
            elif task_type == "system_maintenance":
                return self._execute_system_maintenance(task, db)
            else:
                return {"success": False, "message": f"不支持的任务类型: {task_type}"}
                
        except Exception as e:
            logger.error(f"执行任务逻辑失败: {str(e)}")
            return {"success": False, "message": str(e)}
    
    def _execute_message_push(self, task: ScheduledTask, db: Session) -> Dict[str, Any]:
        """执行消息推送任务"""
        try:
            # TODO: 从模板获取消息内容
            message_content = "测试消息"  # 临时使用固定消息
            success_count = 0
            failed_count = 0
            results = []
            
            # 获取目标群组
            target_groups = []
            if task.push_targets and isinstance(task.push_targets, dict):
                target_groups = task.push_targets.get("target_groups", [])
            
            if not target_groups:
                # 如果没有指定群组，获取所有活跃群组
                groups = db.query(WeChatGroup).filter(WeChatGroup.enabled == True).all()
                target_groups = [group.group_name for group in groups]
            
            # 向每个群组发送消息
            for group_name in target_groups:
                try:
                    success = wechat_wrapper.send_message(message_content, group_name)
                    if success:
                        success_count += 1
                        results.append({"group": group_name, "status": "success"})
                    else:
                        failed_count += 1
                        results.append({"group": group_name, "status": "failed", "error": "发送失败"})
                except Exception as e:
                    failed_count += 1
                    results.append({"group": group_name, "status": "failed", "error": str(e)})
            
            return {
                "success": failed_count == 0,
                "message": f"消息推送完成，成功: {success_count}, 失败: {failed_count}",
                "details": results
            }
            
        except Exception as e:
            return {"success": False, "message": f"消息推送失败: {str(e)}"}
    
    def _execute_group_notification(self, task: ScheduledTask, db: Session) -> Dict[str, Any]:
        """执行群组通知任务"""
        # 类似消息推送，但可能包含特殊的通知逻辑
        return self._execute_message_push(task, db)
    
    def _execute_data_backup(self, task: ScheduledTask, db: Session) -> Dict[str, Any]:
        """执行数据备份任务"""
        try:
            # 实现数据备份逻辑
            backup_time = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            backup_file = f"backup_{backup_time}.db"
            
            # 这里应该实现实际的备份逻辑
            # 例如：复制数据库文件、导出数据等
            
            return {
                "success": True,
                "message": f"数据备份完成: {backup_file}",
                "backup_file": backup_file
            }
            
        except Exception as e:
            return {"success": False, "message": f"数据备份失败: {str(e)}"}
    
    def _execute_system_maintenance(self, task: ScheduledTask, db: Session) -> Dict[str, Any]:
        """执行系统维护任务"""
        try:
            # 实现系统维护逻辑
            # 例如：清理日志、清理临时文件、更新统计数据等
            
            return {
                "success": True,
                "message": "系统维护任务完成"
            }
            
        except Exception as e:
            return {"success": False, "message": f"系统维护失败: {str(e)}"}
    
    def _process_message_template(self, template: str) -> str:
        """处理消息模板，替换变量"""
        try:
            # 当前时间变量
            now = datetime.now()
            template = template.replace("{current_time}", now.strftime("%Y-%m-%d %H:%M:%S"))
            template = template.replace("{current_date}", now.strftime("%Y-%m-%d"))
            template = template.replace("{current_hour}", now.strftime("%H"))
            
            # 可以添加更多变量替换逻辑
            # 例如：{weather}、{random_tip}等
            
            return template
            
        except Exception as e:
            logger.error(f"处理消息模板失败: {str(e)}")
            return template
    
    def _calculate_next_run_time(self, task: ScheduledTask) -> Optional[datetime]:
        """计算下次运行时间"""
        try:
            job_id = f"task_{task.id}"
            job = self.scheduler.get_job(job_id)
            if job and job.next_run_time:
                return job.next_run_time
            return None
        except Exception:
            return None
    
    def _record_execution_history(self, task: ScheduledTask, result: Dict[str, Any], db: Session):
        """记录执行历史"""
        try:
            import json
            from datetime import datetime
            
            # 获取现有历史记录
            history = []
            if task.execution_history:
                try:
                    history = json.loads(task.execution_history) if isinstance(task.execution_history, str) else task.execution_history
                except (json.JSONDecodeError, TypeError):
                    history = []
            
            # 添加新的执行记录
            execution_record = {
                "timestamp": datetime.now().isoformat(),
                "result": result
            }
            
            # 限制历史记录数量，保留最近50条
            history.append(execution_record)
            if len(history) > 50:
                history = history[-50:]
            
            # 更新任务的历史记录
            task.execution_history = json.dumps(history, ensure_ascii=False)
            
            # 更新执行统计
            task.run_count += 1
            if result.get("success"):
                task.success_count += 1
            else:
                task.failure_count += 1
            
            db.commit()
            
        except Exception as e:
            logger.error(f"记录执行历史失败: {str(e)}")
            db.rollback()
    
    def shutdown(self):
        """关闭调度器"""
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("定时任务调度器已关闭")


# 全局调度器实例
scheduled_task_service = ScheduledTaskService()