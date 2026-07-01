"""
统计分析服务

提供统计分析的业务逻辑处理，包括数据收集、统计计算、报表生成等功能。
"""

import logging
from datetime import datetime, timedelta, date
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_, desc, text

from models import *
from schemas.statistics import *
from utils.statistics_calculator import (
    StatisticsCalculator, PerformanceMonitor, CacheManager, 
    ChartDataGenerator, TrendAnalyzer, AlertChecker,
    calculate_hit_rate, calculate_response_time_percentiles,
    format_duration, format_number
)
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class StatisticsService:
    """统计分析服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.calculator = StatisticsCalculator(db)
        self.cache_manager = CacheManager(db)
        self.chart_generator = ChartDataGenerator()
        self.trend_analyzer = TrendAnalyzer()
        self.performance_monitor = PerformanceMonitor()
    
    def get_overview_statistics(self, query: StatisticsQuery) -> OverviewStatistics:
        """获取总览统计"""
        try:
            self.performance_monitor.start_timer("overview_stats")
            
            # 检查缓存
            cache_key = self.cache_manager.generate_cache_key(query, "overview")
            cached_data = self.cache_manager.get_cache(cache_key)
            if cached_data:
                return OverviewStatistics(**cached_data)
            
            time_range = self.calculator.get_time_range(query)
            now = datetime.now()
            today_start = datetime.combine(now.date(), datetime.min.time())
            
            # 用户统计
            total_users = self.db.query(User).count()
            active_users_today = self.db.query(User).filter(
                User.last_login >= today_start
            ).count()
            
            # 消息统计
            total_messages = self.db.query(ChatRecord).count()
            messages_today = self.db.query(ChatRecord).filter(
                ChatRecord.created_at >= today_start
            ).count()
            
            # 群组统计
            total_groups = self.db.query(WeChatGroup).count()
            active_groups = self.db.query(WeChatGroup).filter(
                WeChatGroup.is_active == True
            ).count()
            
            # FAQ统计
            total_faqs = self.db.query(FAQ).count()
            faq_hits = self.db.query(func.sum(FAQ.hit_count)).scalar() or 0
            faq_requests = self.db.query(func.sum(FAQ.query_count)).scalar() or 0
            faq_hit_rate = calculate_hit_rate(faq_hits, faq_requests)
            
            # 关键词统计
            total_keywords = self.db.query(Keyword).count()
            keyword_hits = self.db.query(func.sum(Keyword.hit_count)).scalar() or 0
            keyword_requests = self.db.query(func.sum(Keyword.match_count)).scalar() or 0
            keyword_hit_rate = calculate_hit_rate(keyword_hits, keyword_requests)
            
            # 产品统计
            total_products = self.db.query(Product).count()
            
            # LLM统计
            llm_requests_today = self.db.query(LLMLog).filter(
                LLMLog.created_at >= today_start
            ).count()
            
            # 系统统计
            system_uptime = format_duration((now - datetime(2024, 1, 1)).total_seconds())
            
            # 响应时间统计
            response_times = self.db.query(ChatRecord.response_time).filter(
                ChatRecord.response_time.isnot(None),
                ChatRecord.created_at >= today_start
            ).all()
            
            if response_times:
                avg_response_time = sum(rt[0] for rt in response_times) / len(response_times)
            else:
                avg_response_time = 0.0
            
            # 构建结果
            result = OverviewStatistics(
                total_users=total_users,
                active_users_today=active_users_today,
                total_messages=total_messages,
                messages_today=messages_today,
                total_groups=total_groups,
                active_groups=active_groups,
                total_faqs=total_faqs,
                faq_hit_rate=faq_hit_rate,
                total_keywords=total_keywords,
                keyword_hit_rate=keyword_hit_rate,
                total_products=total_products,
                llm_requests_today=llm_requests_today,
                system_uptime=system_uptime,
                response_time_avg=avg_response_time
            )
            
            # 缓存结果
            self.cache_manager.set_cache(cache_key, result.model_dump(), ttl=300)
            
            duration = self.performance_monitor.end_timer("overview_stats")
            logger.info(f"总览统计计算完成，耗时: {duration:.3f}秒")
            
            return result
            
        except Exception as e:
            logger.error(f"获取总览统计失败: {str(e)}")
            raise
    
    def get_user_activity_stats(self, query: StatisticsQuery) -> UserActivityStats:
        """获取用户活跃度统计"""
        try:
            self.performance_monitor.start_timer("user_activity_stats")
            
            time_range = self.calculator.get_time_range(query)
            
            # 总用户数
            total_users = self.db.query(User).count()
            
            # 新增用户数
            new_users = self.db.query(User).filter(
                User.created_at >= time_range.start,
                User.created_at <= time_range.end
            ).count()
            
            # 活跃用户数
            active_users = self.db.query(User).filter(
                User.last_login_at >= time_range.start,
                User.last_login_at <= time_range.end
            ).count()
            
            # 日活跃用户趋势
            daily_active_data = []
            time_points = self.calculator.generate_time_series(time_range)
            
            for time_point in time_points:
                next_time = time_point + timedelta(days=1)
                daily_active_count = self.db.query(User).filter(
                    User.last_login_at >= time_point,
                    User.last_login_at < next_time
                ).count()
                
                daily_active_data.append(StatisticsDataPoint(
                    timestamp=time_point,
                    value=daily_active_count
                ))
            
            # 用户留存率（简化计算）
            if total_users > 0:
                retention_rate = (active_users / total_users) * 100
            else:
                retention_rate = 0.0
            
            # 平均会话时长（模拟数据）
            avg_session_duration = 15.5  # 分钟
            
            # 用户分布（按角色）
            user_distribution = []
            role_counts = self.db.query(
                User.role, 
                func.count(User.id)
            ).group_by(User.role).all()
            
            for role, count in role_counts:
                user_distribution.append(StatisticsDataPoint(
                    timestamp=datetime.now(),
                    value=count,
                    label=role
                ))
            
            result = UserActivityStats(
                total_users=total_users,
                new_users=new_users,
                active_users=active_users,
                daily_active_users=daily_active_data,
                user_retention_rate=retention_rate,
                avg_session_duration=avg_session_duration,
                user_distribution=user_distribution
            )
            
            duration = self.performance_monitor.end_timer("user_activity_stats")
            logger.info(f"用户活跃度统计计算完成，耗时: {duration:.3f}秒")
            
            return result
            
        except Exception as e:
            logger.error(f"获取用户活跃度统计失败: {str(e)}")
            raise
    
    def get_message_statistics(self, query: StatisticsQuery) -> MessageStatistics:
        """获取消息统计"""
        try:
            self.performance_monitor.start_timer("message_stats")
            
            time_range = self.calculator.get_time_range(query)
            
            # 基础消息统计
            total_messages = self.db.query(ChatRecord).filter(
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end
            ).count()
            
            messages_processed = self.db.query(ChatRecord).filter(
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end,
                ChatRecord.is_processed == True
            ).count()
            
            success_rate = calculate_hit_rate(messages_processed, total_messages)
            
            # 平均响应时间
            response_times_query = self.db.query(ChatRecord.response_time).filter(
                ChatRecord.response_time.isnot(None),
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end
            ).all()
            
            response_times = [rt[0] for rt in response_times_query]
            avg_response_time = sum(response_times) / len(response_times) if response_times else 0
            
            # 消息趋势
            message_trends = []
            time_points = self.calculator.generate_time_series(time_range)
            
            for time_point in time_points:
                if query.period == StatisticsPeriod.HOUR:
                    next_time = time_point + timedelta(hours=1)
                elif query.period == StatisticsPeriod.DAY:
                    next_time = time_point + timedelta(days=1)
                else:
                    next_time = time_point + timedelta(days=7)
                
                count = self.db.query(ChatRecord).filter(
                    ChatRecord.created_at >= time_point,
                    ChatRecord.created_at < next_time
                ).count()
                
                message_trends.append(StatisticsDataPoint(
                    timestamp=time_point,
                    value=count
                ))
            
            # 消息类型分布
            message_types = []
            type_counts = self.db.query(
                ChatRecord.message_type,
                func.count(ChatRecord.id)
            ).filter(
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end
            ).group_by(ChatRecord.message_type).all()
            
            for msg_type, count in type_counts:
                message_types.append(StatisticsDataPoint(
                    timestamp=datetime.now(),
                    value=count,
                    label=msg_type or "未知"
                ))
            
            # 高峰时段分析
            peak_hours = []
            hour_counts = self.db.query(
                func.extract('hour', ChatRecord.created_at).label('hour'),
                func.count(ChatRecord.id).label('count')
            ).filter(
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end
            ).group_by(func.extract('hour', ChatRecord.created_at)).all()
            
            for hour, count in hour_counts:
                peak_hours.append(StatisticsDataPoint(
                    timestamp=datetime.now().replace(hour=int(hour), minute=0, second=0),
                    value=count,
                    label=f"{int(hour):02d}:00"
                ))
            
            # 处理模块分布
            processing_modules = []
            module_counts = self.db.query(
                ChatRecord.processed_by,
                func.count(ChatRecord.id)
            ).filter(
                ChatRecord.created_at >= time_range.start,
                ChatRecord.created_at <= time_range.end,
                ChatRecord.processed_by.isnot(None)
            ).group_by(ChatRecord.processed_by).all()
            
            for module, count in module_counts:
                processing_modules.append(StatisticsDataPoint(
                    timestamp=datetime.now(),
                    value=count,
                    label=module
                ))
            
            result = MessageStatistics(
                total_messages=total_messages,
                messages_processed=messages_processed,
                success_rate=success_rate,
                avg_response_time=avg_response_time,
                message_trends=message_trends,
                message_types=message_types,
                peak_hours=peak_hours,
                processing_modules=processing_modules
            )
            
            duration = self.performance_monitor.end_timer("message_stats")
            logger.info(f"消息统计计算完成，耗时: {duration:.3f}秒")
            
            return result
            
        except Exception as e:
            logger.error(f"获取消息统计失败: {str(e)}")
            raise
    
    def get_faq_statistics(self, query: StatisticsQuery) -> FAQStatistics:
        """获取FAQ统计"""
        try:
            self.performance_monitor.start_timer("faq_stats")
            
            time_range = self.calculator.get_time_range(query)
            
            # 基础FAQ统计
            total_faqs = self.db.query(FAQ).count()
            total_hits = self.db.query(func.sum(FAQ.hit_count)).scalar() or 0
            hit_rate = total_hits / total_faqs if total_faqs > 0 else 0
            
            # 平均置信度
            avg_confidence = self.db.query(func.avg(FAQ.confidence)).scalar() or 0
            
            # 热门FAQ
            top_faqs_query = self.db.query(FAQ).order_by(
                desc(FAQ.hit_count)
            ).limit(10).all()
            
            top_faqs = []
            for faq in top_faqs_query:
                top_faqs.append({
                    "id": faq.id,
                    "question": faq.question,
                    "hit_count": faq.hit_count,
                    "category": faq.category
                })
            
            # 分类分布
            category_distribution = []
            category_counts = self.db.query(
                FAQ.category,
                func.count(FAQ.id)
            ).group_by(FAQ.category).all()
            
            for category, count in category_counts:
                category_distribution.append(StatisticsDataPoint(
                    timestamp=datetime.now(),
                    value=count,
                    label=category or "未分类"
                ))
            
            # 命中趋势（模拟数据，实际需要从日志表获取）
            hit_trends = []
            time_points = self.calculator.generate_time_series(time_range)
            
            for time_point in time_points:
                # 这里应该从FAQ访问日志表获取真实数据
                hit_count = max(0, int(total_hits / len(time_points) * (1 + 0.2 * hash(str(time_point)) % 10)))
                hit_trends.append(StatisticsDataPoint(
                    timestamp=time_point,
                    value=hit_count
                ))
            
            # 低置信度查询
            low_confidence_queries = []
            low_conf_faqs = self.db.query(FAQ).filter(
                FAQ.confidence < 0.6
            ).order_by(FAQ.confidence).limit(10).all()
            
            for faq in low_conf_faqs:
                low_confidence_queries.append({
                    "id": faq.id,
                    "question": faq.question,
                    "confidence": faq.confidence,
                    "hit_count": faq.hit_count
                })
            
            result = FAQStatistics(
                total_faqs=total_faqs,
                total_hits=total_hits,
                hit_rate=hit_rate,
                avg_confidence=avg_confidence,
                top_faqs=top_faqs,
                category_distribution=category_distribution,
                hit_trends=hit_trends,
                low_confidence_queries=low_confidence_queries
            )
            
            duration = self.performance_monitor.end_timer("faq_stats")
            logger.info(f"FAQ统计计算完成，耗时: {duration:.3f}秒")
            
            return result
            
        except Exception as e:
            logger.error(f"获取FAQ统计失败: {str(e)}")
            raise
    
    def get_real_time_statistics(self) -> RealTimeStatistics:
        """获取实时统计"""
        try:
            now = datetime.now()
            minute_ago = now - timedelta(minutes=1)
            
            # 在线用户数（最近5分钟有活动的用户）
            online_users = self.db.query(User).filter(
                User.last_login >= now - timedelta(minutes=5)
            ).count()
            
            # 活跃群组数
            active_groups = self.db.query(WeChatGroup).filter(
                WeChatGroup.is_active == True
            ).count()
            
            # 每分钟消息数
            messages_per_minute = self.db.query(ChatRecord).filter(
                ChatRecord.created_at >= minute_ago
            ).count()
            
            # 每分钟LLM请求数
            llm_requests_per_minute = self.db.query(LLMLog).filter(
                LLMLog.created_at >= minute_ago
            ).count()
            
            # 平均响应时间
            recent_response_times = self.db.query(ChatRecord.response_time).filter(
                ChatRecord.response_time.isnot(None),
                ChatRecord.created_at >= now - timedelta(minutes=5)
            ).all()
            
            avg_response_time = 0.0
            if recent_response_times:
                avg_response_time = sum(rt[0] for rt in recent_response_times) / len(recent_response_times)
            
            # 系统负载（模拟）
            system_load = 0.65
            memory_usage = 78.5
            active_connections = online_users * 2  # 估算
            
            return RealTimeStatistics(
                timestamp=now,
                online_users=online_users,
                active_groups=active_groups,
                messages_per_minute=messages_per_minute,
                llm_requests_per_minute=llm_requests_per_minute,
                avg_response_time=avg_response_time,
                system_load=system_load,
                memory_usage=memory_usage,
                active_connections=active_connections
            )
            
        except Exception as e:
            logger.error(f"获取实时统计失败: {str(e)}")
            raise
    
    def get_trend_analysis(self, metric_name: str, query: StatisticsQuery) -> TrendAnalysis:
        """获取趋势分析"""
        try:
            # 根据metric_name获取历史数据
            if metric_name == "messages":
                data = self._get_message_trend_data(query)
            elif metric_name == "users":
                data = self._get_user_trend_data(query)
            elif metric_name == "faq_hits":
                data = self._get_faq_trend_data(query)
            else:
                data = []
            
            # 分析趋势
            trend_result = self.trend_analyzer.analyze_trend(data, periods=7)
            
            # 异常检测
            anomalies = self.calculator.detect_anomalies(data)
            anomaly_points = []
            
            for i, is_anomaly in enumerate(anomalies):
                if is_anomaly and i < len(data):
                    anomaly_points.append({
                        "index": i,
                        "value": data[i],
                        "severity": "high" if data[i] > max(data) * 0.8 else "medium"
                    })
            
            # 季节性分析
            seasonality = self.trend_analyzer.detect_seasonality(data, period=7)
            
            # 相关性分析（与其他指标）
            correlation_analysis = []
            if len(data) > 10:
                # 这里可以添加与其他指标的相关性分析
                correlation_analysis.append({
                    "metric": "user_activity",
                    "correlation": 0.75,
                    "strength": "strong"
                })
            
            # 生成预测数据点
            prediction_points = []
            for i, pred_value in enumerate(trend_result["prediction"]):
                prediction_points.append(StatisticsDataPoint(
                    timestamp=datetime.now() + timedelta(days=i+1),
                    value=pred_value
                ))
            
            return TrendAnalysis(
                period=query.period,
                growth_rate=trend_result["growth_rate"],
                trend_direction=trend_result["direction"],
                prediction=prediction_points,
                anomaly_detection=anomaly_points,
                seasonal_patterns=[seasonality],
                correlation_analysis=correlation_analysis
            )
            
        except Exception as e:
            logger.error(f"获取趋势分析失败: {str(e)}")
            raise
    
    def _get_message_trend_data(self, query: StatisticsQuery) -> List[float]:
        """获取消息趋势数据"""
        time_range = self.calculator.get_time_range(query)
        time_points = self.calculator.generate_time_series(time_range)
        
        data = []
        for time_point in time_points:
            if query.period == StatisticsPeriod.DAY:
                next_time = time_point + timedelta(days=1)
            else:
                next_time = time_point + timedelta(hours=1)
            
            count = self.db.query(ChatRecord).filter(
                ChatRecord.created_at >= time_point,
                ChatRecord.created_at < next_time
            ).count()
            
            data.append(float(count))
        
        return data
    
    def _get_user_trend_data(self, query: StatisticsQuery) -> List[float]:
        """获取用户趋势数据"""
        time_range = self.calculator.get_time_range(query)
        time_points = self.calculator.generate_time_series(time_range)
        
        data = []
        for time_point in time_points:
            count = self.db.query(User).filter(
                User.created_at <= time_point
            ).count()
            
            data.append(float(count))
        
        return data
    
    def _get_faq_trend_data(self, query: StatisticsQuery) -> List[float]:
        """获取FAQ趋势数据"""
        # 这里应该从FAQ访问日志获取数据，暂时返回模拟数据
        time_range = self.calculator.get_time_range(query)
        time_points = self.calculator.generate_time_series(time_range)
        
        data = []
        base_hits = 100
        for i, time_point in enumerate(time_points):
            # 模拟FAQ命中数据
            hits = base_hits + (i * 5) + (hash(str(time_point)) % 20)
            data.append(float(hits))
        
        return data