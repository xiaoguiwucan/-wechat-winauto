"""
定时推送数据模型
"""
from sqlalchemy import Column, Integer, String, Text, Boolean, Float, DateTime, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from .base import BaseModel


class MessageTemplate(BaseModel):
    """消息模板模型"""
    __tablename__ = "message_templates"
    
    # 基础信息
    name = Column(String(100), nullable=False, comment="模板名称")
    description = Column(Text, comment="模板描述")
    template_type = Column(String(20), nullable=False, default="text", comment="模板类型")
    
    # 模板内容
    content = Column(Text, nullable=False, comment="模板内容")
    variables = Column(JSON, comment="模板变量定义")
    
    # 分类和标签
    category = Column(String(50), comment="分类")
    tags = Column(JSON, comment="标签列表")
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    is_system = Column(Boolean, default=False, comment="是否为系统模板")
    
    # 统计信息
    use_count = Column(Integer, default=0, comment="使用次数")
    last_used = Column(DateTime, comment="最后使用时间")
    
    # 创建者信息
    created_by = Column(String(100), nullable=False, comment="创建者")
    
    # 版本信息
    version = Column(String(20), default="1.0", comment="版本号")
    
    # 关联关系
    scheduled_tasks = relationship("ScheduledTask", back_populates="template")
    
    # 索引
    __table_args__ = (
        Index('idx_template_name', 'name'),
        Index('idx_template_type', 'template_type'),
        Index('idx_template_enabled', 'enabled'),
        Index('idx_template_created_by', 'created_by'),
    )


class ScheduledTask(BaseModel):
    """定时任务模型"""
    __tablename__ = "scheduled_tasks"
    
    # 基础信息
    name = Column(String(100), nullable=False, comment="任务名称")
    description = Column(Text, comment="任务描述")
    
    # 关联模板
    template_id = Column(Integer, ForeignKey('message_templates.id'), nullable=False, comment="消息模板ID")
    
    # 推送目标配置
    push_targets = Column(JSON, nullable=False, comment="推送目标配置")
    
    # 调度配置
    schedule_config = Column(JSON, nullable=False, comment="调度配置")
    
    # 任务状态
    status = Column(String(20), default="pending", comment="任务状态")
    priority = Column(String(20), default="normal", comment="优先级")
    enabled = Column(Boolean, default=True, comment="是否启用")
    
    # 调度器信息
    job_id = Column(String(100), unique=True, comment="调度器任务ID")
    
    # 执行配置
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    retry_interval = Column(Integer, default=300, comment="重试间隔(秒)")
    timeout = Column(Integer, default=60, comment="执行超时时间(秒)")
    
    # 执行统计
    run_count = Column(Integer, default=0, comment="执行次数")
    success_count = Column(Integer, default=0, comment="成功次数")
    failure_count = Column(Integer, default=0, comment="失败次数")
    
    # 时间信息
    last_run = Column(DateTime, comment="最后执行时间")
    next_run = Column(DateTime, comment="下次执行时间")
    
    # 创建者信息
    created_by = Column(String(100), nullable=False, comment="创建者")
    
    # 执行历史记录
    execution_history = Column(JSON, comment="执行历史记录")
    
    # 扩展信息
    metadata_info = Column(JSON, comment="元数据信息")
    
    # 关联关系
    template = relationship("MessageTemplate", back_populates="scheduled_tasks")
    executions = relationship("TaskExecution", back_populates="task", cascade="all, delete-orphan")
    push_records = relationship("PushRecord", back_populates="task", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_task_name', 'name'),
        Index('idx_task_status', 'status'),
        Index('idx_task_enabled', 'enabled'),
        Index('idx_task_job_id', 'job_id'),
        Index('idx_task_next_run', 'next_run'),
        Index('idx_task_created_by', 'created_by'),
    )


