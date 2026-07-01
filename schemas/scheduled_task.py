"""
定时推送数据模式
"""
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, validator
from datetime import datetime, time
from enum import Enum




class TaskType(str, Enum):
    """任务类型"""
    SINGLE = "single"              # 单次任务
    RECURRING = "recurring"        # 循环任务
    CRON = "cron"                 # Cron表达式任务
    MESSAGE_PUSH = "message_push"  # 消息推送
    DATA_BACKUP = "data_backup"    # 数据备份
    SYSTEM_MAINTENANCE = "system_maintenance"  # 系统维护
    GROUP_NOTIFICATION = "group_notification"  # 群组通知


class TaskStatus(str, Enum):
    """任务状态"""
    PENDING = "pending"           # 等待执行
    RUNNING = "running"           # 正在执行
    COMPLETED = "completed"       # 已完成
    PAUSED = "paused"            # 已暂停
    FAILED = "failed"            # 执行失败
    CANCELLED = "cancelled"       # 已取消


class RecurrenceType(str, Enum):
    """循环类型"""
    DAILY = "daily"              # 每日
    WEEKLY = "weekly"            # 每周
    MONTHLY = "monthly"          # 每月
    HOURLY = "hourly"           # 每小时
    CUSTOM = "custom"           # 自定义间隔


class MessageTemplateType(str, Enum):
    """消息模板类型"""
    TEXT = "text"               # 纯文本
    RICH_TEXT = "rich_text"     # 富文本
    IMAGE = "image"             # 图片
    LINK = "link"              # 链接
    MIXED = "mixed"            # 混合类型


class PushTargetType(str, Enum):
    """推送目标类型"""
    ALL_GROUPS = "all_groups"      # 所有群组
    SPECIFIC_GROUPS = "specific_groups"  # 指定群组
    GROUP_TAGS = "group_tags"      # 按标签筛选群组
    ACTIVE_GROUPS = "active_groups"  # 活跃群组


