"""
顺序滴灌式定时群发 —— Pydantic 模型
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class DripTimeWindow(BaseModel):
    """允许发送时段"""
    start: str = Field(..., description="开始时间 HH:mm")
    end: str = Field(..., description="结束时间 HH:mm")


class DripMessageItem(BaseModel):
    """单条消息（文本内容或图片/文件路径）"""
    type: Literal["text", "image", "file"] = Field(default="text", description="消息类型")
    content: str = Field(..., description="文本内容或图片/文件路径")


class DripMessageGroup(BaseModel):
    """一组消息，最多 3 条"""
    messages: List[DripMessageItem] = Field(..., description="该组消息，1-3 条")

    @field_validator("messages")
    @classmethod
    def validate_count(cls, v):
        if not v or len(v) < 1:
            raise ValueError("每组至少 1 条消息")
        if len(v) > 3:
            raise ValueError("每组最多 3 条消息")
        return v


class DripContactItem(BaseModel):
    """联系人条目"""
    identifier: str = Field(..., description="发送目标（个人微信昵称/备注；企微 userId）")
    display_name: Optional[str] = Field(default=None, description="展示名")


DayMode = Literal["daily", "weekdays", "month_days", "dates"]


class DripBroadcastConfigBase(BaseModel):
    """群发配置公共字段"""
    name: str = Field(..., max_length=100, description="配置名称")
    description: Optional[str] = Field(default=None, description="配置描述")
    channel: Literal["personal", "wecom"] = Field(default="personal", description="通道")
    wechat_config_id: Optional[int] = Field(default=None, description="微信配置ID")

    interval_min_minutes: int = Field(..., ge=1, le=1440, description="最小间隔（分钟）")
    interval_max_minutes: int = Field(..., ge=1, le=1440, description="最大间隔（分钟）")

    time_windows: List[DripTimeWindow] = Field(default=[], description="允许发送时段，空表示不限")

    day_mode: DayMode = Field(default="daily", description="发送日模式")
    weekdays: List[int] = Field(default=[], description="每周发送星期 [0-6]，0=周一")
    month_days: List[int] = Field(default=[], description="每月发送日期 [1-31]")
    dates: List[str] = Field(default=[], description="指定发送日期 [YYYY-MM-DD]")

    message_groups: List[DripMessageGroup] = Field(..., description="多组消息，至少 1 组")
    tag_on_success: Optional[str] = Field(default=None, description="发送成功后设置的标签名")

    contacts: List[DripContactItem] = Field(default=[], description="联系人列表")

    @field_validator(
        "time_windows", "weekdays", "month_days", "dates", "contacts", mode="before"
    )
    @classmethod
    def normalize_lists(cls, v):
        return v if v is not None else []

    @model_validator(mode="after")
    def validate_fields(self):
        if self.interval_max_minutes < self.interval_min_minutes:
            raise ValueError("最大间隔不能小于最小间隔")
        if not self.message_groups:
            raise ValueError("至少需要 1 组消息")
        if self.day_mode == "weekdays" and not self.weekdays:
            raise ValueError("weekdays 模式需要提供 weekdays")
        if self.day_mode == "month_days" and not self.month_days:
            raise ValueError("month_days 模式需要提供 month_days")
        if self.day_mode == "dates" and not self.dates:
            raise ValueError("dates 模式需要提供 dates")
        if self.channel == "wecom" and not self.wechat_config_id:
            raise ValueError("企业微信通道需要提供 wechat_config_id")
        return self


class DripBroadcastConfigCreate(DripBroadcastConfigBase):
    """创建群发配置"""
    pass


class DripBroadcastConfigUpdate(DripBroadcastConfigBase):
    """更新群发配置"""
    pass


class DripBroadcastConfigInDB(BaseModel):
    """群发配置（含运行态）响应"""
    id: int
    name: str
    description: Optional[str] = None
    channel: str
    wechat_config_id: Optional[int] = None
    interval_min_seconds: int
    interval_max_seconds: int
    time_windows: Optional[List[DripTimeWindow]] = None
    day_mode: str
    weekdays: Optional[List[int]] = None
    month_days: Optional[List[int]] = None
    dates: Optional[List[str]] = None
    message_groups: Optional[list] = None
    tag_on_success: Optional[str] = None
    contacts_source: Optional[list] = None
    status: str
    stop_requested: bool = False
    current_round: int = 0
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    total_contacts: int = 0
    sent_count: int = 0
    failed_count: int = 0

    class Config:
        from_attributes = True


class DripContactProgress(BaseModel):
    """逐联系人进度"""
    total: int = 0
    sent: int = 0
    failed: int = 0
    pending: int = 0
    current_identifier: Optional[str] = None


class DripBroadcastTaskStatus(BaseModel):
    """群发任务状态"""
    config_id: int
    status: Literal["idle", "running", "waiting", "stopped", "completed"] = "idle"
    channel: str = "personal"
    current_round: int = 0
    progress: DripContactProgress = Field(default_factory=DripContactProgress)
    time_windows: List[DripTimeWindow] = Field(default=[])
    in_time_window: bool = True
    next_window_hint: Optional[str] = None
    is_send_day: bool = True
    tag_supported: bool = True
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class DripContactRecord(BaseModel):
    """逐联系人记录（审计）"""
    id: int
    round_number: int
    sequence: int
    identifier: str
    display_name: Optional[str] = None
    status: str
    message_group_index: Optional[int] = None
    messages_sent: int = 0
    tag_set: bool = False
    tag_error: Optional[str] = None
    sent_at: Optional[str] = None
    error: Optional[str] = None
    attempt_count: int = 0

    class Config:
        from_attributes = True


class DripBroadcastStartRequest(BaseModel):
    """启动/停止/下一轮请求"""
    config_id: int = Field(..., description="配置ID")


class DripBroadcastExcelImportResult(BaseModel):
    """Excel 导入结果"""
    total_rows: int = 0
    valid_rows: int = 0
    contacts: List[DripContactItem] = Field(default=[])
    errors: List[str] = Field(default=[])
    warnings: List[str] = Field(default=[])
