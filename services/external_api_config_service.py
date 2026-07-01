"""
外部API配置服务
"""
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta, time as dt_time
from sqlalchemy.orm import Session

from models.external_api_config import ExternalApiConfig
from services.external_api_service import ExternalApiService
from utils.response import success_response, error_response
from core.schedule_manager import get_schedule_manager

logger = logging.getLogger(__name__)


class ExternalApiConfigService:
    """外部API配置服务"""
    
    def __init__(self, db: Session, schedule_manager=None):
        self.db = db
        self.api_service = ExternalApiService(db)
        # 调度管理器引用，用于在配置变化时通知调度器
        # 如果没有传入，则尝试从全局获取
        self.schedule_manager = schedule_manager or get_schedule_manager()
    
    def _notify_scheduler_check(self):
        """通知调度管理器检查并管理调度器状态"""
        if self.schedule_manager:
            try:
                self.schedule_manager.check_and_manage_scheduler()
                logger.debug("已通知调度管理器检查调度器状态")
            except Exception as e:
                logger.error(f"通知调度管理器失败: {str(e)}")
        else:
            logger.debug("调度管理器未设置，跳过调度器状态检查")
    
    def create_config(self, config_data: Dict[str, Any]) -> Dict[str, Any]:
        """创建外部API配置"""
        try: 
            # 验证定时配置
            schedule_type = config_data.get('schedule_type')
            schedule_config = config_data.get('schedule_config', {})
            
            if not self._validate_schedule_config(schedule_type, schedule_config):
                return error_response(message="定时配置无效")
            
            # 计算下次执行时间
            next_run = self.calculate_next_run(schedule_type, schedule_config)
            
            if next_run is None:
                return error_response(message="无法计算下次执行时间，请检查定时配置")
            
            # 创建配置
            config = ExternalApiConfig(
                name=config_data['name'],
                api_url=config_data['api_url'],
                merchant_id=config_data['merchant_id'],
                secret_key=config_data['secret_key'],
                set_status_url=config_data.get('set_status_url'),
                schedule_type=schedule_type,
                schedule_config=schedule_config,
                enabled=config_data.get('enabled', True),
                status="active",
                next_run=next_run
            )
            
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
            
            # 通知调度管理器检查调度器状态
            self._notify_scheduler_check()
            
            logger.info(f"创建外部API配置: {config.name} (ID: {config.id})")
            return success_response(data=config.to_dict(), message="创建配置成功")
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建外部API配置失败: {str(e)}", exc_info=True)
            return error_response(message=f"创建配置失败: {str(e)}")
    
    def get_configs(
        self,
        skip: int = 0,
        limit: int = 100,
        filters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """获取外部API配置列表"""
        try:
            query = self.db.query(ExternalApiConfig)
            
            if filters:
                if filters.get('enabled') is not None:
                    query = query.filter(ExternalApiConfig.enabled == filters['enabled'])
                if filters.get('status'):
                    query = query.filter(ExternalApiConfig.status == filters['status'])
            
            total = query.count()
            configs = query.order_by(ExternalApiConfig.created_at.desc()).offset(skip).limit(limit).all()
            
            configs_data = [config.to_dict() for config in configs]
            
            return success_response(
                data={
                    "configs": configs_data,
                    "total": total,
                    "skip": skip,
                    "limit": limit
                },
                message="获取配置列表成功"
            )
            
        except Exception as e:
            # logger.error(f"获取外部API配置列表失败: {str(e)}", exc_info=True)
            logger.error(f"获取外部API配置列表失败")
            return error_response(message=f"获取配置列表失败: {str(e)}")
    
    def get_config(self, config_id: int) -> Optional[ExternalApiConfig]:
        """获取单个外部API配置"""
        return self.db.query(ExternalApiConfig).filter(ExternalApiConfig.id == config_id).first()
    
    def update_config(self, config_id: int, config_data: Dict[str, Any]) -> Dict[str, Any]:
        """更新外部API配置"""
        try:
            config = self.get_config(config_id)
            if not config:
                return error_response(message="配置不存在")
            
            # 更新字段
            if 'name' in config_data:
                config.name = config_data['name']
            if 'api_url' in config_data:
                config.api_url = config_data['api_url']
            if 'merchant_id' in config_data:
                config.merchant_id = config_data['merchant_id']
            if 'secret_key' in config_data:
                config.secret_key = config_data['secret_key']
            if 'set_status_url' in config_data:
                config.set_status_url = config_data['set_status_url']
            if 'schedule_type' in config_data:
                config.schedule_type = config_data['schedule_type']
            if 'schedule_config' in config_data:
                # 验证定时配置
                if not self._validate_schedule_config(config_data['schedule_type'], config_data['schedule_config']):
                    return error_response(message="定时配置无效")
                config.schedule_config = config_data['schedule_config']
            if 'enabled' in config_data:
                config.enabled = config_data['enabled']
            if 'status' in config_data:
                config.status = config_data['status']
            
            # 如果定时配置发生变化，重新计算下次执行时间
            if 'schedule_type' in config_data or 'schedule_config' in config_data:
                next_run = self.calculate_next_run(config.schedule_type, config.schedule_config)
                if next_run:
                    config.next_run = next_run
            
            self.db.commit()
            self.db.refresh(config)
            
            # 通知调度管理器检查调度器状态（更新可能涉及启用/禁用状态变化）
            self._notify_scheduler_check()
            
            logger.info(f"更新外部API配置: {config.name} (ID: {config.id})")
            return success_response(data=config.to_dict(), message="更新配置成功")
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新外部API配置失败: {str(e)}", exc_info=True)
            return error_response(message=f"更新配置失败: {str(e)}")
    
    def delete_config(self, config_id: int) -> Dict[str, Any]:
        """删除外部API配置"""
        try:
            config = self.get_config(config_id)
            if not config:
                return error_response(message="配置不存在")
            
            self.db.delete(config)
            self.db.commit()
            
            # 通知调度管理器检查调度器状态（删除配置可能导致无任务需要调度）
            self._notify_scheduler_check()
            
            logger.info(f"删除外部API配置: {config.name} (ID: {config_id})")
            return success_response(message="删除配置成功")
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除外部API配置失败: {str(e)}", exc_info=True)
            return error_response(message=f"删除配置失败: {str(e)}")
    
    def _validate_schedule_config(self, schedule_type: str, schedule_config: Dict[str, Any]) -> bool:
        """验证定时配置"""
        try:
            if schedule_type not in ['daily', 'weekly', 'specific_date']:
                return False
            
            # 检查必需字段
            if 'time_range' not in schedule_config or 'interval_minutes' not in schedule_config:
                return False
            
            # 验证时间段格式
            time_range = schedule_config['time_range']
            if not self._validate_time_range(time_range):
                return False
            
            # 验证时间间隔
            interval_minutes = schedule_config.get('interval_minutes', 0)
            if not isinstance(interval_minutes, int) or interval_minutes < 1:
                return False
            
            # 根据类型验证特定字段
            if schedule_type == 'weekly':
                weekdays = schedule_config.get('weekdays', [])
                if not isinstance(weekdays, list) or len(weekdays) == 0:
                    return False
                if not all(isinstance(d, int) and 1 <= d <= 7 for d in weekdays):
                    return False
            
            elif schedule_type == 'specific_date':
                specific_date = schedule_config.get('specific_date')
                if not specific_date:
                    return False
                try:
                    datetime.strptime(specific_date, '%Y-%m-%d')
                except ValueError:
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"验证定时配置失败: {str(e)}")
            return False
    
    def _validate_time_range(self, time_range: str) -> bool:
        """验证时间段格式"""
        try:
            parts = time_range.split('-')
            if len(parts) != 2:
                return False
            
            start_time, end_time = parts
            datetime.strptime(start_time, '%H:%M')
            datetime.strptime(end_time, '%H:%M')
            return True
        except:
            return False
    
    def calculate_next_run(
        self,
        schedule_type: str,
        schedule_config: Dict[str, Any]
    ) -> Optional[datetime]:
        """计算下次执行时间（支持分钟级）"""
        try:
            now = datetime.now()
            time_range = schedule_config.get('time_range', '00:00-23:59')
            interval_minutes = schedule_config.get('interval_minutes', 60)
            
            # 解析时间段
            start_time_str, end_time_str = time_range.split('-')
            start_hour, start_minute = map(int, start_time_str.split(':'))
            end_hour, end_minute = map(int, end_time_str.split(':'))
            
            start_time = dt_time(start_hour, start_minute)
            end_time = dt_time(end_hour, end_minute)
            
            if schedule_type == 'daily':
                # 每天：在指定时间段内，每隔X分钟执行一次
                return self._calculate_daily_next_run(now, start_time, end_time, interval_minutes)
            
            elif schedule_type == 'weekly':
                # 每周：在指定周几的时间段内，每隔X分钟执行一次
                weekdays = schedule_config.get('weekdays', [])
                return self._calculate_weekly_next_run(now, weekdays, start_time, end_time, interval_minutes)
            
            elif schedule_type == 'specific_date':
                # 指定日期：在指定日期的时间段内，每隔X分钟执行一次
                specific_date_str = schedule_config.get('specific_date')
                specific_date = datetime.strptime(specific_date_str, '%Y-%m-%d').date()
                return self._calculate_specific_date_next_run(now, specific_date, start_time, end_time, interval_minutes)
            
            return None
            
        except Exception as e:
            logger.error(f"计算下次执行时间失败: {str(e)}", exc_info=True)
            return None
    
    def _calculate_daily_next_run(
        self,
        now: datetime,
        start_time: dt_time,
        end_time: dt_time,
        interval_minutes: int
    ) -> Optional[datetime]:
        """计算每天的下次执行时间"""
        current_time = now.time()
        
        # 如果当前时间在时间段内
        if start_time <= current_time <= end_time:
            # 计算下次执行时间（当前时间 + 间隔）
            next_run = now + timedelta(minutes=interval_minutes)
            next_time = next_run.time()
            
            # 如果下次执行时间超过结束时间，则设置为明天的开始时间
            if next_time > end_time:
                tomorrow = now.date() + timedelta(days=1)
                return datetime.combine(tomorrow, start_time)
            else:
                return next_run
        else:
            # 当前时间不在时间段内
            if current_time < start_time:
                # 今天还没到开始时间，设置为今天的开始时间
                return datetime.combine(now.date(), start_time)
            else:
                # 今天已经过了结束时间，设置为明天的开始时间
                tomorrow = now.date() + timedelta(days=1)
                return datetime.combine(tomorrow, start_time)
    
    def _calculate_weekly_next_run(
        self,
        now: datetime,
        weekdays: List[int],
        start_time: dt_time,
        end_time: dt_time,
        interval_minutes: int
    ) -> Optional[datetime]:
        """计算每周的下次执行时间
        
        weekdays: 1=周一, 2=周二, ..., 7=周日
        """
        # Python的weekday(): 0=周一, 1=周二, ..., 6=周日
        # 转换为我们的格式: 1=周一, 2=周二, ..., 7=周日
        current_weekday = now.weekday() + 1
        
        current_time = now.time()
        
        # 检查今天是否是指定的周几
        if current_weekday in weekdays:
            # 今天是指定的周几
            if start_time <= current_time <= end_time:
                # 当前时间在时间段内
                next_run = now + timedelta(minutes=interval_minutes)
                next_time = next_run.time()
                
                if next_time > end_time:
                    # 超过结束时间，找下一个符合条件的日期
                    return self._find_next_weekday(now, weekdays, start_time)
                else:
                    return next_run
            elif current_time < start_time:
                # 还没到开始时间，设置为今天的开始时间
                return datetime.combine(now.date(), start_time)
            else:
                # 已经过了结束时间，找下一个符合条件的日期
                return self._find_next_weekday(now, weekdays, start_time)
        else:
            # 今天不是指定的周几，找下一个符合条件的日期
            return self._find_next_weekday(now, weekdays, start_time)
    
    def _find_next_weekday(
        self,
        now: datetime,
        weekdays: List[int],
        start_time: dt_time
    ) -> Optional[datetime]:
        """找到下一个符合条件的周几"""
        # Python的weekday(): 0=周一, 1=周二, ..., 6=周日
        # 我们的格式: 1=周一, 2=周二, ..., 7=周日
        current_weekday = now.weekday() + 1
        
        # 找下一个符合条件的日期（最多找7天）
        for i in range(1, 8):
            next_date = now.date() + timedelta(days=i)
            next_weekday = next_date.weekday() + 1
            
            if next_weekday in weekdays:
                return datetime.combine(next_date, start_time)
        
        return None
    
    def _calculate_specific_date_next_run(
        self,
        now: datetime,
        specific_date: datetime.date,
        start_time: dt_time,
        end_time: dt_time,
        interval_minutes: int
    ) -> Optional[datetime]:
        """计算指定日期的下次执行时间"""
        current_date = now.date()
        current_time = now.time()
        
        if current_date < specific_date:
            # 还没到指定日期，返回指定日期的开始时间
            return datetime.combine(specific_date, start_time)
        elif current_date == specific_date:
            # 今天是指定日期
            if start_time <= current_time <= end_time:
                # 当前时间在时间段内
                next_run = now + timedelta(minutes=interval_minutes)
                next_time = next_run.time()
                
                if next_time > end_time:
                    # 超过结束时间，返回None（不再执行）
                    return None
                else:
                    return next_run
            elif current_time < start_time:
                # 还没到开始时间
                return datetime.combine(specific_date, start_time)
            else:
                # 已经过了结束时间，返回None（不再执行）
                return None
        else:
            # 已经过了指定日期，返回None（不再执行）
            return None
    
    def check_and_execute(self, config_id: int) -> Dict[str, Any]:
        """检查并执行外部API任务"""
        try:
            config = self.get_config(config_id)
            if not config:
                return error_response(message="配置不存在")
            
            if not config.enabled:
                return error_response(message="配置未启用")
            
            if config.status != "active":
                return error_response(message="配置状态不是active")
            
            # 调用外部API获取消息
            result = self.api_service.fetch_messages(config_id)
            
            if not result['success']:
                # API调用失败
                config.failure_count += 1
                config.last_error = result.get('error', 'Unknown error')
                config.last_run = datetime.now()
                self.db.commit()
                return error_response(message=f"获取消息失败: {result.get('error')}")
            
            messages = result['messages']
            if not messages:
                logger.info(f"外部API配置 {config.name} 未获取到消息")
                config.last_run = datetime.now()
                self.db.commit()
                return success_response(message="未获取到消息", data={"message_count": 0})
            
            # 将消息添加到队列
            scheduled_time = datetime.now()  # 立即发送
            queue_result = self.api_service.add_messages_to_queue(
                config_id,
                messages,
                scheduled_time
            )
            
            # 更新统计信息
            config.run_count += 1
            config.last_run = datetime.now()
            
            if queue_result['success']:
                config.success_count += 1
                # 计算下次执行时间
                config.next_run = self.calculate_next_run(config.schedule_type, config.schedule_config)
            else:
                config.failure_count += 1
                config.last_error = f"添加消息到队列失败: {', '.join(queue_result.get('errors', []))}"
            
            self.db.commit()
            
            logger.info(
                f"执行外部API配置 {config.name}: "
                f"获取 {len(messages)} 条消息, "
                f"成功添加到队列 {queue_result['added_count']} 条, "
                f"失败 {queue_result['failed_count']} 条"
            )
            
            return success_response(
                data={
                    "message_count": len(messages),
                    "added_count": queue_result['added_count'],
                    "failed_count": queue_result['failed_count'],
                    "errors": queue_result.get('errors', [])
                },
                message="执行成功"
            )
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"执行外部API任务失败: {str(e)}", exc_info=True)
            return error_response(message=f"执行任务失败: {str(e)}")