class PushPriority(str, Enum):
    """推送优先级"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class ScheduledTaskTriggerType(str, Enum):
    """定时任务触发器类型"""
    CRON = "cron"                 # Cron表达式
    INTERVAL = "interval"          # 间隔执行
    DATE = "date"                 # 指定日期执行
    SINGLE = "single"             # 单次执行


# 基础模板模式
class MessageTemplateBase(BaseModel):
    """消息模板基础模式"""
    name: str = Field(..., description="模板名称")
    description: Optional[str] = Field(None, description="模板描述")
    template_type: MessageTemplateType = Field(..., description="模板类型")
    content: str = Field(..., description="模板内容")
    variables: Optional[Dict[str, Any]] = Field(None, description="模板变量")
    tags: Optional[List[str]] = Field(None, description="标签")
    enabled: bool = Field(default=True, description="是否启用")


class MessageTemplateCreate(MessageTemplateBase):
    """创建消息模板"""
    pass


class MessageTemplateUpdate(BaseModel):
    """更新消息模板"""
    name: Optional[str] = Field(None, description="模板名称")
    description: Optional[str] = Field(None, description="模板描述")
    template_type: Optional[MessageTemplateType] = Field(None, description="模板类型")
    content: Optional[str] = Field(None, description="模板内容")
    variables: Optional[Dict[str, Any]] = Field(None, description="模板变量")
    tags: Optional[List[str]] = Field(None, description="标签")
    enabled: Optional[bool] = Field(None, description="是否启用")


class MessageTemplateInDB(MessageTemplateBase):
    """数据库中的消息模板"""
    id: int = Field(..., description="模板ID")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    created_by: str = Field(..., description="创建者")
    use_count: int = Field(default=0, description="使用次数")
    last_used: Optional[datetime] = Field(None, description="最后使用时间")
    
    class Config:
        from_attributes = True


# 推送目标配置
class PushTarget(BaseModel):
    """推送目标配置"""
    target_type: PushTargetType = Field(..., description="目标类型")
    target_groups: Optional[List[str]] = Field(None, description="目标聊天配置ID列表")
    target_tags: Optional[List[str]] = Field(None, description="目标标签列表")
    exclude_groups: Optional[List[str]] = Field(None, description="排除的聊天配置ID列表")
    filter_conditions: Optional[Dict[str, Any]] = Field(None, description="筛选条件")


# 任务调度配置
class ScheduleConfig(BaseModel):
    """调度配置"""
    task_type: TaskType = Field(..., description="任务类型")
    
    # 单次任务配置
    execute_time: Optional[datetime] = Field(None, description="执行时间（单次任务）")
    
    # 循环任务配置
    recurrence_type: Optional[RecurrenceType] = Field(None, description="循环类型")
    interval_value: Optional[int] = Field(None, description="间隔值")
    interval_unit: Optional[str] = Field(None, description="间隔单位")
    
    # 每日任务时间配置
    daily_times: Optional[List[time]] = Field(None, description="每日执行时间列表")
    
    # 每周任务配置
    weekdays: Optional[List[int]] = Field(None, description="周几执行（0-6，0为周一）")
    weekly_time: Optional[time] = Field(None, description="每周执行时间")
    
    # 每月任务配置
    monthly_days: Optional[List[int]] = Field(None, description="每月第几天执行")
    monthly_time: Optional[time] = Field(None, description="每月执行时间")
    
    # Cron表达式
    cron_expression: Optional[str] = Field(None, description="Cron表达式")
    
    # 时间范围
    start_date: Optional[datetime] = Field(None, description="开始日期")
    end_date: Optional[datetime] = Field(None, description="结束日期")
    
    # 时区
    timezone: str = Field(default="Asia/Shanghai", description="时区")
    
    @validator('execute_time')
    def validate_single_task(cls, v, values):
        if values.get('task_type') == TaskType.SINGLE and not v:
            raise ValueError("单次任务必须指定执行时间")
        return v
    
    @validator('cron_expression')
    def validate_cron_task(cls, v, values):
        if values.get('task_type') == TaskType.CRON and not v:
            raise ValueError("Cron任务必须指定Cron表达式")
        return v


# 基础任务模式
class ScheduledTaskBase(BaseModel):
    """定时任务基础模式"""
    name: str = Field(..., description="任务名称")
    description: Optional[str] = Field(None, description="任务描述")
    template_id: int = Field(..., description="消息模板ID")
    push_targets: PushTarget = Field(..., description="推送目标")
    schedule_config: ScheduleConfig = Field(..., description="调度配置")
    priority: PushPriority = Field(default=PushPriority.NORMAL, description="优先级")
    enabled: bool = Field(default=True, description="是否启用")
    max_retries: int = Field(default=3, ge=0, le=10, description="最大重试次数")
    retry_interval: int = Field(default=300, ge=60, le=3600, description="重试间隔(秒)")


class ScheduledTaskCreate(ScheduledTaskBase):
    """创建定时任务"""
    pass


class ScheduledTaskUpdate(BaseModel):
    """更新定时任务"""
    name: Optional[str] = Field(None, description="任务名称")
    description: Optional[str] = Field(None, description="任务描述")
    template_id: Optional[int] = Field(None, description="消息模板ID")
    push_targets: Optional[PushTarget] = Field(None, description="推送目标")
    schedule_config: Optional[ScheduleConfig] = Field(None, description="调度配置")
    priority: Optional[PushPriority] = Field(None, description="优先级")
    enabled: Optional[bool] = Field(None, description="是否启用")
    max_retries: Optional[int] = Field(None, ge=0, le=10, description="最大重试次数")
    retry_interval: Optional[int] = Field(None, ge=60, le=3600, description="重试间隔(秒)")


class ScheduledTaskInDB(ScheduledTaskBase):
    """数据库中的定时任务"""
    id: int = Field(..., description="任务ID")
    job_id: Optional[str] = Field(None, description="调度器任务ID")
    status: TaskStatus = Field(default=TaskStatus.PENDING, description="任务状态")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    created_by: str = Field(..., description="创建者")
    last_run: Optional[datetime] = Field(None, description="最后执行时间")
    next_run: Optional[datetime] = Field(None, description="下次执行时间")
    run_count: int = Field(default=0, description="执行次数")
    success_count: int = Field(default=0, description="成功次数")
    failure_count: int = Field(default=0, description="失败次数")
    
    class Config:
        from_attributes = True


# 任务执行记录
class TaskExecutionBase(BaseModel):
    """任务执行记录基础模式"""
    task_id: int = Field(..., description="任务ID")
    execution_time: datetime = Field(..., description="执行时间")
    status: TaskStatus = Field(..., description="执行状态")
    target_count: int = Field(..., description="目标数量")
    success_count: int = Field(default=0, description="成功数量")
    failure_count: int = Field(default=0, description="失败数量")
    error_message: Optional[str] = Field(None, description="错误信息")
    execution_duration: Optional[float] = Field(None, description="执行耗时(秒)")
    details: Optional[Dict[str, Any]] = Field(None, description="执行详情")


class TaskExecutionCreate(TaskExecutionBase):
    """创建任务执行记录"""
    pass


class TaskExecutionInDB(TaskExecutionBase):
    """数据库中的任务执行记录"""
    id: int = Field(..., description="记录ID")
    created_at: datetime = Field(..., description="创建时间")
    
    class Config:
        from_attributes = True


# 消息推送记录
class PushRecordBase(BaseModel):
    """推送记录基础模式"""
    execution_id: int = Field(..., description="执行记录ID")
    task_id: int = Field(..., description="任务ID")
    group_id: str = Field(..., description="聊天配置ID")
    group_name: Optional[str] = Field(None, description="群组/私聊名称")
    message_content: str = Field(..., description="消息内容")
    push_time: datetime = Field(..., description="推送时间")
    status: str = Field(..., description="推送状态")
    error_message: Optional[str] = Field(None, description="错误信息")
    retry_count: int = Field(default=0, description="重试次数")


class PushRecordCreate(PushRecordBase):
    """创建推送记录"""
    pass


class PushRecordInDB(PushRecordBase):
    """数据库中的推送记录"""
    id: int = Field(..., description="记录ID")
    
    class Config:
        from_attributes = True


# 搜索和查询相关
class TaskSearchRequest(BaseModel):
    """任务搜索请求"""
    keyword: Optional[str] = Field(None, description="关键词")
    status: Optional[TaskStatus] = Field(None, description="任务状态")
    task_type: Optional[TaskType] = Field(None, description="任务类型")
    created_by: Optional[str] = Field(None, description="创建者")
    enabled: Optional[bool] = Field(None, description="是否启用")
    start_date: Optional[datetime] = Field(None, description="开始时间")
    end_date: Optional[datetime] = Field(None, description="结束时间")
    tags: Optional[List[str]] = Field(None, description="标签")
    skip: int = Field(default=0, ge=0, description="跳过数量")
    limit: int = Field(default=20, ge=1, le=100, description="返回数量")


class TaskSearchResponse(BaseModel):
    """任务搜索响应"""
    tasks: List[ScheduledTaskInDB] = Field(..., description="任务列表")
    total: int = Field(..., description="总数量")
    skip: int = Field(..., description="跳过数量")
    limit: int = Field(..., description="返回数量")


class TemplateSearchRequest(BaseModel):
    """模板搜索请求"""
    keyword: Optional[str] = Field(None, description="关键词")
    template_type: Optional[MessageTemplateType] = Field(None, description="模板类型")
    tags: Optional[List[str]] = Field(None, description="标签")
    enabled: Optional[bool] = Field(None, description="是否启用")
    skip: int = Field(default=0, ge=0, description="跳过数量")
    limit: int = Field(default=20, ge=1, le=100, description="返回数量")


class TemplateSearchResponse(BaseModel):
    """模板搜索响应"""
    templates: List[MessageTemplateInDB] = Field(..., description="模板列表")
    total: int = Field(..., description="总数量")
    skip: int = Field(..., description="跳过数量")
    limit: int = Field(..., description="返回数量")


# 任务操作相关
class TaskOperationRequest(BaseModel):
    """任务操作请求"""
    action: str = Field(..., description="操作类型")
    task_ids: Optional[List[int]] = Field(None, description="任务ID列表")
    reason: Optional[str] = Field(None, description="操作原因")


class TaskOperationResult(BaseModel):
    """任务操作结果"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(..., description="结果消息")
    task_id: int = Field(..., description="任务ID")
    details: Optional[Dict[str, Any]] = Field(None, description="详细信息")


