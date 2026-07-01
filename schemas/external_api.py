"""
外部API配置相关的Pydantic模型
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime


class ScheduleConfigBase(BaseModel):
    """定时配置基础模型"""
    time_range: str = Field(..., description="时间段，格式: HH:MM-HH:MM，如 09:00-18:00")
    interval_minutes: int = Field(..., ge=1, description="时间间隔（分钟）")


class DailyScheduleConfig(ScheduleConfigBase):
    """每天定时配置"""
    pass


class WeeklyScheduleConfig(ScheduleConfigBase):
    """每周定时配置"""
    weekdays: List[int] = Field(..., description="周几列表（1-7，1=周一，7=周日）", min_items=1, max_items=7)


class SpecificDateScheduleConfig(ScheduleConfigBase):
    """指定日期定时配置"""
    specific_date: str = Field(..., description="指定日期，格式: YYYY-MM-DD")


class ExternalApiConfigCreate(BaseModel):
    """创建外部API配置请求模型"""
    name: str = Field(..., description="配置名称", min_length=1, max_length=100)
    api_url: str = Field(..., description="API请求URL", min_length=1, max_length=500)
    merchant_id: str = Field(..., description="商家ID", min_length=1, max_length=50)
    secret_key: str = Field(..., description="密钥", min_length=1, max_length=200)
    set_status_url: Optional[str] = Field(None, description="设置消息状态的API URL", max_length=500)
    schedule_type: str = Field(..., description="定时类型: daily/weekly/specific_date")
    schedule_config: Dict[str, Any] = Field(..., description="定时配置")
    enabled: bool = Field(default=True, description="是否启用")


class ExternalApiConfigUpdate(BaseModel):
    """更新外部API配置请求模型"""
    name: Optional[str] = Field(None, description="配置名称", min_length=1, max_length=100)
    api_url: Optional[str] = Field(None, description="API请求URL", min_length=1, max_length=500)
    merchant_id: Optional[str] = Field(None, description="商家ID", min_length=1, max_length=50)
    secret_key: Optional[str] = Field(None, description="密钥", min_length=1, max_length=200)
    set_status_url: Optional[str] = Field(None, description="设置消息状态的API URL", max_length=500)
    schedule_type: Optional[str] = Field(None, description="定时类型: daily/weekly/specific_date")
    schedule_config: Optional[Dict[str, Any]] = Field(None, description="定时配置")
    enabled: Optional[bool] = Field(None, description="是否启用")
    status: Optional[str] = Field(None, description="状态: active/inactive")


class ExternalApiConfigResponse(BaseModel):
    """外部API配置响应模型"""
    id: int
    name: str
    api_url: str
    merchant_id: str
    set_status_url: Optional[str]
    schedule_type: str
    schedule_config: Dict[str, Any]
    enabled: bool
    status: str
    next_run: Optional[datetime]
    last_run: Optional[datetime]
    run_count: int
    success_count: int
    failure_count: int
    last_error: Optional[str]
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class TestApiRequest(BaseModel):
    """测试API请求模型"""
    api_url: Optional[str] = Field(None, description="API URL（可选，不提供则使用配置中的URL）")
    merchant_id: Optional[str] = Field(None, description="商家ID（可选，不提供则使用配置中的ID）")
    secret_key: Optional[str] = Field(None, description="密钥（可选，不提供则使用配置中的密钥）")


class TestApiResponse(BaseModel):
    """测试API响应模型"""
    success: bool
    message: str
    data: Optional[List[Dict[str, Any]]] = None
    error: Optional[str] = None

