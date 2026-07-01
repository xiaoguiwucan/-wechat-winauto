"""
系统配置数据库模型

定义系统配置、日志管理、系统监控相关的数据库表结构。
"""

from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, Float, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from .base import BaseModel


class SystemConfig(BaseModel):
    """系统配置表"""
    __tablename__ = "system_configs"
    
    key = Column(String(200), nullable=False, unique=True, comment="配置键")
    value = Column(JSON, comment="配置值")
    type = Column(String(50), nullable=False, comment="配置类型")
    category = Column(String(50), nullable=False, comment="配置分类")
    
    # 配置信息
    title = Column(String(200), nullable=False, comment="配置标题")
    description = Column(Text, comment="配置描述")
    default_value = Column(JSON, comment="默认值")
    
    # 验证和约束
    validation_rules = Column(JSON, comment="验证规则")
    is_required = Column(Boolean, default=False, comment="是否必需")
    is_sensitive = Column(Boolean, default=False, comment="是否敏感信息")
    
    # 状态信息
    is_active = Column(Boolean, default=True, comment="是否激活")
    is_system = Column(Boolean, default=False, comment="是否系统配置")
    
    # 版本控制
    version = Column(Integer, default=1, comment="版本号")
    previous_value = Column(JSON, comment="上一个值")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_system_configs_key', 'key'),
        Index('idx_system_configs_category', 'category'),
        Index('idx_system_configs_type', 'type'),
        Index('idx_system_configs_active', 'is_active'),
        Index('idx_system_configs_system', 'is_system'),
        {'comment': '系统配置表'}
    )


class ConfigHistory(BaseModel):
    """配置历史表"""
    __tablename__ = "config_history"
    
    config_id = Column(Integer, ForeignKey("system_configs.id"), nullable=False, comment="配置ID")
    config_key = Column(String(200), nullable=False, comment="配置键")
    
    # 变更信息
    old_value = Column(JSON, comment="旧值")
    new_value = Column(JSON, comment="新值")
    change_type = Column(String(20), nullable=False, comment="变更类型")  # create, update, delete
    change_reason = Column(Text, comment="变更原因")
    
    # 操作信息
    changed_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="变更者ID")
    ip_address = Column(String(45), comment="IP地址")
    user_agent = Column(Text, comment="用户代理")
    
    # 关系
    config = relationship("SystemConfig")
    user = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_config_history_config_id', 'config_id'),
        Index('idx_config_history_key', 'config_key'),
        Index('idx_config_history_changed_by', 'changed_by'),
        Index('idx_config_history_created_at', 'created_at'),
        {'comment': '配置历史表'}
    )


class LogConfig(BaseModel):
    """日志配置表"""
    __tablename__ = "log_configs"
    
    logger_name = Column(String(200), nullable=False, unique=True, comment="日志器名称")
    level = Column(String(20), nullable=False, comment="日志级别")
    
    # 文件配置
    file_path = Column(String(500), comment="日志文件路径")
    max_file_size = Column(Integer, default=10485760, comment="最大文件大小(字节)")
    backup_count = Column(Integer, default=5, comment="备份文件数量")
    
    # 格式配置
    format_string = Column(Text, comment="日志格式")
    date_format = Column(String(100), comment="日期格式")
    
    # 过滤配置
    filter_rules = Column(JSON, comment="过滤规则")
    
    # 状态信息
    is_enabled = Column(Boolean, default=True, comment="是否启用")
    is_console_output = Column(Boolean, default=True, comment="是否控制台输出")
    is_file_output = Column(Boolean, default=True, comment="是否文件输出")
    
    # 统计信息
    total_logs = Column(Integer, default=0, comment="总日志数")
    error_count = Column(Integer, default=0, comment="错误数量")
    warning_count = Column(Integer, default=0, comment="警告数量")
    last_log_time = Column(DateTime, comment="最后日志时间")
    
    # 索引
    __table_args__ = (
        Index('idx_log_configs_name', 'logger_name'),
        Index('idx_log_configs_level', 'level'),
        Index('idx_log_configs_enabled', 'is_enabled'),
        {'comment': '日志配置表'}
    )