class BatchTaskOperationResult(BaseModel):
    """批量任务操作结果"""
    total: int = Field(..., description="总数量")
    successful: int = Field(..., description="成功数量")
    failed: int = Field(..., description="失败数量")
    results: List[TaskOperationResult] = Field(..., description="操作结果列表")


# 统计和分析相关
class TaskStatistics(BaseModel):
    """任务统计"""
    total_tasks: int = Field(..., description="总任务数")
    active_tasks: int = Field(..., description="活跃任务数")
    pending_tasks: int = Field(..., description="等待任务数")
    completed_tasks: int = Field(..., description="已完成任务数")
    failed_tasks: int = Field(..., description="失败任务数")
    total_executions: int = Field(..., description="总执行次数")
    success_rate: float = Field(..., description="成功率")
    avg_execution_time: float = Field(..., description="平均执行时间")


class PushStatistics(BaseModel):
    """推送统计"""
    total_pushes: int = Field(..., description="总推送数")
    successful_pushes: int = Field(..., description="成功推送数")
    failed_pushes: int = Field(..., description="失败推送数")
    success_rate: float = Field(..., description="成功率")
    total_groups: int = Field(..., description="涉及群组数")
    avg_push_time: float = Field(..., description="平均推送时间")


class TaskAnalytics(BaseModel):
    """任务分析"""
    task_statistics: TaskStatistics = Field(..., description="任务统计")
    push_statistics: PushStatistics = Field(..., description="推送统计")
    execution_trend: List[Dict[str, Any]] = Field(..., description="执行趋势")
    popular_templates: List[Dict[str, Any]] = Field(..., description="热门模板")
    group_distribution: List[Dict[str, Any]] = Field(..., description="群组分布")


