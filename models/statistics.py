"""
统计分析数据库模型

定义统计分析相关的数据库表结构。
"""

from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, Float, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from .base import Base


class StatisticsReport(Base):
    """统计报告表"""
    __tablename__ = "statistics_reports"
    
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, comment="报告标题")
    description = Column(Text, comment="报告描述")
    type = Column(String(50), nullable=False, comment="统计类型")
    period = Column(String(20), nullable=False, comment="统计周期")
    query_params = Column(JSON, comment="查询参数")
    data = Column(JSON, comment="报告数据")
    charts = Column(JSON, comment="图表数据")
    file_path = Column(String(500), comment="文件路径")
    file_size = Column(Integer, comment="文件大小")
    export_formats = Column(JSON, comment="支持的导出格式")
    
    # 定时生成相关
    is_scheduled = Column(Boolean, default=False, comment="是否定时生成")
    schedule_cron = Column(String(50), comment="定时表达式")
    last_generated_at = Column(DateTime, comment="最后生成时间")
    next_generate_at = Column(DateTime, comment="下次生成时间")
    
    # 状态信息
    status = Column(String(20), default="pending", comment="报告状态")  # pending/generating/completed/failed
    error_message = Column(Text, comment="错误信息")
    generation_time = Column(Float, comment="生成耗时(秒)")
    
    # 访问控制
    is_public = Column(Boolean, default=False, comment="是否公开")
    access_users = Column(JSON, comment="访问用户列表")
    access_roles = Column(JSON, comment="访问角色列表")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_reports_type', 'type'),
        Index('idx_statistics_reports_created_by', 'created_by'),
        Index('idx_statistics_reports_status', 'status'),
        Index('idx_statistics_reports_scheduled', 'is_scheduled'),
        {'comment': '统计报告表'}
    )


class StatisticsDashboard(Base):
    """统计仪表板表"""
    __tablename__ = "statistics_dashboards"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False, comment="仪表板名称")
    description = Column(Text, comment="仪表板描述")
    
    # 配置信息
    layout = Column(JSON, comment="布局配置")
    widgets = Column(JSON, comment="组件配置")
    theme = Column(String(50), default="light", comment="主题")
    refresh_interval = Column(Integer, default=300, comment="刷新间隔(秒)")
    
    # 显示设置
    grid_size = Column(JSON, comment="网格大小")
    auto_refresh = Column(Boolean, default=True, comment="自动刷新")
    full_screen = Column(Boolean, default=False, comment="全屏模式")
    
    # 访问控制
    is_public = Column(Boolean, default=False, comment="是否公开")
    is_system = Column(Boolean, default=False, comment="是否系统默认")
    access_users = Column(JSON, comment="访问用户列表")
    access_roles = Column(JSON, comment="访问角色列表")
    
    # 统计信息
    view_count = Column(Integer, default=0, comment="浏览次数")
    last_viewed_at = Column(DateTime, comment="最后浏览时间")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_dashboards_created_by', 'created_by'),
        Index('idx_statistics_dashboards_public', 'is_public'),
        Index('idx_statistics_dashboards_system', 'is_system'),
        {'comment': '统计仪表板表'}
    )


class StatisticsAlert(Base):
    """统计预警表"""
    __tablename__ = "statistics_alerts"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False, comment="预警名称")
    description = Column(Text, comment="预警描述")
    
    # 监控配置
    metric = Column(String(100), nullable=False, comment="监控指标")
    metric_params = Column(JSON, comment="指标参数")
    threshold = Column(Float, nullable=False, comment="阈值")
    operator = Column(String(10), nullable=False, comment="操作符")  # >, <, >=, <=, ==, !=
    
    # 检查设置
    check_interval = Column(Integer, default=300, comment="检查间隔(秒)")
    consecutive_count = Column(Integer, default=1, comment="连续触发次数")
    recovery_threshold = Column(Float, comment="恢复阈值")
    
    # 通知设置
    notification_channels = Column(JSON, comment="通知渠道")  # email, sms, webhook, wechat
    notification_users = Column(JSON, comment="通知用户")
    notification_groups = Column(JSON, comment="通知群组")
    notification_template = Column(Text, comment="通知模板")
    
    # 预警级别
    level = Column(String(20), default="warning", comment="预警级别")  # info, warning, error, critical
    priority = Column(Integer, default=5, comment="优先级(1-10)")
    
    # 状态信息
    is_enabled = Column(Boolean, default=True, comment="是否启用")
    is_triggered = Column(Boolean, default=False, comment="是否已触发")
    current_value = Column(Float, comment="当前值")
    last_check_at = Column(DateTime, comment="最后检查时间")
    last_triggered_at = Column(DateTime, comment="最后触发时间")
    trigger_count = Column(Integer, default=0, comment="触发次数")
    
    # 抑制设置
    silence_duration = Column(Integer, comment="静默时长(秒)")
    silenced_until = Column(DateTime, comment="静默截止时间")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_alerts_metric', 'metric'),
        Index('idx_statistics_alerts_enabled', 'is_enabled'),
        Index('idx_statistics_alerts_triggered', 'is_triggered'),
        Index('idx_statistics_alerts_level', 'level'),
        Index('idx_statistics_alerts_created_by', 'created_by'),
        {'comment': '统计预警表'}
    )


