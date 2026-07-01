"""
统计预警服务

提供统计预警的配置、检查、通知等功能。
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

from models.statistics import StatisticsAlert
from models.user import User
from schemas.statistics import StatisticsAlert as StatisticsAlertSchema
from services.statistics_service import StatisticsService
from utils.statistics_calculator import AlertChecker
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class AlertService:
    """预警服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.statistics_service = StatisticsService(db)
        self.alert_checker = AlertChecker(db)
    
    def create_alert(self, alert_data: Dict[str, Any], user_id: int) -> StatisticsAlert:
        """创建预警规则"""
        try:
            # 验证预警配置
            self._validate_alert_config(alert_data)
            
            # 创建预警记录
            db_alert = StatisticsAlert(
                name=alert_data["name"],
                description=alert_data.get("description"),
                metric=alert_data["metric"],
                metric_params=alert_data.get("metric_params", {}),
                threshold=alert_data["threshold"],
                operator=alert_data["operator"],
                check_interval=alert_data.get("check_interval", 300),
                consecutive_count=alert_data.get("consecutive_count", 1),
                recovery_threshold=alert_data.get("recovery_threshold"),
                notification_channels=alert_data.get("notification_channels", []),
                notification_users=alert_data.get("notification_users", []),
                notification_groups=alert_data.get("notification_groups", []),
                notification_template=alert_data.get("notification_template"),
                level=alert_data.get("level", "warning"),
                priority=alert_data.get("priority", 5),
                is_enabled=alert_data.get("is_enabled", True),
                silence_duration=alert_data.get("silence_duration"),
                created_by=user_id
            )
            
            self.db.add(db_alert)
            self.db.commit()
            self.db.refresh(db_alert)
            
            logger.info(f"预警规则创建成功: {db_alert.name} (ID: {db_alert.id})")
            return db_alert
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建预警规则失败: {str(e)}")
            raise
    
    def get_alert(self, alert_id: int) -> Optional[StatisticsAlert]:
        """获取预警规则详情"""
        return self.db.query(StatisticsAlert).filter(
            StatisticsAlert.id == alert_id
        ).first()
    
    def get_alerts(self, skip: int = 0, limit: int = 100,
                  is_enabled: Optional[bool] = None,
                  level: Optional[str] = None,
                  user_id: Optional[int] = None) -> List[StatisticsAlert]:
        """获取预警规则列表"""
        query = self.db.query(StatisticsAlert)
        
        if is_enabled is not None:
            query = query.filter(StatisticsAlert.is_enabled == is_enabled)
        
        if level:
            query = query.filter(StatisticsAlert.level == level)
        
        if user_id:
            query = query.filter(StatisticsAlert.created_by == user_id)
        
        return query.order_by(desc(StatisticsAlert.created_at)).offset(skip).limit(limit).all()
    
    def update_alert(self, alert_id: int, alert_data: Dict[str, Any]) -> Optional[StatisticsAlert]:
        """更新预警规则"""
        try:
            alert = self.db.query(StatisticsAlert).filter(
                StatisticsAlert.id == alert_id
            ).first()
            
            if not alert:
                return None
            
            # 验证新的配置
            if any(key in alert_data for key in ["metric", "threshold", "operator"]):
                test_config = {
                    "metric": alert_data.get("metric", alert.metric),
                    "threshold": alert_data.get("threshold", alert.threshold),
                    "operator": alert_data.get("operator", alert.operator)
                }
                self._validate_alert_config(test_config)
            
            # 更新字段
            for field, value in alert_data.items():
                if hasattr(alert, field):
                    setattr(alert, field, value)
            
            alert.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(alert)
            
            logger.info(f"预警规则更新成功: {alert.name} (ID: {alert_id})")
            return alert
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新预警规则失败: {str(e)}")
            raise
    
    def delete_alert(self, alert_id: int) -> bool:
        """删除预警规则"""
        try:
            alert = self.db.query(StatisticsAlert).filter(
                StatisticsAlert.id == alert_id
            ).first()
            
            if not alert:
                return False
            
            self.db.delete(alert)
            self.db.commit()
            
            logger.info(f"预警规则删除成功: {alert.name} (ID: {alert_id})")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除预警规则失败: {str(e)}")
            raise
    
    def check_all_alerts(self) -> List[Dict[str, Any]]:
        """检查所有启用的预警规则"""
        alerts = self.db.query(StatisticsAlert).filter(
            StatisticsAlert.is_enabled == True
        ).all()
        
        results = []
        
        for alert in alerts:
            try:
                # 检查是否在静默期
                if alert.silenced_until and alert.silenced_until > datetime.utcnow():
                    continue
                
                # 检查是否需要检查（根据检查间隔）
                if (alert.last_check_at and 
                    datetime.utcnow() - alert.last_check_at < timedelta(seconds=alert.check_interval)):
                    continue
                
                # 获取当前指标值
                current_value = self._get_metric_value(alert.metric, alert.metric_params)
                
                # 评估预警
                evaluation = self.alert_checker.evaluate_alert({
                    "threshold": alert.threshold,
                    "operator": alert.operator,
                    "recovery_threshold": alert.recovery_threshold
                }, current_value)
                
                # 更新预警状态
                self._update_alert_status(alert, evaluation)
                
                results.append({
                    "alert_id": alert.id,
                    "alert_name": alert.name,
                    "metric": alert.metric,
                    "current_value": current_value,
                    "threshold": alert.threshold,
                    "is_triggered": evaluation["is_triggered"],
                    "is_recovered": evaluation["is_recovered"],
                    "level": alert.level
                })
                
            except Exception as e:
                logger.error(f"检查预警失败 {alert.id}: {str(e)}")
                results.append({
                    "alert_id": alert.id,
                    "alert_name": alert.name,
                    "error": str(e)
                })
        
        return results
    
    def trigger_alert(self, alert_id: int, force: bool = False) -> Dict[str, Any]:
        """手动触发预警"""
        try:
            alert = self.db.query(StatisticsAlert).filter(
                StatisticsAlert.id == alert_id
            ).first()
            
            if not alert:
                raise ValueError("预警规则不存在")
            
            # 获取当前指标值
            current_value = self._get_metric_value(alert.metric, alert.metric_params)
            
            # 发送通知
            notification_result = self._send_notification(alert, current_value, force)
            
            # 更新触发状态
            alert.is_triggered = True
            alert.current_value = current_value
            alert.last_triggered_at = datetime.utcnow()
            alert.trigger_count += 1
            
            self.db.commit()
            
            return {
                "success": True,
                "alert_name": alert.name,
                "current_value": current_value,
                "notification_sent": notification_result["sent"],
                "notification_channels": notification_result["channels"]
            }
            
        except Exception as e:
            logger.error(f"触发预警失败: {str(e)}")
            raise
    
    def silence_alert(self, alert_id: int, duration_seconds: int) -> bool:
        """静默预警"""
        try:
            alert = self.db.query(StatisticsAlert).filter(
                StatisticsAlert.id == alert_id
            ).first()
            
            if not alert:
                return False
            
            alert.silenced_until = datetime.utcnow() + timedelta(seconds=duration_seconds)
            self.db.commit()
            
            logger.info(f"预警静默成功: {alert.name} (ID: {alert_id}), 静默{duration_seconds}秒")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"静默预警失败: {str(e)}")
            raise
    
    def _validate_alert_config(self, config: Dict[str, Any]):
        """验证预警配置"""
        required_fields = ["metric", "threshold", "operator"]
        for field in required_fields:
            if field not in config:
                raise ValueError(f"预警配置缺少必需字段: {field}")
        
        # 验证操作符
        valid_operators = [">", ">=", "<", "<=", "==", "!="]
        if config["operator"] not in valid_operators:
            raise ValueError(f"无效的操作符: {config['operator']}")
        
        # 验证阈值
        if not isinstance(config["threshold"], (int, float)):
            raise ValueError("阈值必须是数字")
        
        # 验证指标名称
        valid_metrics = [
            "total_users", "active_users", "total_messages", "message_success_rate",
            "faq_hit_rate", "keyword_hit_rate", "avg_response_time", "error_rate",
            "llm_requests", "llm_success_rate", "system_load", "memory_usage"
        ]
        if config["metric"] not in valid_metrics:
            raise ValueError(f"不支持的指标: {config['metric']}")
    
    def _get_metric_value(self, metric: str, params: Dict[str, Any]) -> float:
        """获取指标当前值"""
        try:
            from schemas.statistics import StatisticsQuery, StatisticsPeriod
            
            # 构建查询参数
            query = StatisticsQuery(
                period=StatisticsPeriod.DAY,
                **params
            )
            
            if metric == "total_users":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.total_users)
            
            elif metric == "active_users":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.active_users_today)
            
            elif metric == "total_messages":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.total_messages)
            
            elif metric == "message_success_rate":
                message_stats = self.statistics_service.get_message_statistics(query)
                return float(message_stats.success_rate)
            
            elif metric == "faq_hit_rate":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.faq_hit_rate)
            
            elif metric == "keyword_hit_rate":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.keyword_hit_rate)
            
            elif metric == "avg_response_time":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.response_time_avg)
            
            elif metric == "error_rate":
                # 计算错误率（需要从系统日志获取）
                return 2.5  # 模拟值
            
            elif metric == "llm_requests":
                overview = self.statistics_service.get_overview_statistics(query)
                return float(overview.llm_requests_today)
            
            elif metric == "system_load":
                real_time = self.statistics_service.get_real_time_statistics()
                return float(real_time.system_load)
            
            elif metric == "memory_usage":
                real_time = self.statistics_service.get_real_time_statistics()
                return float(real_time.memory_usage)
            
            else:
                raise ValueError(f"不支持的指标: {metric}")
                
        except Exception as e:
            logger.error(f"获取指标值失败 {metric}: {str(e)}")
            return 0.0
    
    def _update_alert_status(self, alert: StatisticsAlert, evaluation: Dict[str, Any]):
        """更新预警状态"""
        try:
            # 更新检查时间和当前值
            alert.last_check_at = datetime.utcnow()
            alert.current_value = evaluation["current_value"]
            
            # 处理触发逻辑
            if evaluation["is_triggered"] and not alert.is_triggered:
                # 新触发
                alert.is_triggered = True
                alert.last_triggered_at = datetime.utcnow()
                alert.trigger_count += 1
                
                # 发送通知
                self._send_notification(alert, evaluation["current_value"])
                
            elif evaluation["is_recovered"] and alert.is_triggered:
                # 恢复
                alert.is_triggered = False
                
                # 发送恢复通知
                self._send_recovery_notification(alert, evaluation["current_value"])
            
            self.db.commit()
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新预警状态失败: {str(e)}")
    
    def _send_notification(self, alert: StatisticsAlert, current_value: float, 
                          force: bool = False) -> Dict[str, Any]:
        """发送预警通知"""
        try:
            # 检查通知频率限制
            if not force and alert.last_triggered_at:
                min_interval = 300  # 5分钟最小间隔
                if (datetime.utcnow() - alert.last_triggered_at).total_seconds() < min_interval:
                    return {"sent": False, "reason": "频率限制", "channels": []}
            
            notification_channels = alert.notification_channels or []
            sent_channels = []
            
            # 构建通知消息
            message = self._build_notification_message(alert, current_value, "triggered")
            
            # 发送到各个渠道
            for channel in notification_channels:
                try:
                    if channel == "email":
                        self._send_email_notification(alert, message)
                        sent_channels.append("email")
                    
                    elif channel == "wechat":
                        self._send_wechat_notification(alert, message)
                        sent_channels.append("wechat")
                    
                    elif channel == "webhook":
                        self._send_webhook_notification(alert, message, current_value)
                        sent_channels.append("webhook")
                    
                except Exception as e:
                    logger.error(f"发送通知失败 {channel}: {str(e)}")
            
            return {
                "sent": len(sent_channels) > 0,
                "channels": sent_channels,
                "message": message
            }
            
        except Exception as e:
            logger.error(f"发送预警通知失败: {str(e)}")
            return {"sent": False, "error": str(e), "channels": []}
    
    def _send_recovery_notification(self, alert: StatisticsAlert, current_value: float):
        """发送恢复通知"""
        try:
            message = self._build_notification_message(alert, current_value, "recovered")
            
            for channel in alert.notification_channels or []:
                try:
                    if channel == "email":
                        self._send_email_notification(alert, message)
                    elif channel == "wechat":
                        self._send_wechat_notification(alert, message)
                    elif channel == "webhook":
                        self._send_webhook_notification(alert, message, current_value)
                except Exception as e:
                    logger.error(f"发送恢复通知失败 {channel}: {str(e)}")
                    
        except Exception as e:
            logger.error(f"发送恢复通知失败: {str(e)}")
    
    def _build_notification_message(self, alert: StatisticsAlert, 
                                   current_value: float, status: str) -> str:
        """构建通知消息"""
        if alert.notification_template:
            # 使用自定义模板
            template = alert.notification_template
            template = template.replace("{alert_name}", alert.name)
            template = template.replace("{metric}", alert.metric)
            template = template.replace("{current_value}", str(current_value))
            template = template.replace("{threshold}", str(alert.threshold))
            template = template.replace("{status}", status)
            template = template.replace("{time}", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            return template
        else:
            # 使用默认模板
            if status == "triggered":
                return (f"【预警触发】{alert.name}\n"
                       f"指标: {alert.metric}\n"
                       f"当前值: {current_value}\n"
                       f"阈值: {alert.threshold}\n"
                       f"级别: {alert.level}\n"
                       f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            else:
                return (f"【预警恢复】{alert.name}\n"
                       f"指标: {alert.metric}\n"
                       f"当前值: {current_value}\n"
                       f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    def _send_email_notification(self, alert: StatisticsAlert, message: str):
        """发送邮件通知"""
        # 这里应该集成邮件发送服务
        logger.info(f"邮件通知: {alert.name} - {message}")
    
    def _send_wechat_notification(self, alert: StatisticsAlert, message: str):
        """发送微信通知"""
        # 这里应该集成微信通知服务
        logger.info(f"微信通知: {alert.name} - {message}")
    
    def _send_webhook_notification(self, alert: StatisticsAlert, message: str, current_value: float):
        """发送Webhook通知"""
        # 这里应该发送HTTP请求到指定的webhook地址
        logger.info(f"Webhook通知: {alert.name} - {message}")
    
    def get_alert_templates(self) -> List[Dict[str, Any]]:
        """获取预警模板"""
        templates = [
            {
                "name": "用户活跃度预警",
                "description": "监控日活跃用户数量",
                "metric": "active_users",
                "threshold": 50,
                "operator": "<",
                "level": "warning",
                "check_interval": 3600
            },
            {
                "name": "消息处理成功率预警",
                "description": "监控消息处理成功率",
                "metric": "message_success_rate",
                "threshold": 90,
                "operator": "<",
                "level": "error",
                "check_interval": 300
            },
            {
                "name": "FAQ命中率预警",
                "description": "监控FAQ命中率",
                "metric": "faq_hit_rate",
                "threshold": 60,
                "operator": "<",
                "level": "warning",
                "check_interval": 1800
            },
            {
                "name": "响应时间预警",
                "description": "监控平均响应时间",
                "metric": "avg_response_time",
                "threshold": 2000,
                "operator": ">",
                "level": "error",
                "check_interval": 600
            },
            {
                "name": "系统负载预警",
                "description": "监控系统负载",
                "metric": "system_load",
                "threshold": 80,
                "operator": ">",
                "level": "critical",
                "check_interval": 300
            }
        ]
        
        return templates