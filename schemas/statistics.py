"""
统计分析数据模式

定义统计分析相关的数据结构和验证规则。
"""

from datetime import datetime, date
from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field, ConfigDict
from enum import Enum


class StatisticsPeriod(str, Enum):
    """统计周期"""
    HOUR = "hour"           # 小时
    DAY = "day"             # 天
    WEEK = "week"           # 周
    MONTH = "month"         # 月
    QUARTER = "quarter"     # 季度
    YEAR = "year"           # 年


class StatisticsType(str, Enum):
    """统计类型"""
    OVERVIEW = "overview"               # 总览统计
    USER_ACTIVITY = "user_activity"     # 用户活跃度
    MESSAGE_STATS = "message_stats"     # 消息统计
    FAQ_STATS = "faq_stats"             # FAQ统计
    KEYWORD_STATS = "keyword_stats"     # 关键词统计
    PRODUCT_STATS = "product_stats"     # 产品统计
    GROUP_STATS = "group_stats"         # 群组统计
    LLM_STATS = "llm_stats"             # LLM统计
    PERFORMANCE = "performance"         # 性能统计
    TREND_ANALYSIS = "trend_analysis"   # 趋势分析


class ChartType(str, Enum):
    """图表类型"""
    LINE = "line"           # 折线图
    BAR = "bar"             # 柱状图
    PIE = "pie"             # 饼图
    AREA = "area"           # 面积图
    SCATTER = "scatter"     # 散点图
    HEATMAP = "heatmap"     # 热力图
    GAUGE = "gauge"         # 仪表盘
    TABLE = "table"         # 表格


class StatisticsQuery(BaseModel):
    """统计查询参数"""
    period: StatisticsPeriod = Field(default=StatisticsPeriod.DAY, description="统计周期")
    start_date: Optional[date] = Field(default=None, description="开始日期")
    end_date: Optional[date] = Field(default=None, description="结束日期")
    group_by: Optional[List[str]] = Field(default=None, description="分组字段")
    filters: Optional[Dict[str, Any]] = Field(default=None, description="过滤条件")
    timezone: Optional[str] = Field(default="Asia/Shanghai", description="时区")


class StatisticsDataPoint(BaseModel):
    """统计数据点"""
    timestamp: datetime = Field(description="时间戳")
    value: float = Field(description="数值")
    label: Optional[str] = Field(default=None, description="标签")
    record_metadata: Optional[Dict[str, Any]] = Field(default=None, description="元数据")


class StatisticsDataSeries(BaseModel):
    """统计数据序列"""
    name: str = Field(description="序列名称")
    type: ChartType = Field(description="图表类型")
    data: List[StatisticsDataPoint] = Field(description="数据点")
    unit: Optional[str] = Field(default=None, description="单位")
    color: Optional[str] = Field(default=None, description="颜色")


class OverviewStatistics(BaseModel):
    """总览统计"""
    total_users: int = Field(description="总用户数")
    active_users_today: int = Field(description="今日活跃用户")
    total_messages: int = Field(description="总消息数")
    messages_today: int = Field(description="今日消息数")
    total_groups: int = Field(description="总群组数")
    active_groups: int = Field(description="活跃群组数")
    total_faqs: int = Field(description="总FAQ数")
    faq_hit_rate: float = Field(description="FAQ命中率")
    total_keywords: int = Field(description="总关键词数")
    keyword_hit_rate: float = Field(description="关键词命中率")
    total_products: int = Field(description="总产品数")
    llm_requests_today: int = Field(description="今日LLM请求数")
    system_uptime: str = Field(description="系统运行时间")
    response_time_avg: float = Field(description="平均响应时间(ms)")


class UserActivityStats(BaseModel):
    """用户活跃度统计"""
    total_users: int = Field(description="总用户数")
    new_users: int = Field(description="新增用户数")
    active_users: int = Field(description="活跃用户数")
    daily_active_users: List[StatisticsDataPoint] = Field(description="日活跃用户")
    user_retention_rate: float = Field(description="用户留存率")
    avg_session_duration: float = Field(description="平均会话时长(分钟)")
    user_distribution: List[StatisticsDataPoint] = Field(description="用户分布")


class MessageStatistics(BaseModel):
    """消息统计"""
    total_messages: int = Field(description="总消息数")
    messages_processed: int = Field(description="已处理消息数")
    success_rate: float = Field(description="处理成功率")
    avg_response_time: float = Field(description="平均响应时间(ms)")
    message_trends: List[StatisticsDataPoint] = Field(description="消息趋势")
    message_types: List[StatisticsDataPoint] = Field(description="消息类型分布")
    peak_hours: List[StatisticsDataPoint] = Field(description="高峰时段")
    processing_modules: List[StatisticsDataPoint] = Field(description="处理模块分布")