class SystemMonitor(BaseModel):
    """系统监控记录表"""
    __tablename__ = "system_monitors"
    
    metric_name = Column(String(100), nullable=False, comment="指标名称")
    metric_type = Column(String(50), nullable=False, comment="指标类型")
    
    # 指标数据
    value = Column(Float, nullable=False, comment="指标值")
    unit = Column(String(20), comment="单位")
    tags = Column(JSON, comment="标签")
    
    # 系统指标
    cpu_usage = Column(Float, comment="CPU使用率")
    memory_usage = Column(Float, comment="内存使用率")
    memory_total = Column(Integer, comment="总内存(MB)")
    memory_used = Column(Integer, comment="已用内存(MB)")
    disk_usage = Column(Float, comment="磁盘使用率")
    disk_total = Column(Integer, comment="总磁盘空间(GB)")
    disk_used = Column(Integer, comment="已用磁盘空间(GB)")
    
    # 网络和IO
    network_io = Column(JSON, comment="网络IO统计")
    disk_io = Column(JSON, comment="磁盘IO统计")
    
    # 进程信息
    process_count = Column(Integer, comment="进程数量")
    thread_count = Column(Integer, comment="线程数量")
    load_average = Column(JSON, comment="系统负载")
    
    # 时间信息
    collected_at = Column(DateTime, default=datetime.utcnow, comment="收集时间")
    
    # 索引
    __table_args__ = (
        Index('idx_system_monitors_metric', 'metric_name'),
        Index('idx_system_monitors_type', 'metric_type'),
        Index('idx_system_monitors_collected', 'collected_at'),
        {'comment': '系统监控记录表'}
    )


class SystemAlert(BaseModel):
    """系统预警表"""
    __tablename__ = "system_alerts"
    
    alert_type = Column(String(50), nullable=False, comment="预警类型")
    level = Column(String(20), nullable=False, comment="预警级别")
    
    # 预警内容
    title = Column(String(200), nullable=False, comment="预警标题")
    message = Column(Text, nullable=False, comment="预警消息")
    details = Column(JSON, comment="详细信息")
    
    # 关联信息
    source_type = Column(String(50), comment="来源类型")  # system, service, custom
    source_id = Column(String(100), comment="来源ID")
    related_config_id = Column(Integer, ForeignKey("system_configs.id"), comment="相关配置ID")
    
    # 状态信息
    is_active = Column(Boolean, default=True, comment="是否激活")
    is_acknowledged = Column(Boolean, default=False, comment="是否已确认")
    acknowledged_by = Column(Integer, ForeignKey("users.id"), comment="确认者ID")
    acknowledged_at = Column(DateTime, comment="确认时间")
    acknowledged_note = Column(Text, comment="确认备注")
    
    # 自动解决
    is_auto_resolved = Column(Boolean, default=False, comment="是否自动解决")
    resolved_at = Column(DateTime, comment="解决时间")
    resolution_note = Column(Text, comment="解决备注")
    
    # 通知信息
    notification_sent = Column(Boolean, default=False, comment="是否已发送通知")
    notification_channels = Column(JSON, comment="通知渠道")
    notification_count = Column(Integer, default=0, comment="通知次数")
    last_notification_at = Column(DateTime, comment="最后通知时间")
    
    # 关系
    related_config = relationship("SystemConfig")
    acknowledger = relationship("User", foreign_keys=[acknowledged_by])
    
    # 索引
    __table_args__ = (
        Index('idx_system_alerts_type', 'alert_type'),
        Index('idx_system_alerts_level', 'level'),
        Index('idx_system_alerts_active', 'is_active'),
        Index('idx_system_alerts_acknowledged', 'is_acknowledged'),
        Index('idx_system_alerts_created', 'created_at'),
        {'comment': '系统预警表'}
    )


class SystemTask(BaseModel):
    """系统任务表"""
    __tablename__ = "system_tasks"
    
    task_type = Column(String(50), nullable=False, comment="任务类型")
    task_name = Column(String(200), nullable=False, comment="任务名称")
    
    # 任务参数
    parameters = Column(JSON, comment="任务参数")
    environment = Column(JSON, comment="环境变量")
    
    # 执行信息
    status = Column(String(20), default="pending", comment="任务状态")
    progress = Column(Float, default=0.0, comment="进度百分比")
    
    # 时间信息
    scheduled_at = Column(DateTime, comment="计划执行时间")
    started_at = Column(DateTime, comment="开始时间")
    completed_at = Column(DateTime, comment="完成时间")
    timeout_seconds = Column(Integer, comment="超时时间(秒)")
    
    # 结果信息
    result = Column(JSON, comment="执行结果")
    error_message = Column(Text, comment="错误信息")
    error_trace = Column(Text, comment="错误堆栈")
    
    # 重试机制
    retry_count = Column(Integer, default=0, comment="重试次数")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    retry_delay = Column(Integer, default=60, comment="重试延迟(秒)")
    
    # 优先级和资源
    priority = Column(Integer, default=5, comment="优先级(1-10)")
    cpu_limit = Column(Float, comment="CPU限制")
    memory_limit = Column(Integer, comment="内存限制(MB)")
    
    # 依赖关系
    depends_on = Column(JSON, comment="依赖任务ID列表")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    
    # 关系
    creator = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_system_tasks_type', 'task_type'),
        Index('idx_system_tasks_status', 'status'),
        Index('idx_system_tasks_priority', 'priority'),
        Index('idx_system_tasks_created_by', 'created_by'),
        Index('idx_system_tasks_scheduled', 'scheduled_at'),
        {'comment': '系统任务表'}
    )