class TaskExecution(BaseModel):
    """任务执行记录模型"""
    __tablename__ = "task_executions"
    
    # 关联任务
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), nullable=False, comment="任务ID")
    
    # 执行信息
    execution_time = Column(DateTime, nullable=False, comment="执行时间")
    status = Column(String(20), nullable=False, comment="执行状态")
    
    # 执行结果统计
    target_count = Column(Integer, nullable=False, comment="目标数量")
    success_count = Column(Integer, default=0, comment="成功数量")
    failure_count = Column(Integer, default=0, comment="失败数量")
    
    # 执行详情
    execution_duration = Column(Float, comment="执行耗时(秒)")
    error_message = Column(Text, comment="错误信息")
    details = Column(JSON, comment="执行详情")
    
    # 调度信息
    trigger_type = Column(String(20), comment="触发类型: scheduled, manual, retry")
    triggered_by = Column(String(100), comment="触发者")
    
    # 系统信息
    server_info = Column(JSON, comment="服务器信息")
    
    # 关联关系
    task = relationship("ScheduledTask", back_populates="executions")
    push_records = relationship("PushRecord", back_populates="execution", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_execution_task_id', 'task_id'),
        Index('idx_execution_time', 'execution_time'),
        Index('idx_execution_status', 'status'),
    )


class PushRecord(BaseModel):
    """推送记录模型"""
    __tablename__ = "push_records"
    
    # 关联信息
    execution_id = Column(Integer, ForeignKey('task_executions.id'), nullable=False, comment="执行记录ID")
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), nullable=False, comment="任务ID")
    
    # 推送目标
    group_id = Column(String(100), nullable=False, comment="聊天配置ID")
    group_name = Column(String(100), comment="群组/私聊名称")
    
    # 推送内容
    message_content = Column(Text, nullable=False, comment="消息内容")
    message_type = Column(String(20), default="text", comment="消息类型")
    
    # 推送状态
    push_time = Column(DateTime, nullable=False, comment="推送时间")
    status = Column(String(20), nullable=False, comment="推送状态")
    error_message = Column(Text, comment="错误信息")
    
    # 重试信息
    retry_count = Column(Integer, default=0, comment="重试次数")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    last_retry = Column(DateTime, comment="最后重试时间")
    
    # 响应信息
    response_time = Column(Float, comment="响应时间(毫秒)")
    response_data = Column(JSON, comment="响应数据")
    
    # 扩展信息
    extra_data = Column(JSON, comment="额外数据")
    
    # 关联关系
    execution = relationship("TaskExecution", back_populates="push_records")
    task = relationship("ScheduledTask", back_populates="push_records")
    
    # 索引
    __table_args__ = (
        Index('idx_push_execution_id', 'execution_id'),
        Index('idx_push_task_id', 'task_id'),
        Index('idx_push_group_id', 'group_id'),
        Index('idx_push_time', 'push_time'),
        Index('idx_push_status', 'status'),
    )


class TaskScheduler(BaseModel):
    """任务调度器状态模型"""
    __tablename__ = "task_schedulers"
    
    # 调度器信息
    scheduler_id = Column(String(100), unique=True, nullable=False, comment="调度器ID")
    scheduler_name = Column(String(100), nullable=False, comment="调度器名称")
    
    # 状态信息
    status = Column(String(20), default="running", comment="调度器状态")
    started_at = Column(DateTime, comment="启动时间")
    last_heartbeat = Column(DateTime, comment="最后心跳时间")
    
    # 配置信息
    config = Column(JSON, comment="调度器配置")
    
    # 统计信息
    managed_jobs = Column(Integer, default=0, comment="管理的任务数")
    completed_jobs = Column(Integer, default=0, comment="完成的任务数")
    failed_jobs = Column(Integer, default=0, comment="失败的任务数")
    
    # 系统信息
    host_info = Column(JSON, comment="主机信息")
    version = Column(String(20), comment="版本信息")
    
    # 索引
    __table_args__ = (
        Index('idx_scheduler_status', 'status'),
        Index('idx_scheduler_heartbeat', 'last_heartbeat'),
    )