class FAQStatistics(BaseModel):
    """FAQ统计"""
    total_faqs: int = Field(description="总FAQ数")
    total_hits: int = Field(description="总命中次数")
    hit_rate: float = Field(description="命中率")
    avg_confidence: float = Field(description="平均置信度")
    top_faqs: List[Dict[str, Any]] = Field(description="热门FAQ")
    category_distribution: List[StatisticsDataPoint] = Field(description="分类分布")
    hit_trends: List[StatisticsDataPoint] = Field(description="命中趋势")
    low_confidence_queries: List[Dict[str, Any]] = Field(description="低置信度查询")


class KeywordStatistics(BaseModel):
    """关键词统计"""
    total_keywords: int = Field(description="总关键词数")
    total_matches: int = Field(description="总匹配次数")
    match_rate: float = Field(description="匹配率")
    avg_response_time: float = Field(description="平均响应时间(ms)")
    top_keywords: List[Dict[str, Any]] = Field(description="热门关键词")
    match_trends: List[StatisticsDataPoint] = Field(description="匹配趋势")
    keyword_efficiency: List[StatisticsDataPoint] = Field(description="关键词效率")
    unused_keywords: List[Dict[str, Any]] = Field(description="未使用关键词")


class ProductStatistics(BaseModel):
    """产品统计"""
    total_products: int = Field(description="总产品数")
    total_searches: int = Field(description="总搜索次数")
    total_recommendations: int = Field(description="总推荐次数")
    conversion_rate: float = Field(description="转化率")
    top_products: List[Dict[str, Any]] = Field(description="热门产品")
    category_distribution: List[StatisticsDataPoint] = Field(description="分类分布")
    search_trends: List[StatisticsDataPoint] = Field(description="搜索趋势")
    recommendation_effectiveness: float = Field(description="推荐有效性")


class GroupStatistics(BaseModel):
    """群组统计"""
    total_groups: int = Field(description="总群组数")
    active_groups: int = Field(description="活跃群组数")
    total_members: int = Field(description="总成员数")
    avg_members_per_group: float = Field(description="平均每群成员数")
    most_active_groups: List[Dict[str, Any]] = Field(description="最活跃群组")
    group_activity: List[StatisticsDataPoint] = Field(description="群组活跃度")
    message_distribution: List[StatisticsDataPoint] = Field(description="消息分布")
    member_growth: List[StatisticsDataPoint] = Field(description="成员增长")


class LLMStatistics(BaseModel):
    """LLM统计"""
    total_requests: int = Field(description="总请求数")
    success_requests: int = Field(description="成功请求数")
    success_rate: float = Field(description="成功率")
    avg_response_time: float = Field(description="平均响应时间(ms)")
    avg_tokens_used: float = Field(description="平均Token使用量")
    total_cost: float = Field(description="总费用")
    provider_distribution: List[StatisticsDataPoint] = Field(description="服务商分布")
    model_usage: List[StatisticsDataPoint] = Field(description="模型使用情况")
    request_trends: List[StatisticsDataPoint] = Field(description="请求趋势")
    error_analysis: List[Dict[str, Any]] = Field(description="错误分析")
    
    model_config = ConfigDict(protected_namespaces=())


class PerformanceStatistics(BaseModel):
    """性能统计"""
    system_uptime: str = Field(description="系统运行时间")
    cpu_usage: float = Field(description="CPU使用率")
    memory_usage: float = Field(description="内存使用率")
    disk_usage: float = Field(description="磁盘使用率")
    avg_response_time: float = Field(description="平均响应时间(ms)")
    requests_per_second: float = Field(description="每秒请求数")
    error_rate: float = Field(description="错误率")
    performance_trends: List[StatisticsDataPoint] = Field(description="性能趋势")
    api_performance: List[Dict[str, Any]] = Field(description="API性能分析")
    slow_queries: List[Dict[str, Any]] = Field(description="慢查询分析")


class TrendAnalysis(BaseModel):
    """趋势分析"""
    period: StatisticsPeriod = Field(description="分析周期")
    growth_rate: float = Field(description="增长率")
    trend_direction: str = Field(description="趋势方向")  # up/down/stable
    prediction: List[StatisticsDataPoint] = Field(description="预测数据")
    anomaly_detection: List[Dict[str, Any]] = Field(description="异常检测")
    seasonal_patterns: List[Dict[str, Any]] = Field(description="季节性模式")
    correlation_analysis: List[Dict[str, Any]] = Field(description="相关性分析")


class StatisticsReport(BaseModel):
    """统计报告"""
    id: Optional[int] = Field(default=None, description="报告ID")
    title: str = Field(description="报告标题")
    description: Optional[str] = Field(default=None, description="报告描述")
    type: StatisticsType = Field(description="统计类型")
    period: StatisticsPeriod = Field(description="统计周期")
    data: Dict[str, Any] = Field(description="报告数据")
    charts: List[StatisticsDataSeries] = Field(description="图表数据")
    generated_at: datetime = Field(description="生成时间")
    generated_by: int = Field(description="生成者ID")
    is_scheduled: bool = Field(default=False, description="是否定时生成")
    export_formats: List[str] = Field(default=["json", "excel"], description="导出格式")


