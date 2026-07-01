"""
聊天配置管理模块的Pydantic数据模型
"""
from datetime import datetime
from typing import Any, Dict, List, Optional, Union, Literal
from pydantic import BaseModel, Field, validator
from enum import Enum


class GroupType(str, Enum):
    """群组类型枚举"""
    WECHAT = "wechat"
    QQ = "qq"
    TELEGRAM = "telegram"
    CUSTOM = "custom"


class GroupStatus(str, Enum):
    """群组状态枚举"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class GroupRole(str, Enum):
    """群成员角色"""
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    GUEST = "guest"


class RuleType(str, Enum):
    """规则类型"""
    AUTO_REPLY = "auto_reply"
    WELCOME = "welcome"
    KEYWORD_FILTER = "keyword_filter"
    CONTENT_MODERATION = "content_moderation"
    TIME_RESTRICTION = "time_restriction"
    MEMBER_LIMIT = "member_limit"
    CUSTOM = "custom"


class RuleAction(str, Enum):
    """规则动作"""
    REPLY = "reply"
    MUTE = "mute"
    KICK = "kick"
    WARNING = "warning"
    APPROVE = "approve"
    REJECT = "reject"
    CUSTOM = "custom"


class TriggerType(str, Enum):
    """触发器类型"""
    MESSAGE = "message"
    JOIN = "join"
    LEAVE = "leave"
    TIME = "time"
    KEYWORD = "keyword"
    PATTERN = "pattern"


class OperationStrategy(str, Enum):
    """运营策略类型"""
    ENGAGEMENT = "engagement"
    CONTENT_PROMOTION = "content_promotion"
    MEMBER_GROWTH = "member_growth"
    QUALITY_CONTROL = "quality_control"
    AUTOMATED_MODERATION = "automated_moderation"


# 基础群组模型
class GroupBase(BaseModel):
    """群组基础模型"""
    name: str = Field(..., min_length=1, max_length=100, description="群组/私聊名称")
    description: Optional[str] = Field(None, max_length=500, description="群组描述")
    group_type: GroupType = Field(GroupType.WECHAT, description="群组类型")
    platform_group_id: Optional[str] = Field(None, max_length=200, description="平台聊天配置ID")
    category: Optional[str] = Field(None, max_length=50, description="群组分类")
    tags: Optional[List[str]] = Field(default_factory=list, description="群组标签")
    max_members: Optional[int] = Field(None, ge=1, le=10000, description="最大成员数")
    is_public: bool = Field(True, description="是否公开群组")
    
    @validator('tags')
    def validate_tags(cls, v):
        if v and len(v) > 10:
            raise ValueError('标签数量不能超过10个')
        return v


class GroupCreate(GroupBase):
    """创建群组的请求模型"""
    owner_id: Optional[str] = Field(None, description="群主ID")
    initial_config: Optional[Dict[str, Any]] = Field(default_factory=dict, description="初始配置")


class GroupUpdate(BaseModel):
    """更新群组的请求模型"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="群组/私聊名称")
    description: Optional[str] = Field(None, max_length=500, description="群组描述")
    category: Optional[str] = Field(None, max_length=50, description="群组分类")
    tags: Optional[List[str]] = Field(None, description="群组标签")
    max_members: Optional[int] = Field(None, ge=1, le=10000, description="最大成员数")
    is_public: Optional[bool] = Field(None, description="是否公开群组")
    status: Optional[GroupStatus] = Field(None, description="群组状态")
    config: Optional[Dict[str, Any]] = Field(None, description="群组配置")


class GroupInDB(GroupBase):
    """数据库中的群组模型"""
    id: int
    status: GroupStatus
    member_count: int = 0
    owner_id: Optional[str]
    owner_name: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    stats: Optional[Dict[str, Any]] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    last_active_time: Optional[datetime] = None
    
    class Config:
        from_attributes = True
        populate_by_name = True


# 群组成员管理
class GroupMemberBase(BaseModel):
    """群成员基础模型"""
    member_id: str = Field(..., description="成员ID")
    member_name: Optional[str] = Field(None, max_length=100, description="成员名称")
    nickname: Optional[str] = Field(None, max_length=100, description="成员昵称")
    role: GroupRole = Field(GroupRole.MEMBER, description="成员角色")


class GroupMemberCreate(GroupMemberBase):
    """添加群成员"""
    join_source: Optional[str] = Field(None, description="加入来源")
    invitation_code: Optional[str] = Field(None, description="邀请码")