class StatisticsHistory(Base):
    """统计历史数据表"""
    __tablename__ = "statistics_history"
    
    id = Column(Integer, primary_key=True, index=True)
    metric_name = Column(String(100), nullable=False, comment="指标名称")
    metric_type = Column(String(50), nullable=False, comment="指标类型")
    
    # 时间维度
    timestamp = Column(DateTime, nullable=False, comment="时间戳")
    date_hour = Column(String(13), comment="小时维度(YYYY-MM-DD-HH)")
    date_day = Column(String(10), comment="日期维度(YYYY-MM-DD)")
    date_week = Column(String(8), comment="周维度(YYYY-WW)")
    date_month = Column(String(7), comment="月维度(YYYY-MM)")
    date_quarter = Column(String(7), comment="季度维度(YYYY-QQ)")
    date_year = Column(String(4), comment="年维度(YYYY)")
    
    # 数值数据
    value = Column(Float, comment="数值")
    count = Column(Integer, comment="计数")
    sum_value = Column(Float, comment="累计值")
    avg_value = Column(Float, comment="平均值")
    max_value = Column(Float, comment="最大值")
    min_value = Column(Float, comment="最小值")
    
    # 分组维度
    group_by = Column(JSON, comment="分组字段")
    dimensions = Column(JSON, comment="维度数据")
    
    # 元数据
    record_metadata = Column(JSON, comment="元数据")
    source = Column(String(50), comment="数据来源")
    
    # 基础字段
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_history_metric', 'metric_name', 'metric_type'),
        Index('idx_statistics_history_timestamp', 'timestamp'),
        Index('idx_statistics_history_date_day', 'date_day'),
        Index('idx_statistics_history_date_hour', 'date_hour'),
        Index('idx_statistics_history_date_week', 'date_week'),
        Index('idx_statistics_history_date_month', 'date_month'),
        Index('idx_statistics_history_composite', 'metric_name', 'date_day'),
        {'comment': '统计历史数据表'}
    )


class StatisticsCache(Base):
    """统计缓存表"""
    __tablename__ = "statistics_cache"
    
    id = Column(Integer, primary_key=True, index=True)
    cache_key = Column(String(255), nullable=False, unique=True, comment="缓存键")
    cache_type = Column(String(50), nullable=False, comment="缓存类型")
    
    # 缓存数据
    data = Column(JSON, comment="缓存数据")
    data_size = Column(Integer, comment="数据大小")
    
    # 缓存元信息
    query_params = Column(JSON, comment="查询参数")
    query_hash = Column(String(64), comment="查询哈希")
    
    # 时效性
    ttl = Column(Integer, default=3600, comment="存活时间(秒)")
    expires_at = Column(DateTime, comment="过期时间")
    
    # 统计信息
    hit_count = Column(Integer, default=0, comment="命中次数")
    last_accessed_at = Column(DateTime, comment="最后访问时间")
    
    # 基础字段
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_cache_key', 'cache_key'),
        Index('idx_statistics_cache_type', 'cache_type'),
        Index('idx_statistics_cache_expires', 'expires_at'),
        Index('idx_statistics_cache_hash', 'query_hash'),
        {'comment': '统计缓存表'}
    )


class StatisticsConfig(Base):
    """统计配置表"""
    __tablename__ = "statistics_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    config_key = Column(String(100), nullable=False, unique=True, comment="配置键")
    config_value = Column(JSON, comment="配置值")
    config_type = Column(String(50), comment="配置类型")
    
    # 配置信息
    title = Column(String(200), comment="配置标题")
    description = Column(Text, comment="配置描述")
    category = Column(String(50), comment="配置分类")
    
    # 验证规则
    validation_rules = Column(JSON, comment="验证规则")
    default_value = Column(JSON, comment="默认值")
    is_required = Column(Boolean, default=False, comment="是否必需")
    
    # 状态信息
    is_active = Column(Boolean, default=True, comment="是否激活")
    is_system = Column(Boolean, default=False, comment="是否系统配置")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), comment="创建者ID")
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_statistics_configs_key', 'config_key'),
        Index('idx_statistics_configs_category', 'category'),
        Index('idx_statistics_configs_active', 'is_active'),
        {'comment': '统计配置表'}
    )


# 在User模型中添加反向关系
def add_statistics_relationships():
    """在用户模型中添加统计相关的关系"""
    from .user import User
    
    # 添加关系属性
    if not hasattr(User, 'created_reports'):
        User.created_reports = relationship("StatisticsReport")
    
    if not hasattr(User, 'created_dashboards'):
        User.created_dashboards = relationship("StatisticsDashboard")
    
    if not hasattr(User, 'created_alerts'):
        User.created_alerts = relationship("StatisticsAlert")
    
    if not hasattr(User, 'created_configs'):
        User.created_configs = relationship("StatisticsConfig")