class StatisticsReportCreate(BaseModel):
    """创建统计报告"""
    title: str = Field(description="报告标题")
    description: Optional[str] = Field(default=None, description="报告描述")
    type: StatisticsType = Field(description="统计类型")
    query: StatisticsQuery = Field(description="查询参数")
    is_scheduled: bool = Field(default=False, description="是否定时生成")
    schedule_cron: Optional[str] = Field(default=None, description="定时表达式")


class StatisticsReportUpdate(BaseModel):
    """更新统计报告"""
    title: Optional[str] = Field(default=None, description="报告标题")
    description: Optional[str] = Field(default=None, description="报告描述")
    is_scheduled: Optional[bool] = Field(default=None, description="是否定时生成")
    schedule_cron: Optional[str] = Field(default=None, description="定时表达式")


class StatisticsReportInDB(StatisticsReport):
    """数据库中的统计报告"""
    id: int
    created_at: datetime
    updated_at: datetime


class StatisticsExportRequest(BaseModel):
    """统计数据导出请求"""
    type: StatisticsType = Field(description="统计类型")
    query: StatisticsQuery = Field(description="查询参数")
    format: str = Field(default="excel", description="导出格式")  # excel/csv/pdf/json
    include_charts: bool = Field(default=True, description="是否包含图表")
    template: Optional[str] = Field(default=None, description="模板名称")


class StatisticsExportResult(BaseModel):
    """统计数据导出结果"""
    file_url: str = Field(description="文件下载链接")
    file_name: str = Field(description="文件名")
    file_size: int = Field(description="文件大小(字节)")
    expires_at: datetime = Field(description="过期时间")


class RealTimeStatistics(BaseModel):
    """实时统计"""
    timestamp: datetime = Field(description="时间戳")
    online_users: int = Field(description="在线用户数")
    active_groups: int = Field(description="活跃群组数")
    messages_per_minute: float = Field(description="每分钟消息数")
    llm_requests_per_minute: float = Field(description="每分钟LLM请求数")
    avg_response_time: float = Field(description="平均响应时间(ms)")
    system_load: float = Field(description="系统负载")
    memory_usage: float = Field(description="内存使用率")
    active_connections: int = Field(description="活跃连接数")


class StatisticsAlert(BaseModel):
    """统计预警"""
    id: Optional[int] = Field(default=None, description="预警ID")
    name: str = Field(description="预警名称")
    metric: str = Field(description="监控指标")
    threshold: float = Field(description="阈值")
    operator: str = Field(description="操作符")  # >, <, >=, <=, ==
    current_value: float = Field(description="当前值")
    is_triggered: bool = Field(description="是否触发")
    message: str = Field(description="预警消息")
    level: str = Field(description="预警级别")  # info/warning/error/critical
    created_at: datetime = Field(description="创建时间")


class StatisticsDashboard(BaseModel):
    """统计仪表板"""
    id: Optional[int] = Field(default=None, description="仪表板ID")
    name: str = Field(description="仪表板名称")
    description: Optional[str] = Field(default=None, description="描述")
    layout: Dict[str, Any] = Field(description="布局配置")
    widgets: List[Dict[str, Any]] = Field(description="组件配置")
    refresh_interval: int = Field(default=300, description="刷新间隔(秒)")
    is_public: bool = Field(default=False, description="是否公开")
    created_by: int = Field(description="创建者ID")
    created_at: Optional[datetime] = Field(default=None, description="创建时间")


class StatisticsDashboardCreate(BaseModel):
    """创建统计仪表板"""
    name: str = Field(description="仪表板名称")
    description: Optional[str] = Field(default=None, description="描述")
    layout: Dict[str, Any] = Field(description="布局配置")
    widgets: List[Dict[str, Any]] = Field(description="组件配置")
    refresh_interval: int = Field(default=300, description="刷新间隔(秒)")
    is_public: bool = Field(default=False, description="是否公开")


class StatisticsDashboardUpdate(BaseModel):
    """更新统计仪表板"""
    name: Optional[str] = Field(default=None, description="仪表板名称")
    description: Optional[str] = Field(default=None, description="描述")
    layout: Optional[Dict[str, Any]] = Field(default=None, description="布局配置")
    widgets: Optional[List[Dict[str, Any]]] = Field(default=None, description="组件配置")
    refresh_interval: Optional[int] = Field(default=None, description="刷新间隔(秒)")
    is_public: Optional[bool] = Field(default=None, description="是否公开")


class StatisticsDashboardInDB(StatisticsDashboard):
    """数据库中的统计仪表板"""
    id: int
    created_at: datetime
    updated_at: datetime