class GroupMemberUpdate(BaseModel):
    """更新群成员"""
    member_name: Optional[str] = Field(None, max_length=100, description="成员名称")
    nickname: Optional[str] = Field(None, max_length=100, description="成员昵称")
    role: Optional[GroupRole] = Field(None, description="成员角色")
    is_muted: Optional[bool] = Field(None, description="是否被禁言")
    mute_until: Optional[datetime] = Field(None, description="禁言截止时间")


class GroupMemberInDB(GroupMemberBase):
    """数据库中的群成员模型"""
    id: int
    group_id: int
    join_time: datetime
    last_active_time: Optional[datetime]
    message_count: int = 0
    is_muted: bool = False
    mute_until: Optional[datetime]
    stats: Optional[Dict[str, Any]] = Field(default_factory=dict)
    
    class Config:
        from_attributes = True


# 群组规则管理
class GroupRuleBase(BaseModel):
    """群规则基础模型"""
    name: str = Field(..., min_length=1, max_length=100, description="规则名称")
    rule_type: RuleType = Field(..., description="规则类型")
    description: Optional[str] = Field(None, max_length=500, description="规则描述")
    trigger_type: TriggerType = Field(..., description="触发器类型")
    trigger_config: Dict[str, Any] = Field(default_factory=dict, description="触发器配置")
    action: RuleAction = Field(..., description="执行动作")
    action_config: Dict[str, Any] = Field(default_factory=dict, description="动作配置")
    priority: int = Field(1, ge=1, le=100, description="优先级")
    is_enabled: bool = Field(True, description="是否启用")


class GroupRuleCreate(GroupRuleBase):
    """创建群规则"""
    pass


class GroupRuleUpdate(BaseModel):
    """更新群规则"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="规则名称")
    description: Optional[str] = Field(None, max_length=500, description="规则描述")
    trigger_config: Optional[Dict[str, Any]] = Field(None, description="触发器配置")
    action_config: Optional[Dict[str, Any]] = Field(None, description="动作配置")
    priority: Optional[int] = Field(None, ge=1, le=100, description="优先级")
    is_enabled: Optional[bool] = Field(None, description="是否启用")


class GroupRuleInDB(GroupRuleBase):
    """数据库中的群规则模型"""
    id: int
    group_id: int
    execution_count: int = 0
    last_execution_time: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str]
    
    class Config:
        from_attributes = True


# 群组运营策略
class GroupStrategyBase(BaseModel):
    """运营策略基础模型"""
    name: str = Field(..., min_length=1, max_length=100, description="策略名称")
    strategy_type: OperationStrategy = Field(..., description="策略类型")
    description: Optional[str] = Field(None, max_length=500, description="策略描述")
    config: Dict[str, Any] = Field(default_factory=dict, description="策略配置")
    schedule_config: Optional[Dict[str, Any]] = Field(None, description="调度配置")
    is_enabled: bool = Field(True, description="是否启用")


class GroupStrategyCreate(GroupStrategyBase):
    """创建运营策略"""
    pass


class GroupStrategyUpdate(BaseModel):
    """更新运营策略"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="策略名称")
    description: Optional[str] = Field(None, max_length=500, description="策略描述")
    config: Optional[Dict[str, Any]] = Field(None, description="策略配置")
    schedule_config: Optional[Dict[str, Any]] = Field(None, description="调度配置")
    is_enabled: Optional[bool] = Field(None, description="是否启用")


class GroupStrategyInDB(GroupStrategyBase):
    """数据库中的运营策略模型"""
    id: int
    group_id: int
    execution_count: int = 0
    last_execution_time: Optional[datetime]
    next_execution_time: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str]
    
    class Config:
        from_attributes = True


# 搜索和查询模型
class GroupSearchRequest(BaseModel):
    """群组搜索请求"""
    keyword: Optional[str] = Field(None, description="关键词")
    group_type: Optional[GroupType] = Field(None, description="群组类型")
    status: Optional[GroupStatus] = Field(None, description="群组状态")
    category: Optional[str] = Field(None, description="群组分类")
    tags: Optional[List[str]] = Field(None, description="标签过滤")
    owner_id: Optional[str] = Field(None, description="群主ID")
    member_count_min: Optional[int] = Field(None, ge=0, description="最小成员数")
    member_count_max: Optional[int] = Field(None, ge=0, description="最大成员数")
    created_after: Optional[datetime] = Field(None, description="创建时间起")
    created_before: Optional[datetime] = Field(None, description="创建时间止")
    sort_by: Optional[str] = Field("created_at", description="排序字段")
    sort_order: Optional[Literal["asc", "desc"]] = Field("desc", description="排序方向")