# 测试相关
class TaskTestRequest(BaseModel):
    """任务测试请求"""
    template_id: int = Field(..., description="模板ID")
    target_groups: List[str] = Field(..., description="测试聊天配置ID列表")
    test_variables: Optional[Dict[str, Any]] = Field(None, description="测试变量")
    dry_run: bool = Field(default=True, description="是否为预演模式")


class TaskTestResult(BaseModel):
    """任务测试结果"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(..., description="结果消息")
    rendered_content: Optional[str] = Field(None, description="渲染后内容")
    target_groups: List[str] = Field(..., description="目标群组")
    estimated_time: Optional[float] = Field(None, description="预计耗时")
    warnings: List[str] = Field(default_factory=list, description="警告信息")
    errors: List[str] = Field(default_factory=list, description="错误信息")


# 模板渲染相关
class TemplateRenderRequest(BaseModel):
    """模板渲染请求"""
    template_content: str = Field(..., description="模板内容")
    variables: Dict[str, Any] = Field(..., description="变量数据")
    template_type: MessageTemplateType = Field(default=MessageTemplateType.TEXT, description="模板类型")


class TemplateRenderResult(BaseModel):
    """模板渲染结果"""
    success: bool = Field(..., description="是否成功")
    rendered_content: Optional[str] = Field(None, description="渲染后内容")
    error_message: Optional[str] = Field(None, description="错误信息")
    used_variables: List[str] = Field(default_factory=list, description="使用的变量")
    missing_variables: List[str] = Field(default_factory=list, description="缺失的变量")


# 导入导出相关
class TaskExportRequest(BaseModel):
    """任务导出请求"""
    task_ids: Optional[List[int]] = Field(None, description="任务ID列表，为空则导出所有")
    export_format: str = Field(default="json", description="导出格式")
    include_templates: bool = Field(default=True, description="是否包含模板")
    include_history: bool = Field(default=False, description="是否包含历史记录")


class TaskImportRequest(BaseModel):
    """任务导入请求"""
    import_data: Dict[str, Any] = Field(..., description="导入数据")
    import_format: str = Field(default="json", description="导入格式")
    overwrite_existing: bool = Field(default=False, description="是否覆盖已存在的任务")
    import_templates: bool = Field(default=True, description="是否导入模板")


class TaskImportResult(BaseModel):
    """任务导入结果"""
    success: bool = Field(..., description="是否成功")
    imported_tasks: int = Field(..., description="导入任务数")
    imported_templates: int = Field(..., description="导入模板数")
    skipped_items: int = Field(..., description="跳过的项目数")
    errors: List[str] = Field(default_factory=list, description="错误信息")
    warnings: List[str] = Field(default_factory=list, description="警告信息")


# 快速创建相关
class QuickTaskRequest(BaseModel):
    """快速创建任务请求"""
    name: str = Field(..., description="任务名称")
    message_content: str = Field(..., description="消息内容")
    target_groups: List[str] = Field(..., description="目标群组")
    execute_time: datetime = Field(..., description="执行时间")
    task_type: TaskType = Field(default=TaskType.SINGLE, description="任务类型")


class QuickTaskResult(BaseModel):
    """快速创建任务结果"""
    success: bool = Field(..., description="是否成功")
    task_id: Optional[int] = Field(None, description="任务ID")
    template_id: Optional[int] = Field(None, description="模板ID")
    message: str = Field(..., description="结果消息")
    next_run_time: Optional[datetime] = Field(None, description="下次执行时间")