class BackupRecord(BaseModel):
    """备份记录表"""
    __tablename__ = "backup_records"
    
    backup_type = Column(String(50), nullable=False, comment="备份类型")
    backup_name = Column(String(200), nullable=False, comment="备份名称")
    
    # 文件信息
    file_path = Column(String(500), nullable=False, comment="文件路径")
    file_size = Column(Integer, comment="文件大小(字节)")
    checksum = Column(String(128), comment="文件校验和")
    
    # 备份配置
    compression_type = Column(String(20), comment="压缩类型")
    is_encrypted = Column(Boolean, default=False, comment="是否加密")
    encryption_algorithm = Column(String(50), comment="加密算法")
    
    # 备份内容
    included_tables = Column(JSON, comment="包含的表")
    included_files = Column(JSON, comment="包含的文件")
    excluded_items = Column(JSON, comment="排除的项目")
    
    # 状态信息
    status = Column(String(20), default="pending", comment="备份状态")
    progress = Column(Float, default=0.0, comment="备份进度")
    error_message = Column(Text, comment="错误信息")
    
    # 时间信息
    started_at = Column(DateTime, comment="开始时间")
    completed_at = Column(DateTime, comment="完成时间")
    expires_at = Column(DateTime, comment="过期时间")
    
    # 恢复信息
    restore_count = Column(Integer, default=0, comment="恢复次数")
    last_restored_at = Column(DateTime, comment="最后恢复时间")
    last_restored_by = Column(Integer, ForeignKey("users.id"), comment="最后恢复者ID")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    
    # 关系
    creator = relationship("User", foreign_keys=[created_by])
    last_restorer = relationship("User", foreign_keys=[last_restored_by])
    
    # 索引
    __table_args__ = (
        Index('idx_backup_records_type', 'backup_type'),
        Index('idx_backup_records_status', 'status'),
        Index('idx_backup_records_created_by', 'created_by'),
        Index('idx_backup_records_created_at', 'created_at'),
        Index('idx_backup_records_expires_at', 'expires_at'),
        {'comment': '备份记录表'}
    )


class MaintenanceRecord(BaseModel):
    """维护记录表"""
    __tablename__ = "maintenance_records"
    
    maintenance_type = Column(String(50), nullable=False, comment="维护类型")
    title = Column(String(200), nullable=False, comment="维护标题")
    description = Column(Text, comment="维护描述")
    
    # 维护时间
    planned_start = Column(DateTime, comment="计划开始时间")
    planned_end = Column(DateTime, comment="计划结束时间")
    actual_start = Column(DateTime, comment="实际开始时间")
    actual_end = Column(DateTime, comment="实际结束时间")
    
    # 维护范围
    affected_services = Column(JSON, comment="影响的服务")
    affected_users = Column(JSON, comment="影响的用户")
    downtime_minutes = Column(Integer, comment="停机时间(分钟)")
    
    # 状态信息
    status = Column(String(20), default="planned", comment="维护状态")
    is_emergency = Column(Boolean, default=False, comment="是否紧急维护")
    
    # 通知信息
    notification_message = Column(Text, comment="通知消息")
    notification_sent = Column(Boolean, default=False, comment="是否已发送通知")
    notification_channels = Column(JSON, comment="通知渠道")
    
    # 结果信息
    result = Column(Text, comment="维护结果")
    issues_found = Column(JSON, comment="发现的问题")
    actions_taken = Column(JSON, comment="采取的行动")
    
    # 基础字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, comment="创建者ID")
    performed_by = Column(Integer, ForeignKey("users.id"), comment="执行者ID")
    
    # 关系
    creator = relationship("User", foreign_keys=[created_by])
    performer = relationship("User", foreign_keys=[performed_by])
    
    # 索引
    __table_args__ = (
        Index('idx_maintenance_records_type', 'maintenance_type'),
        Index('idx_maintenance_records_status', 'status'),
        Index('idx_maintenance_records_planned_start', 'planned_start'),
        Index('idx_maintenance_records_emergency', 'is_emergency'),
        {'comment': '维护记录表'}
    )


# 在User模型中添加反向关系
def add_system_config_relationships():
    """在用户模型中添加系统配置相关的关系"""
    # 使用字符串引用避免循环导入
    from sqlalchemy.orm import relationship
    
    # 获取User模型
    from . import User
    
    # 添加关系属性
    if not hasattr(User, 'created_system_configs'):
        User.created_system_configs = relationship("SystemConfig")
    
    if not hasattr(User, 'created_system_tasks'):
        User.created_system_tasks = relationship("SystemTask")
    
    if not hasattr(User, 'created_backups'):
        User.created_backups = relationship("BackupRecord", foreign_keys="BackupRecord.created_by")