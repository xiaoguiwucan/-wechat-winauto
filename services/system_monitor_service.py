"""
系统监控服务

提供系统性能监控、健康检查、预警管理等功能。
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

from models.system_config import SystemMonitor, SystemAlert
from schemas.system_config import *
from utils.system_monitor import SystemMonitor as MonitorUtil, ServiceHealthChecker
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class SystemMonitorService:
    """系统监控服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.monitor = MonitorUtil()
        self.health_checker = ServiceHealthChecker()
        self._register_default_health_checks()
    
    def _register_default_health_checks(self):
        """注册默认健康检查"""
        try:
            # 数据库健康检查
            from utils.system_monitor import check_database_health
            from config.settings import settings
            
            self.health_checker.register_service(
                'database',
                check_database_health,
                check_interval=60,
                db_url=settings.DATABASE_URL
            )
            
            # 磁盘空间检查
            from utils.system_monitor import check_disk_space
            self.health_checker.register_service(
                'disk_space',
                check_disk_space,
                check_interval=300,
                path='./',
                min_free_gb=1.0
            )
            
            # HTTP端点检查（如果有的话）
            from utils.system_monitor import check_http_endpoint
            self.health_checker.register_service(
                'api_endpoint',
                check_http_endpoint,
                check_interval=120,
                url='http://localhost:8000/api/health',
                expected_status=200
            )
            
        except Exception as e:
            logger.error(f"注册默认健康检查失败: {e}")
    
    def get_system_metrics(self) -> SystemMetrics:
        """获取系统指标"""
        try:
            # 获取综合指标
            metrics = self.monitor.get_comprehensive_metrics()
            
            # 构建响应
            cpu_metrics = metrics.get('cpu', {})
            memory_metrics = metrics.get('memory', {})
            disk_metrics = metrics.get('disk', {})
            network_metrics = metrics.get('network', {})
            process_metrics = metrics.get('processes', {})
            
            return SystemMetrics(
                timestamp=metrics['timestamp'],
                cpu_usage=cpu_metrics.get('usage_percent', 0),
                memory_usage=memory_metrics.get('usage_percent', 0),
                memory_total=int(memory_metrics.get('total_mb', 0)),
                memory_used=int(memory_metrics.get('used_mb', 0)),
                disk_usage=disk_metrics.get('total_usage_percent', 0),
                disk_total=int(disk_metrics.get('total_size_gb', 0)),
                disk_used=int(disk_metrics.get('total_used_gb', 0)),
                network_io={
                    'bytes_sent': network_metrics.get('bytes_sent', 0),
                    'bytes_recv': network_metrics.get('bytes_recv', 0),
                    'packets_sent': network_metrics.get('packets_sent', 0),
                    'packets_recv': network_metrics.get('packets_recv', 0)
                },
                disk_io={
                    'read_bytes': disk_metrics.get('io_read_bytes', 0),
                    'write_bytes': disk_metrics.get('io_write_bytes', 0),
                    'read_count': disk_metrics.get('io_read_count', 0),
                    'write_count': disk_metrics.get('io_write_count', 0)
                },
                load_average=[
                    cpu_metrics.get('load_average_1m', 0),
                    cpu_metrics.get('load_average_5m', 0),
                    cpu_metrics.get('load_average_15m', 0)
                ],
                process_count=process_metrics.get('total_processes', 0),
                thread_count=process_metrics.get('current_process', {}).get('threads', 0)
            )
            
        except Exception as e:
            logger.error(f"获取系统指标失败: {e}")
            raise
    
    def get_system_health(self) -> SystemHealth:
        """获取系统健康状态"""
        try:
            # 检查所有服务
            health_results = self.health_checker.check_all_services()
            
            # 获取系统指标
            system_metrics = self.get_system_metrics()
            
            # 构建服务健康状态列表
            services = []
            for service_name, result in health_results['services'].items():
                services.append(ServiceHealth(
                    service_name=service_name,
                    status=result['status'],
                    response_time=result['response_time'],
                    last_check=result['last_check'],
                    error_message=result.get('error'),
                    metadata=result.get('details', {})
                ))
            
            # 计算运行时间
            import psutil
            boot_time = psutil.boot_time()
            uptime_seconds = datetime.now().timestamp() - boot_time
            uptime_str = self._format_uptime(uptime_seconds)
            
            return SystemHealth(
                overall_status=health_results['overall_status'],
                services=services,
                system_metrics=system_metrics,
                last_updated=health_results['last_updated'],
                uptime=uptime_str
            )
            
        except Exception as e:
            logger.error(f"获取系统健康状态失败: {e}")
            raise
    
    def record_system_metrics(self, metrics: SystemMetrics) -> bool:
        """记录系统指标到数据库"""
        try:
            # 记录综合指标
            monitor_record = SystemMonitor(
                metric_name="system_comprehensive",
                metric_type="composite",
                value=0,  # 综合指标可以设为0
                unit="composite",
                cpu_usage=metrics.cpu_usage,
                memory_usage=metrics.memory_usage,
                memory_total=metrics.memory_total,
                memory_used=metrics.memory_used,
                disk_usage=metrics.disk_usage,
                disk_total=metrics.disk_total,
                disk_used=metrics.disk_used,
                network_io=metrics.network_io,
                disk_io=metrics.disk_io,
                process_count=metrics.process_count,
                thread_count=metrics.thread_count,
                load_average=metrics.load_average,
                collected_at=metrics.timestamp
            )
            
            self.db.add(monitor_record)
            
            # 记录单个指标
            individual_metrics = [
                ("cpu_usage", metrics.cpu_usage, "%"),
                ("memory_usage", metrics.memory_usage, "%"),
                ("disk_usage", metrics.disk_usage, "%"),
                ("process_count", metrics.process_count, "count"),
                ("load_average_1m", metrics.load_average[0] if metrics.load_average else 0, "load")
            ]
            
            for metric_name, value, unit in individual_metrics:
                metric_record = SystemMonitor(
                    metric_name=metric_name,
                    metric_type="gauge",
                    value=value,
                    unit=unit,
                    collected_at=metrics.timestamp
                )
                self.db.add(metric_record)
            
            self.db.commit()
            logger.debug("系统指标记录成功")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"记录系统指标失败: {e}")
            return False
    
    def get_metrics_history(self, metric_name: str, hours: int = 24) -> List[Dict[str, Any]]:
        """获取指标历史数据"""
        try:
            start_time = datetime.utcnow() - timedelta(hours=hours)
            
            records = self.db.query(SystemMonitor).filter(
                SystemMonitor.metric_name == metric_name,
                SystemMonitor.collected_at >= start_time
            ).order_by(SystemMonitor.collected_at).all()
            
            return [
                {
                    'timestamp': record.collected_at,
                    'value': record.value,
                    'tags': record.tags or {}
                }
                for record in records
            ]
            
        except Exception as e:
            logger.error(f"获取指标历史失败: {e}")
            return []
    
    def check_system_alerts(self) -> List[Dict[str, Any]]:
        """检查系统预警"""
        try:
            # 获取当前系统指标
            metrics = self.get_system_metrics()
            
            # 检查预警
            alerts = self.monitor.check_alerts({
                'cpu': {'usage_percent': metrics.cpu_usage},
                'memory': {'usage_percent': metrics.memory_usage},
                'disk': {'total_usage_percent': metrics.disk_usage},
                'cpu_load': {'load_average_1m': metrics.load_average[0] if metrics.load_average else 0}
            })
            
            # 处理预警
            triggered_alerts = []
            for alert in alerts:
                # 创建或更新预警记录
                alert_record = self._create_or_update_alert(alert, metrics.timestamp)
                if alert_record:
                    triggered_alerts.append({
                        'id': alert_record.id,
                        'type': alert['type'],
                        'level': alert['level'],
                        'message': alert['message'],
                        'value': alert['value'],
                        'threshold': alert['threshold'],
                        'timestamp': metrics.timestamp
                    })
            
            return triggered_alerts
            
        except Exception as e:
            logger.error(f"检查系统预警失败: {e}")
            return []
    
    def create_alert(self, alert_data: Dict[str, Any], user_id: int) -> SystemAlert:
        """创建预警规则"""
        try:
            alert = SystemAlert(
                alert_type=alert_data['alert_type'],
                level=alert_data['level'],
                title=alert_data['title'],
                message=alert_data['message'],
                details=alert_data.get('details', {}),
                source_type=alert_data.get('source_type', 'manual'),
                source_id=alert_data.get('source_id'),
                notification_channels=alert_data.get('notification_channels', []),
                created_at=datetime.utcnow()
            )
            
            self.db.add(alert)
            self.db.commit()
            self.db.refresh(alert)
            
            logger.info(f"预警创建成功: {alert.title}")
            return alert
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建预警失败: {e}")
            raise
    
    def get_alerts(self, skip: int = 0, limit: int = 100, 
                  level: Optional[str] = None,
                  is_active: Optional[bool] = None,
                  is_acknowledged: Optional[bool] = None) -> List[SystemAlert]:
        """获取预警列表"""
        try:
            query = self.db.query(SystemAlert)
            
            if level:
                query = query.filter(SystemAlert.level == level)
            
            if is_active is not None:
                query = query.filter(SystemAlert.is_active == is_active)
            
            if is_acknowledged is not None:
                query = query.filter(SystemAlert.is_acknowledged == is_acknowledged)
            
            return query.order_by(desc(SystemAlert.created_at)).offset(skip).limit(limit).all()
            
        except Exception as e:
            logger.error(f"获取预警列表失败: {e}")
            return []
    
    def acknowledge_alert(self, alert_id: int, user_id: int, note: Optional[str] = None) -> bool:
        """确认预警"""
        try:
            alert = self.db.query(SystemAlert).filter(
                SystemAlert.id == alert_id
            ).first()
            
            if not alert:
                return False
            
            alert.is_acknowledged = True
            alert.acknowledged_by = user_id
            alert.acknowledged_at = datetime.utcnow()
            alert.acknowledged_note = note
            alert.updated_at = datetime.utcnow()
            
            self.db.commit()
            
            logger.info(f"预警确认成功: {alert.title}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"确认预警失败: {e}")
            return False
    
    def resolve_alert(self, alert_id: int, resolution_note: Optional[str] = None) -> bool:
        """解决预警"""
        try:
            alert = self.db.query(SystemAlert).filter(
                SystemAlert.id == alert_id
            ).first()
            
            if not alert:
                return False
            
            alert.is_active = False
            alert.resolved_at = datetime.utcnow()
            alert.resolution_note = resolution_note
            alert.updated_at = datetime.utcnow()
            
            self.db.commit()
            
            logger.info(f"预警解决成功: {alert.title}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"解决预警失败: {e}")
            return False
    
    def get_database_status(self) -> DatabaseStatus:
        """获取数据库状态"""
        try:
            # 获取数据库大小
            from config.settings import settings
            
            database_size = 0
            table_count = 0
            
            if settings.DATABASE_URL.startswith("sqlite"):
                import os
                db_path = settings.DATABASE_URL.replace("sqlite:///", "")
                if os.path.exists(db_path):
                    database_size = os.path.getsize(db_path) // (1024 * 1024)  # MB
                
                # 获取表数量
                from sqlalchemy import inspect
                from database.base import engine
                inspector = inspect(engine)
                table_count = len(inspector.get_table_names())
            
            return DatabaseStatus(
                database_type="SQLite",
                database_size=database_size,
                table_count=table_count,
                connection_count=1,  # SQLite是单连接
                query_count_per_second=0.0,  # 需要实际监控
                slow_query_count=0,  # 需要实际监控
                last_backup=None,  # 从备份记录获取
                index_efficiency=95.0  # 模拟值
            )
            
        except Exception as e:
            logger.error(f"获取数据库状态失败: {e}")
            raise
    
    def get_cache_status(self) -> CacheStatus:
        """获取缓存状态"""
        try:
            # 这里返回模拟数据，实际需要连接到Redis等缓存系统
            return CacheStatus(
                cache_type="Memory",
                total_keys=100,
                memory_usage=10,  # MB
                hit_rate=85.5,
                evictions=5,
                connections=1,
                last_updated=datetime.utcnow()
            )
            
        except Exception as e:
            logger.error(f"获取缓存状态失败: {e}")
            raise
    
    def _create_or_update_alert(self, alert_info: Dict[str, Any], 
                               timestamp: datetime) -> Optional[SystemAlert]:
        """创建或更新预警记录"""
        try:
            # 查找现有的同类型预警
            existing_alert = self.db.query(SystemAlert).filter(
                SystemAlert.alert_type == alert_info['type'],
                SystemAlert.is_active == True
            ).first()
            
            if existing_alert:
                # 更新现有预警
                existing_alert.message = alert_info['message']
                existing_alert.details = {
                    'current_value': alert_info['value'],
                    'threshold': alert_info['threshold'],
                    'last_triggered': timestamp.isoformat()
                }
                existing_alert.updated_at = datetime.utcnow()
                
                self.db.commit()
                return existing_alert
            else:
                # 创建新预警
                new_alert = SystemAlert(
                    alert_type=alert_info['type'],
                    level=alert_info['level'],
                    title=f"系统{alert_info['type']}预警",
                    message=alert_info['message'],
                    details={
                        'current_value': alert_info['value'],
                        'threshold': alert_info['threshold'],
                        'first_triggered': timestamp.isoformat()
                    },
                    source_type='system',
                    source_id=alert_info['type'],
                    is_active=True,
                    created_at=datetime.utcnow()
                )
                
                self.db.add(new_alert)
                self.db.commit()
                self.db.refresh(new_alert)
                
                return new_alert
                
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建或更新预警失败: {e}")
            return None
    
    def _format_uptime(self, seconds: float) -> str:
        """格式化运行时间"""
        days = int(seconds // 86400)
        hours = int((seconds % 86400) // 3600)
        minutes = int((seconds % 3600) // 60)
        
        if days > 0:
            return f"{days}天 {hours}小时 {minutes}分钟"
        elif hours > 0:
            return f"{hours}小时 {minutes}分钟"
        else:
            return f"{minutes}分钟"
    
    def update_alert_thresholds(self, thresholds: Dict[str, float]):
        """更新预警阈值"""
        try:
            self.monitor.update_alert_thresholds(thresholds)
            logger.info(f"预警阈值更新成功: {thresholds}")
        except Exception as e:
            logger.error(f"更新预警阈值失败: {e}")
    
    def cleanup_old_metrics(self, days: int = 30) -> Tuple[int, int]:
        """清理旧的监控数据"""
        try:
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            deleted_count = self.db.query(SystemMonitor).filter(
                SystemMonitor.collected_at < cutoff_date
            ).delete()
            
            self.db.commit()
            
            logger.info(f"清理旧监控数据完成: 删除 {deleted_count} 条记录")
            return deleted_count, 0
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"清理旧监控数据失败: {e}")
            return 0, 0