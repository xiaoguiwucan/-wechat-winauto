"""
统计计算工具

提供各种统计计算和数据分析功能。
"""

import math
import hashlib
import json
from datetime import datetime, timedelta, date
from typing import List, Dict, Any, Optional, Tuple, Union
from collections import defaultdict, Counter
from dataclasses import dataclass
import pandas as pd
import numpy as np
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_, text

from schemas.statistics import (
    StatisticsPeriod, StatisticsDataPoint, StatisticsDataSeries, 
    ChartType, StatisticsQuery
)


@dataclass
class TimeRange:
    """时间范围"""
    start: datetime
    end: datetime
    period: StatisticsPeriod


class StatisticsCalculator:
    """统计计算器"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_time_range(self, query: StatisticsQuery) -> TimeRange:
        """获取时间范围"""
        now = datetime.now()
        
        if query.start_date and query.end_date:
            start = datetime.combine(query.start_date, datetime.min.time())
            end = datetime.combine(query.end_date, datetime.max.time())
        else:
            # 根据周期自动计算时间范围
            if query.period == StatisticsPeriod.HOUR:
                start = now - timedelta(hours=24)
                end = now
            elif query.period == StatisticsPeriod.DAY:
                start = now - timedelta(days=30)
                end = now
            elif query.period == StatisticsPeriod.WEEK:
                start = now - timedelta(weeks=12)
                end = now
            elif query.period == StatisticsPeriod.MONTH:
                start = now - timedelta(days=365)
                end = now
            elif query.period == StatisticsPeriod.QUARTER:
                start = now - timedelta(days=365*2)
                end = now
            else:  # YEAR
                start = now - timedelta(days=365*5)
                end = now
        
        return TimeRange(start=start, end=end, period=query.period)
    
    def generate_time_series(self, time_range: TimeRange) -> List[datetime]:
        """生成时间序列"""
        time_points = []
        current = time_range.start
        
        if time_range.period == StatisticsPeriod.HOUR:
            delta = timedelta(hours=1)
        elif time_range.period == StatisticsPeriod.DAY:
            delta = timedelta(days=1)
        elif time_range.period == StatisticsPeriod.WEEK:
            delta = timedelta(weeks=1)
        elif time_range.period == StatisticsPeriod.MONTH:
            delta = timedelta(days=30)  # 近似
        elif time_range.period == StatisticsPeriod.QUARTER:
            delta = timedelta(days=90)  # 近似
        else:  # YEAR
            delta = timedelta(days=365)  # 近似
        
        while current <= time_range.end:
            time_points.append(current)
            current += delta
        
        return time_points
    
    def calculate_growth_rate(self, current_value: float, previous_value: float) -> float:
        """计算增长率"""
        if previous_value == 0:
            return 100.0 if current_value > 0 else 0.0
        return ((current_value - previous_value) / previous_value) * 100
    
    def calculate_moving_average(self, data: List[float], window: int = 7) -> List[float]:
        """计算移动平均"""
        if len(data) < window:
            return data
        
        result = []
        for i in range(len(data)):
            if i < window - 1:
                result.append(sum(data[:i+1]) / (i+1))
            else:
                result.append(sum(data[i-window+1:i+1]) / window)
        
        return result
    
    def detect_anomalies(self, data: List[float], threshold: float = 2.0) -> List[bool]:
        """异常检测（基于标准差）"""
        if len(data) < 3:
            return [False] * len(data)
        
        mean_val = np.mean(data)
        std_val = np.std(data)
        
        anomalies = []
        for value in data:
            z_score = abs((value - mean_val) / std_val) if std_val > 0 else 0
            anomalies.append(z_score > threshold)
        
        return anomalies
    
    def calculate_correlation(self, x: List[float], y: List[float]) -> float:
        """计算相关系数"""
        if len(x) != len(y) or len(x) < 2:
            return 0.0
        
        return np.corrcoef(x, y)[0, 1] if not np.isnan(np.corrcoef(x, y)[0, 1]) else 0.0
    
    def predict_trend(self, data: List[float], periods: int = 7) -> List[float]:
        """简单线性趋势预测"""
        if len(data) < 2:
            return data[-1:] * periods if data else [0] * periods
        
        x = np.arange(len(data))
        y = np.array(data)
        
        # 线性回归
        slope, intercept = np.polyfit(x, y, 1)
        
        # 预测未来值
        predictions = []
        for i in range(len(data), len(data) + periods):
            pred_value = slope * i + intercept
            predictions.append(max(0, pred_value))  # 确保非负
        
        return predictions
    
    def calculate_percentile(self, data: List[float], percentile: float) -> float:
        """计算百分位数"""
        if not data:
            return 0.0
        return np.percentile(data, percentile)
    
    def group_by_time_period(self, timestamps: List[datetime], period: StatisticsPeriod) -> Dict[str, List[datetime]]:
        """按时间周期分组"""
        groups = defaultdict(list)
        
        for ts in timestamps:
            if period == StatisticsPeriod.HOUR:
                key = ts.strftime("%Y-%m-%d %H:00")
            elif period == StatisticsPeriod.DAY:
                key = ts.strftime("%Y-%m-%d")
            elif period == StatisticsPeriod.WEEK:
                # ISO周
                year, week, _ = ts.isocalendar()
                key = f"{year}-W{week:02d}"
            elif period == StatisticsPeriod.MONTH:
                key = ts.strftime("%Y-%m")
            elif period == StatisticsPeriod.QUARTER:
                quarter = (ts.month - 1) // 3 + 1
                key = f"{ts.year}-Q{quarter}"
            else:  # YEAR
                key = ts.strftime("%Y")
            
            groups[key].append(ts)
        
        return dict(groups)
    
    def aggregate_data(self, data: List[Dict[str, Any]], group_by: List[str], 
                      value_field: str, agg_func: str = "sum") -> Dict[str, float]:
        """数据聚合"""
        groups = defaultdict(list)
        
        for item in data:
            # 生成分组键
            group_key = tuple(str(item.get(field, "")) for field in group_by)
            groups[group_key].append(item.get(value_field, 0))
        
        # 应用聚合函数
        result = {}
        for group_key, values in groups.items():
            if agg_func == "sum":
                result["|".join(group_key)] = sum(values)
            elif agg_func == "avg":
                result["|".join(group_key)] = sum(values) / len(values) if values else 0
            elif agg_func == "count":
                result["|".join(group_key)] = len(values)
            elif agg_func == "max":
                result["|".join(group_key)] = max(values) if values else 0
            elif agg_func == "min":
                result["|".join(group_key)] = min(values) if values else 0
        
        return result


class PerformanceMonitor:
    """性能监控器"""
    
    def __init__(self):
        self.metrics = {}
        self.start_times = {}
    
    def start_timer(self, metric_name: str):
        """开始计时"""
        self.start_times[metric_name] = datetime.now()
    
    def end_timer(self, metric_name: str) -> float:
        """结束计时并返回耗时(秒)"""
        if metric_name in self.start_times:
            duration = (datetime.now() - self.start_times[metric_name]).total_seconds()
            self.metrics[metric_name] = duration
            del self.start_times[metric_name]
            return duration
        return 0.0
    
    def record_metric(self, metric_name: str, value: float):
        """记录指标"""
        self.metrics[metric_name] = value
    
    def get_metrics(self) -> Dict[str, float]:
        """获取所有指标"""
        return self.metrics.copy()
    
    def clear_metrics(self):
        """清除指标"""
        self.metrics.clear()
        self.start_times.clear()


class CacheManager:
    """缓存管理器"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def generate_cache_key(self, query: StatisticsQuery, prefix: str = "stats") -> str:
        """生成缓存键"""
        query_dict = query.model_dump()
        query_str = json.dumps(query_dict, sort_keys=True, default=str)
        hash_value = hashlib.md5(query_str.encode()).hexdigest()
        return f"{prefix}:{hash_value}"
    
    def get_cache(self, cache_key: str) -> Optional[Dict[str, Any]]:
        """获取缓存"""
        from models.statistics import StatisticsCache
        
        cache_item = self.db.query(StatisticsCache).filter(
            StatisticsCache.cache_key == cache_key,
            StatisticsCache.expires_at > datetime.utcnow()
        ).first()
        
        if cache_item:
            # 更新访问信息
            cache_item.hit_count += 1
            cache_item.last_accessed_at = datetime.utcnow()
            self.db.commit()
            
            return cache_item.data
        
        return None
    
    def set_cache(self, cache_key: str, data: Dict[str, Any], ttl: int = 3600, 
                  cache_type: str = "statistics") -> bool:
        """设置缓存"""
        from models.statistics import StatisticsCache
        
        try:
            # 删除已存在的缓存
            self.db.query(StatisticsCache).filter(
                StatisticsCache.cache_key == cache_key
            ).delete()
            
            # 创建新缓存
            cache_item = StatisticsCache(
                cache_key=cache_key,
                cache_type=cache_type,
                data=data,
                data_size=len(json.dumps(data)),
                ttl=ttl,
                expires_at=datetime.utcnow() + timedelta(seconds=ttl)
            )
            
            self.db.add(cache_item)
            self.db.commit()
            
            return True
            
        except Exception:
            self.db.rollback()
            return False
    
    def delete_cache(self, cache_key: str) -> bool:
        """删除缓存"""
        from models.statistics import StatisticsCache
        
        try:
            deleted = self.db.query(StatisticsCache).filter(
                StatisticsCache.cache_key == cache_key
            ).delete()
            
            self.db.commit()
            return deleted > 0
            
        except Exception:
            self.db.rollback()
            return False
    
    def clear_expired_cache(self) -> int:
        """清理过期缓存"""
        from models.statistics import StatisticsCache
        
        try:
            deleted = self.db.query(StatisticsCache).filter(
                StatisticsCache.expires_at <= datetime.utcnow()
            ).delete()
            
            self.db.commit()
            return deleted
            
        except Exception:
            self.db.rollback()
            return 0


