"""
定时发送相关的Pydantic模型
"""
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, List
from datetime import datetime

from utils.broadcast_schedule_time import parse_broadcast_schedule_time


class BroadcastMessageQueueBase(BaseModel):
    """消息队列基础模型"""
    schedule_id: int = Field(..., description="定时配置ID")
    broadcast_config_id: int = Field(..., description="群发配置ID")
    message_type: str = Field(..., description="消息类型: text, image")
    message_content: str = Field(..., description="消息内容")
    target_groups: List[str] = Field(..., description="目标群组列表")
    scheduled_time: datetime = Field(..., description="计划发送时间")
    priority: Optional[int] = Field(0, description="优先级")


class BroadcastMessageQueueResponse(BroadcastMessageQueueBase):
    """消息队列响应模型"""
    id: int
    status: str
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    result: Optional[dict]
    error_message: Optional[str]
    retry_count: int
    max_retries: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class BroadcastMessageQueueList(BaseModel):
    """消息队列列表响应"""
    queue_items: List[BroadcastMessageQueueResponse]
    total: int


class QueueProcessRequest(BaseModel):
    """处理队列项请求"""
    queue_item_id: int = Field(..., description="队列项ID")


class ScheduleValidationRequest(BaseModel):
    """定时配置验证请求"""
    schedule_type: str = Field(..., description="定时类型: daily, weekly")
    send_time: str = Field(..., description="发送时间 HH:mm")
    weekdays: Optional[List[int]] = Field(None, description="每周发送的日期 [0-6]")
    
    class Config:
        json_schema_extra = {
            "example": {
                "schedule_type": "weekly",
                "send_time": "09:00",
                "weekdays": [1, 3, 5]
            }
        }


class SendNowRequest(BaseModel):
    """立即发送请求"""
    message_type: Optional[str] = Field(None, description="消息类型: text, image (可选，不传则使用配置中的)")
    message_content: Optional[str] = Field(None, description="消息内容 (可选，不传则使用配置中的)")
    
    class Config:
        json_schema_extra = {
            "example": {
                "message_type": "text",
                "message_content": "这是一条自定义的广播消息"
            }
        }


class BroadcastConfigBatchDelete(BaseModel):
    """批量删除群发配置请求"""
    config_ids: List[int] = Field(..., min_length=1, description="要删除的配置ID列表")


class BroadcastOffsetDayMessage(BaseModel):
    """按天偏移的单独一条消息（与 day_offsets 中某一值对应）"""
    day_offset: int = Field(..., ge=1, description="第 N 天（含起始日=1，第3天=起始日后第2个自然日）")
    message_type: str = Field(..., description="消息类型")
    message_content: str = Field(..., max_length=5000, description="消息内容")


class BroadcastOffsetBatchCreate(BaseModel):
    """
    起始日 + 多个「第 N 天」偏移，展开为多条 schedule_type=once 的配置，共用 batch_plan_id。
    第1天 = base_date，第3天 = base_date + 2 日，以此类推。
    """
    name: str = Field(..., max_length=100, description="计划名称（子配置名称会带「第N天」后缀）")
    description: Optional[str] = Field(None, max_length=500, description="描述")
    group_names: List[str] = Field(..., description="目标群组/私聊名称列表")
    config_id: int = Field(..., description="微信配置ID")
    base_date: str = Field(..., description="起始日期 YYYY-MM-DD")
    day_offsets: List[int] = Field(..., min_length=1, description="发送日：第几天（从1计，含起始日）")
    schedule_time: str = Field(
        ...,
        description="点模式 HH:mm；时段模式 HH:mm|HH:mm|间隔秒（与群发配置相同）",
    )
    message_type: str = Field(..., description="统一消息类型（per_day_messages 为空时使用）")
    message_content: str = Field(..., max_length=5000, description="统一消息内容")
    per_day_messages: Optional[List[BroadcastOffsetDayMessage]] = Field(
        None,
        description="若提供则每天一条，且必须覆盖 day_offsets 中每个偏移",
    )
    status: str = Field(default="active", description="状态")
    enabled: bool = Field(default=True, description="是否启用")
    retry_count: int = Field(default=3, ge=1, le=10)
    retry_interval: int = Field(default=300, ge=60, le=3600)
    priority: int = Field(default=0, ge=0, le=100)

    @field_validator("day_offsets")
    @classmethod
    def validate_offsets(cls, v: List[int]) -> List[int]:
        if not v:
            raise ValueError("day_offsets 至少包含一个发送日")
        if any(not isinstance(x, int) or x < 1 for x in v):
            raise ValueError("day_offsets 须为正整数")
        if len(set(v)) != len(v):
            raise ValueError("day_offsets 不可重复")
        return v

    @field_validator("schedule_time")
    @classmethod
    def validate_schedule_time(cls, v: str) -> str:
        parse_broadcast_schedule_time(v)
        return v.strip()

    @model_validator(mode="after")
    def validate_per_day(self) -> "BroadcastOffsetBatchCreate":
        if self.per_day_messages is None:
            return self
        pmap = {m.day_offset: m for m in self.per_day_messages}
        if len(pmap) != len(self.per_day_messages):
            raise ValueError("per_day_messages 中存在重复的 day_offset")
        need = set(self.day_offsets)
        if set(pmap.keys()) != need:
            raise ValueError("per_day_messages 必须恰好覆盖 day_offsets 中的每一天")
        return self


class BroadcastOffsetBatchCreatedItem(BaseModel):
    day_offset: int
    config_id: int
    start_date: str


class BroadcastOffsetBatchCreateResult(BaseModel):
    batch_plan_id: str
    items: List[BroadcastOffsetBatchCreatedItem]


class BroadcastBatchPlanUpdate(BaseModel):
    """按 batch_plan_id 批量更新子配置（人群、时刻、启停、日期平移）"""
    group_names: Optional[List[str]] = None
    schedule_time: Optional[str] = Field(
        None,
        description="点模式或时段模式字符串，同 BroadcastConfig.schedule_time",
    )
    enabled: Optional[bool] = None
    date_shift_days: Optional[int] = Field(
        None,
        description="将每条配置的 start_date 与 next_run 按日历平移的天数（可负）",
    )

    @field_validator("schedule_time")
    @classmethod
    def validate_schedule_time_optional(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        parse_broadcast_schedule_time(v)
        return v.strip()