class TaskLock(BaseModel):
    """任务锁模型"""
    __tablename__ = "task_locks"
    
    # 锁信息
    lock_key = Column(String(100), unique=True, nullable=False, comment="锁键")
    lock_value = Column(String(100), nullable=False, comment="锁值")
    
    # 任务信息
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), comment="任务ID")
    task_name = Column(String(100), comment="任务名称")
    
    # 锁状态
    locked_at = Column(DateTime, nullable=False, comment="加锁时间")
    expires_at = Column(DateTime, nullable=False, comment="过期时间")
    locked_by = Column(String(100), nullable=False, comment="锁持有者")
    
    # 锁类型
    lock_type = Column(String(20), default="execution", comment="锁类型")
    
    # 额外信息
    metadata_info = Column(JSON, comment="元数据")
    
    # 索引
    __table_args__ = (
        Index('idx_lock_key', 'lock_key'),
        Index('idx_lock_expires', 'expires_at'),
        Index('idx_lock_task_id', 'task_id'),
    )


class TaskNotification(BaseModel):
    """任务通知模型"""
    __tablename__ = "task_notifications"
    
    # 关联任务
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), nullable=False, comment="任务ID")
    execution_id = Column(Integer, ForeignKey('task_executions.id'), comment="执行记录ID")
    
    # 通知信息
    notification_type = Column(String(20), nullable=False, comment="通知类型")
    title = Column(String(200), nullable=False, comment="通知标题")
    content = Column(Text, comment="通知内容")
    
    # 通知目标
    notify_users = Column(JSON, comment="通知用户列表")
    notify_channels = Column(JSON, comment="通知渠道列表")
    
    # 通知状态
    status = Column(String(20), default="pending", comment="通知状态")
    sent_at = Column(DateTime, comment="发送时间")
    
    # 通知配置
    priority = Column(String(20), default="normal", comment="优先级")
    retry_count = Column(Integer, default=0, comment="重试次数")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    
    # 响应信息
    response_data = Column(JSON, comment="响应数据")
    error_message = Column(Text, comment="错误信息")
    
    # 索引
    __table_args__ = (
        Index('idx_notification_task_id', 'task_id'),
        Index('idx_notification_type', 'notification_type'),
        Index('idx_notification_status', 'status'),
        Index('idx_notification_sent_at', 'sent_at'),
    )


class TaskMetrics(BaseModel):
    """任务指标模型"""
    __tablename__ = "task_metrics"
    
    # 关联信息
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), comment="任务ID")
    execution_id = Column(Integer, ForeignKey('task_executions.id'), comment="执行记录ID")
    
    # 指标名称
    metric_name = Column(String(100), nullable=False, comment="指标名称")
    metric_type = Column(String(20), nullable=False, comment="指标类型")
    
    # 指标值
    metric_value = Column(Float, comment="指标值")
    metric_data = Column(JSON, comment="指标数据")
    
    # 时间信息
    measured_at = Column(DateTime, nullable=False, comment="测量时间")
    
    # 标签信息
    labels = Column(JSON, comment="标签")
    
    # 索引
    __table_args__ = (
        Index('idx_metrics_task_id', 'task_id'),
        Index('idx_metrics_name', 'metric_name'),
        Index('idx_metrics_measured_at', 'measured_at'),
    )


class TemplateVersion(BaseModel):
    """模板版本模型"""
    __tablename__ = "template_versions"
    
    # 关联模板
    template_id = Column(Integer, ForeignKey('message_templates.id'), nullable=False, comment="模板ID")
    
    # 版本信息
    version = Column(String(20), nullable=False, comment="版本号")
    version_name = Column(String(100), comment="版本名称")
    
    # 版本内容
    content = Column(Text, nullable=False, comment="模板内容")
    variables = Column(JSON, comment="变量定义")
    
    # 变更信息
    change_log = Column(Text, comment="变更日志")
    created_by = Column(String(100), nullable=False, comment="创建者")
    
    # 状态信息
    is_active = Column(Boolean, default=False, comment="是否为当前版本")
    
    # 索引
    __table_args__ = (
        Index('idx_version_template_id', 'template_id'),
        Index('idx_version_number', 'version'),
        Index('idx_version_active', 'is_active'),
    )