class ChartDataGenerator:
    """图表数据生成器"""
    
    @staticmethod
    def generate_line_chart(data: List[StatisticsDataPoint], 
                           title: str = "Line Chart") -> StatisticsDataSeries:
        """生成折线图数据"""
        return StatisticsDataSeries(
            name=title,
            type=ChartType.LINE,
            data=data
        )
    
    @staticmethod
    def generate_bar_chart(data: List[StatisticsDataPoint], 
                          title: str = "Bar Chart") -> StatisticsDataSeries:
        """生成柱状图数据"""
        return StatisticsDataSeries(
            name=title,
            type=ChartType.BAR,
            data=data
        )
    
    @staticmethod
    def generate_pie_chart(data: List[StatisticsDataPoint], 
                          title: str = "Pie Chart") -> StatisticsDataSeries:
        """生成饼图数据"""
        return StatisticsDataSeries(
            name=title,
            type=ChartType.PIE,
            data=data
        )
    
    @staticmethod
    def generate_area_chart(data: List[StatisticsDataPoint], 
                           title: str = "Area Chart") -> StatisticsDataSeries:
        """生成面积图数据"""
        return StatisticsDataSeries(
            name=title,
            type=ChartType.AREA,
            data=data
        )
    
    @staticmethod
    def convert_to_data_points(timestamps: List[datetime], 
                              values: List[float], 
                              labels: Optional[List[str]] = None) -> List[StatisticsDataPoint]:
        """转换为数据点"""
        data_points = []
        for i, (ts, value) in enumerate(zip(timestamps, values)):
            label = labels[i] if labels and i < len(labels) else None
            data_points.append(StatisticsDataPoint(
                timestamp=ts,
                value=value,
                label=label
            ))
        return data_points