class GroupSearchResponse(BaseModel):
    """群组搜索响应"""
    groups: List[GroupInDB]
    total: int
    page: int
    size: int
    has_next: bool


# 群组统计模型
class GroupStatistics(BaseModel):
    """群组统计数据"""
    group_id: int
    member_count: int
    active_members_today: int
    active_members_week: int
    message_count_today: int
    message_count_week: int
    message_count_month: int
    avg_daily_messages: float
    peak_active_time: Optional[str]
    member_growth_rate: float
    engagement_rate: float
    rule_execution_count: int
    strategy_execution_count: int
    last_updated: datetime


class GroupAnalytics(BaseModel):
    """群组分析数据"""
    group_id: int
    time_period: str
    member_activity: Dict[str, Any]
    message_trends: Dict[str, Any]
    content_analysis: Dict[str, Any]
    engagement_metrics: Dict[str, Any]
    rule_performance: Dict[str, Any]
    recommendations: List[str]


# 批量操作模型
class GroupBatchOperation(BaseModel):
    """群组批量操作"""
    group_ids: List[int] = Field(..., min_items=1, description="聊天配置ID列表")
    operation: str = Field(..., description="操作类型")
    parameters: Optional[Dict[str, Any]] = Field(default_factory=dict, description="操作参数")


class GroupBatchResult(BaseModel):
    """批量操作结果"""
    success_count: int
    failed_count: int
    results: List[Dict[str, Any]]
    errors: List[str]


# 群组配置模型
class GroupConfigTemplate(BaseModel):
    """群组配置模板"""
    name: str = Field(..., description="模板名称")
    description: Optional[str] = Field(None, description="模板描述")
    config: Dict[str, Any] = Field(..., description="配置内容")
    applicable_types: List[GroupType] = Field(..., description="适用群组类型")
    is_default: bool = Field(False, description="是否默认模板")


class GroupConfigUpdate(BaseModel):
    """群组配置更新"""
    welcome_message: Optional[str] = Field(None, description="欢迎消息")
    auto_reply_enabled: Optional[bool] = Field(None, description="是否启用自动回复")
    keyword_detection_enabled: Optional[bool] = Field(None, description="是否启用关键词检测")
    faq_enabled: Optional[bool] = Field(None, description="是否启用FAQ")
    llm_enabled: Optional[bool] = Field(None, description="是否启用LLM")
    moderation_enabled: Optional[bool] = Field(None, description="是否启用内容审核")
    work_time_start: Optional[str] = Field(None, description="工作时间开始")
    work_time_end: Optional[str] = Field(None, description="工作时间结束")
    timezone: Optional[str] = Field(None, description="时区")
    custom_config: Optional[Dict[str, Any]] = Field(None, description="自定义配置")


# 权限相关模型
class GroupPermission(BaseModel):
    """群组权限"""
    user_id: str
    group_id: int
    permissions: List[str]
    granted_by: str
    granted_at: datetime
    expires_at: Optional[datetime]


class GroupInvitation(BaseModel):
    """群组邀请"""
    group_id: int
    inviter_id: str
    invitee_id: Optional[str]
    invitation_code: str
    message: Optional[str]
    expires_at: datetime
    max_uses: int = 1
    used_count: int = 0
    is_active: bool = True


# 群组导入导出
class GroupExportRequest(BaseModel):
    """群组导出请求"""
    group_ids: Optional[List[int]] = Field(None, description="聊天配置ID列表")
    export_format: Literal["json", "csv", "excel"] = Field("json", description="导出格式")
    include_members: bool = Field(True, description="是否包含成员")
    include_rules: bool = Field(True, description="是否包含规则")
    include_strategies: bool = Field(True, description="是否包含策略")
    include_stats: bool = Field(False, description="是否包含统计数据")


class GroupImportRequest(BaseModel):
    """群组导入请求"""
    file_content: str = Field(..., description="文件内容")
    file_format: Literal["json", "csv", "excel"] = Field("json", description="文件格式")
    merge_strategy: Literal["replace", "merge", "skip"] = Field("merge", description="合并策略")
    import_members: bool = Field(True, description="是否导入成员")
    import_rules: bool = Field(True, description="是否导入规则")
    import_strategies: bool = Field(True, description="是否导入策略")