"""
仪表板服务

提供仪表板的创建、配置、管理等功能。
"""

import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

from models.statistics import StatisticsDashboard
from models.user import User
from schemas.statistics import *
from services.statistics_service import StatisticsService
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class DashboardService:
    """仪表板服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.statistics_service = StatisticsService(db)
    
    def create_dashboard(self, dashboard_data: StatisticsDashboardCreate, 
                        user_id: int) -> StatisticsDashboardInDB:
        """创建仪表板"""
        try:
            # 验证布局和组件配置
            self._validate_dashboard_config(dashboard_data.layout, dashboard_data.widgets)
            
            # 创建仪表板记录
            db_dashboard = StatisticsDashboard(
                name=dashboard_data.name,
                description=dashboard_data.description,
                layout=dashboard_data.layout,
                widgets=dashboard_data.widgets,
                refresh_interval=dashboard_data.refresh_interval,
                is_public=dashboard_data.is_public,
                created_by=user_id
            )
            
            self.db.add(db_dashboard)
            self.db.commit()
            self.db.refresh(db_dashboard)
            
            logger.info(f"仪表板创建成功: {db_dashboard.name} (ID: {db_dashboard.id})")
            return StatisticsDashboardInDB.model_validate(db_dashboard)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建仪表板失败: {str(e)}")
            raise
    
    def get_dashboard(self, dashboard_id: int, user_id: Optional[int] = None) -> Optional[StatisticsDashboardInDB]:
        """获取仪表板详情"""
        query = self.db.query(StatisticsDashboard).filter(
            StatisticsDashboard.id == dashboard_id
        )
        
        # 权限控制：只能访问公开的或自己创建的仪表板
        if user_id:
            query = query.filter(
                or_(
                    StatisticsDashboard.is_public == True,
                    StatisticsDashboard.created_by == user_id
                )
            )
        else:
            query = query.filter(StatisticsDashboard.is_public == True)
        
        dashboard = query.first()
        
        if dashboard:
            # 更新浏览统计
            dashboard.view_count = (dashboard.view_count or 0) + 1
            dashboard.last_viewed_at = datetime.utcnow()
            self.db.commit()
            
            return StatisticsDashboardInDB.model_validate(dashboard)
        
        return None
    
    def get_dashboards(self, skip: int = 0, limit: int = 100, 
                      user_id: Optional[int] = None,
                      is_public: Optional[bool] = None) -> List[StatisticsDashboardInDB]:
        """获取仪表板列表"""
        query = self.db.query(StatisticsDashboard)
        
        # 应用过滤条件
        if user_id:
            query = query.filter(
                or_(
                    StatisticsDashboard.is_public == True,
                    StatisticsDashboard.created_by == user_id
                )
            )
        
        if is_public is not None:
            query = query.filter(StatisticsDashboard.is_public == is_public)
        
        dashboards = query.order_by(desc(StatisticsDashboard.updated_at)).offset(skip).limit(limit).all()
        return [StatisticsDashboardInDB.model_validate(dashboard) for dashboard in dashboards]
    
    def update_dashboard(self, dashboard_id: int, dashboard_data: StatisticsDashboardUpdate,
                        user_id: int) -> Optional[StatisticsDashboardInDB]:
        """更新仪表板"""
        try:
            dashboard = self.db.query(StatisticsDashboard).filter(
                StatisticsDashboard.id == dashboard_id,
                StatisticsDashboard.created_by == user_id  # 只能更新自己创建的
            ).first()
            
            if not dashboard:
                return None
            
            # 验证新的配置
            if dashboard_data.layout or dashboard_data.widgets:
                layout = dashboard_data.layout or dashboard.layout
                widgets = dashboard_data.widgets or dashboard.widgets
                self._validate_dashboard_config(layout, widgets)
            
            # 更新字段
            update_data = dashboard_data.model_dump(exclude_unset=True)
            for field, value in update_data.items():
                if hasattr(dashboard, field):
                    setattr(dashboard, field, value)
            
            dashboard.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(dashboard)
            
            logger.info(f"仪表板更新成功: {dashboard.name} (ID: {dashboard_id})")
            return StatisticsDashboardInDB.model_validate(dashboard)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新仪表板失败: {str(e)}")
            raise
    
    def delete_dashboard(self, dashboard_id: int, user_id: int) -> bool:
        """删除仪表板"""
        try:
            dashboard = self.db.query(StatisticsDashboard).filter(
                StatisticsDashboard.id == dashboard_id,
                StatisticsDashboard.created_by == user_id  # 只能删除自己创建的
            ).first()
            
            if not dashboard:
                return False
            
            self.db.delete(dashboard)
            self.db.commit()
            
            logger.info(f"仪表板删除成功: {dashboard.name} (ID: {dashboard_id})")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除仪表板失败: {str(e)}")
            raise
    
    def get_dashboard_data(self, dashboard_id: int, 
                          user_id: Optional[int] = None) -> Dict[str, Any]:
        """获取仪表板数据"""
        try:
            # 获取仪表板配置
            dashboard = self.get_dashboard(dashboard_id, user_id)
            if not dashboard:
                raise ValueError("仪表板不存在或无权访问")
            
            # 收集所有组件的数据
            widget_data = {}
            
            for widget in dashboard.widgets:
                widget_id = widget.get("id")
                widget_type = widget.get("type")
                widget_config = widget.get("config", {})
                
                try:
                    data = self._get_widget_data(widget_type, widget_config)
                    widget_data[widget_id] = {
                        "success": True,
                        "data": data,
                        "updated_at": datetime.utcnow().isoformat()
                    }
                except Exception as e:
                    logger.error(f"获取组件数据失败 {widget_id}: {str(e)}")
                    widget_data[widget_id] = {
                        "success": False,
                        "error": str(e),
                        "updated_at": datetime.utcnow().isoformat()
                    }
            
            return {
                "dashboard": dashboard.model_dump(),
                "widget_data": widget_data,
                "last_updated": datetime.utcnow().isoformat()
            }
            
        except Exception as e:
            logger.error(f"获取仪表板数据失败: {str(e)}")
            raise
    
    def _validate_dashboard_config(self, layout: Dict[str, Any], 
                                  widgets: List[Dict[str, Any]]):
        """验证仪表板配置"""
        # 验证布局配置
        required_layout_fields = ["grid", "breakpoints"]
        for field in required_layout_fields:
            if field not in layout:
                raise ValueError(f"布局配置缺少必需字段: {field}")
        
        # 验证组件配置
        widget_ids = set()
        for widget in widgets:
            # 检查必需字段
            required_widget_fields = ["id", "type", "position", "size"]
            for field in required_widget_fields:
                if field not in widget:
                    raise ValueError(f"组件配置缺少必需字段: {field}")
            
            # 检查ID唯一性
            widget_id = widget["id"]
            if widget_id in widget_ids:
                raise ValueError(f"组件ID重复: {widget_id}")
            widget_ids.add(widget_id)
            
            # 验证组件类型
            valid_widget_types = [
                "overview", "chart", "table", "metric", "gauge", 
                "progress", "list", "map", "timeline", "calendar"
            ]
            if widget["type"] not in valid_widget_types:
                raise ValueError(f"无效的组件类型: {widget['type']}")
    
    def _get_widget_data(self, widget_type: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """获取组件数据"""
        # 构建查询参数
        query = StatisticsQuery(
            period=StatisticsPeriod(config.get("period", "day")),
            start_date=config.get("start_date"),
            end_date=config.get("end_date"),
            filters=config.get("filters", {})
        )
        
        if widget_type == "overview":
            return self.statistics_service.get_overview_statistics(query).model_dump()
        
        elif widget_type == "chart":
            chart_type = config.get("chart_type", "messages")
            
            if chart_type == "messages":
                message_stats = self.statistics_service.get_message_statistics(query)
                return {
                    "type": "line",
                    "title": "消息趋势",
                    "data": [point.model_dump() for point in message_stats.message_trends]
                }
            
            elif chart_type == "users":
                user_stats = self.statistics_service.get_user_activity_stats(query)
                return {
                    "type": "line",
                    "title": "用户活跃度",
                    "data": [point.model_dump() for point in user_stats.daily_active_users]
                }
            
            elif chart_type == "faq":
                faq_stats = self.statistics_service.get_faq_statistics(query)
                return {
                    "type": "pie",
                    "title": "FAQ分类分布",
                    "data": [point.model_dump() for point in faq_stats.category_distribution]
                }
        
        elif widget_type == "metric":
            metric_name = config.get("metric", "total_users")
            overview = self.statistics_service.get_overview_statistics(query)
            
            metric_value = getattr(overview, metric_name, 0)
            return {
                "value": metric_value,
                "label": config.get("label", metric_name),
                "unit": config.get("unit", ""),
                "format": config.get("format", "number")
            }
        
        elif widget_type == "table":
            table_type = config.get("table_type", "top_faqs")
            
            if table_type == "top_faqs":
                faq_stats = self.statistics_service.get_faq_statistics(query)
                return {
                    "columns": ["问题", "命中次数", "分类"],
                    "rows": [[faq["question"], faq["hit_count"], faq["category"]] 
                            for faq in faq_stats.top_faqs[:10]]
                }
        
        elif widget_type == "gauge":
            gauge_type = config.get("gauge_type", "faq_hit_rate")
            
            if gauge_type == "faq_hit_rate":
                overview = self.statistics_service.get_overview_statistics(query)
                return {
                    "value": overview.faq_hit_rate,
                    "min": 0,
                    "max": 100,
                    "unit": "%",
                    "thresholds": [
                        {"value": 60, "color": "red"},
                        {"value": 80, "color": "yellow"},
                        {"value": 100, "color": "green"}
                    ]
                }
        
        elif widget_type == "realtime":
            real_time_stats = self.statistics_service.get_real_time_statistics()
            return real_time_stats.model_dump()
        
        else:
            return {"error": f"不支持的组件类型: {widget_type}"}
    
    def get_default_dashboards(self) -> List[Dict[str, Any]]:
        """获取默认仪表板配置"""
        default_dashboards = [
            {
                "name": "运营总览",
                "description": "系统运营核心指标总览",
                "layout": {
                    "grid": {"cols": 12, "rows": 8},
                    "breakpoints": {"lg": 1200, "md": 996, "sm": 768, "xs": 480}
                },
                "widgets": [
                    {
                        "id": "overview_metrics",
                        "type": "overview",
                        "title": "核心指标",
                        "position": {"x": 0, "y": 0},
                        "size": {"w": 6, "h": 2},
                        "config": {"period": "day"}
                    },
                    {
                        "id": "message_trend",
                        "type": "chart",
                        "title": "消息趋势",
                        "position": {"x": 6, "y": 0},
                        "size": {"w": 6, "h": 3},
                        "config": {"chart_type": "messages", "period": "hour"}
                    },
                    {
                        "id": "user_activity",
                        "type": "chart",
                        "title": "用户活跃度",
                        "position": {"x": 0, "y": 2},
                        "size": {"w": 6, "h": 3},
                        "config": {"chart_type": "users", "period": "day"}
                    },
                    {
                        "id": "faq_hit_rate",
                        "type": "gauge",
                        "title": "FAQ命中率",
                        "position": {"x": 6, "y": 3},
                        "size": {"w": 3, "h": 2},
                        "config": {"gauge_type": "faq_hit_rate"}
                    },
                    {
                        "id": "real_time_stats",
                        "type": "realtime",
                        "title": "实时监控",
                        "position": {"x": 9, "y": 3},
                        "size": {"w": 3, "h": 2},
                        "config": {}
                    }
                ]
            },
            {
                "name": "消息分析",
                "description": "消息处理相关分析仪表板",
                "layout": {
                    "grid": {"cols": 12, "rows": 6},
                    "breakpoints": {"lg": 1200, "md": 996, "sm": 768, "xs": 480}
                },
                "widgets": [
                    {
                        "id": "message_volume",
                        "type": "chart",
                        "title": "消息量趋势",
                        "position": {"x": 0, "y": 0},
                        "size": {"w": 8, "h": 3},
                        "config": {"chart_type": "messages", "period": "hour"}
                    },
                    {
                        "id": "response_time",
                        "type": "metric",
                        "title": "平均响应时间",
                        "position": {"x": 8, "y": 0},
                        "size": {"w": 2, "h": 1},
                        "config": {"metric": "response_time_avg", "unit": "ms"}
                    },
                    {
                        "id": "success_rate",
                        "type": "metric",
                        "title": "处理成功率",
                        "position": {"x": 10, "y": 0},
                        "size": {"w": 2, "h": 1},
                        "config": {"metric": "success_rate", "unit": "%"}
                    },
                    {
                        "id": "peak_hours",
                        "type": "chart",
                        "title": "高峰时段分析",
                        "position": {"x": 0, "y": 3},
                        "size": {"w": 6, "h": 3},
                        "config": {"chart_type": "peak_hours"}
                    },
                    {
                        "id": "processing_modules",
                        "type": "chart",
                        "title": "处理模块分布",
                        "position": {"x": 6, "y": 3},
                        "size": {"w": 6, "h": 3},
                        "config": {"chart_type": "processing_modules"}
                    }
                ]
            }
        ]
        
        return default_dashboards
    
    def create_default_dashboard(self, user_id: int, dashboard_name: str) -> StatisticsDashboardInDB:
        """创建默认仪表板"""
        default_dashboards = self.get_default_dashboards()
        
        # 查找指定的默认仪表板
        dashboard_config = None
        for config in default_dashboards:
            if config["name"] == dashboard_name:
                dashboard_config = config
                break
        
        if not dashboard_config:
            raise ValueError(f"未找到默认仪表板: {dashboard_name}")
        
        # 创建仪表板
        dashboard_data = StatisticsDashboardCreate(
            name=dashboard_config["name"],
            description=dashboard_config["description"],
            layout=dashboard_config["layout"],
            widgets=dashboard_config["widgets"],
            is_public=False
        )
        
        return self.create_dashboard(dashboard_data, user_id)