class TrendAnalyzer:
    """趋势分析器"""
    
    @staticmethod
    def analyze_trend(data: List[float], periods: int = 7) -> Dict[str, Any]:
        """分析趋势"""
        if len(data) < 2:
            return {
                "direction": "stable",
                "growth_rate": 0.0,
                "confidence": 0.0,
                "prediction": [data[-1] if data else 0] * periods
            }
        
        # 计算趋势方向
        x = np.arange(len(data))
        slope, _ = np.polyfit(x, data, 1)
        
        # 调整阈值，使平稳数据能正确识别
        # 对于平稳数据，斜率应该很小
        if abs(slope) < 0.1:  # 降低阈值
            direction = "stable"
        elif slope > 0.1:
            direction = "up"
        else:
            direction = "down"
        
        # 计算增长率
        growth_rate = ((data[-1] - data[0]) / data[0] * 100) if data[0] != 0 else 0
        
        # 计算置信度（基于R²）
        correlation = np.corrcoef(x, data)[0, 1]
        confidence = correlation ** 2 if not np.isnan(correlation) else 0
        
        # 预测
        calculator = StatisticsCalculator(None)
        prediction = calculator.predict_trend(data, periods)
        
        return {
            "direction": direction,
            "growth_rate": growth_rate,
            "confidence": confidence,
            "prediction": prediction,
            "slope": slope
        }
    
    @staticmethod
    def detect_seasonality(data: List[float], period: int = 7) -> Dict[str, Any]:
        """检测季节性模式"""
        if len(data) < period * 2:
            return {"has_seasonality": False, "period": period, "strength": 0.0}
        
        # 计算自相关
        autocorrelations = []
        for lag in range(1, min(period + 1, len(data) // 2)):
            if lag < len(data):
                corr = np.corrcoef(data[:-lag], data[lag:])[0, 1]
                autocorrelations.append(corr if not np.isnan(corr) else 0)
        
        # 检测周期性
        max_corr = max(autocorrelations) if autocorrelations else 0
        has_seasonality = max_corr > 0.3
        
        return {
            "has_seasonality": has_seasonality,
            "period": period,
            "strength": max_corr,
            "autocorrelations": autocorrelations
        }


class AlertChecker:
    """预警检查器"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def check_threshold(self, current_value: float, threshold: float, 
                       operator: str) -> bool:
        """检查阈值"""
        if operator == ">":
            return current_value > threshold
        elif operator == ">=":
            return current_value >= threshold
        elif operator == "<":
            return current_value < threshold
        elif operator == "<=":
            return current_value <= threshold
        elif operator == "==":
            return current_value == threshold
        elif operator == "!=":
            return current_value != threshold
        else:
            return False
    
    def evaluate_alert(self, alert_config: Dict[str, Any], 
                      current_value: float) -> Dict[str, Any]:
        """评估预警"""
        is_triggered = self.check_threshold(
            current_value, 
            alert_config["threshold"], 
            alert_config["operator"]
        )
        
        # 检查恢复条件
        is_recovered = False
        if "recovery_threshold" in alert_config and alert_config["recovery_threshold"]:
            is_recovered = not self.check_threshold(
                current_value,
                alert_config["recovery_threshold"],
                alert_config["operator"]
            )
        
        return {
            "is_triggered": is_triggered,
            "is_recovered": is_recovered,
            "current_value": current_value,
            "threshold": alert_config["threshold"],
            "operator": alert_config["operator"]
        }


def calculate_hit_rate(total_hits: int, total_requests: int) -> float:
    """计算命中率"""
    if total_requests == 0:
        return 0.0
    return (total_hits / total_requests) * 100


def calculate_response_time_percentiles(response_times: List[float]) -> Dict[str, float]:
    """计算响应时间百分位数"""
    if not response_times:
        return {"p50": 0, "p90": 0, "p95": 0, "p99": 0}
    
    return {
        "p50": np.percentile(response_times, 50),
        "p90": np.percentile(response_times, 90),
        "p95": np.percentile(response_times, 95),
        "p99": np.percentile(response_times, 99)
    }


def format_duration(seconds: float) -> str:
    """格式化时长"""
    if seconds < 60:
        return f"{seconds:.1f}秒"
    elif seconds < 3600:
        return f"{seconds/60:.1f}分钟"
    elif seconds < 86400:
        return f"{seconds/3600:.1f}小时"
    else:
        return f"{seconds/86400:.1f}天"


def format_number(number: Union[int, float], unit: str = "") -> str:
    """格式化数字"""
    if number >= 1000000:
        return f"{number/1000000:.1f}M{unit}"
    elif number >= 1000:
        return f"{number/1000:.1f}K{unit}"
    else:
        return f"{number:.0f}{unit}"