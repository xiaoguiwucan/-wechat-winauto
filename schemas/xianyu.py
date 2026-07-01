"""
闲鱼系统配置相关 Schema 定义
"""
from typing import Optional, List
from datetime import datetime

from pydantic import BaseModel, Field


class XianyuSystemConfigBase(BaseModel):
    """闲鱼系统配置基础模型"""

    enable_tools_calling: bool = Field(
        default=False, description="启用工具调用功能"
    )
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null/None 表示全选"
    )
    manual_takeover_command: str = Field(
        default="", description="人工接管命令，发送此命令可切换自动回复状态"
    )
    manual_takeover_close_message: str = Field(
        default="人工已接管，机器人自动回复关闭！", description="自动回复关闭的提示信息"
    )
    manual_takeover_open_message: str = Field(
        default="机器人自动回复继续为您服务！", description="自动回复开启的提示信息"
    )
    save_images: bool = Field(default=False, description="是否保存图片")
    save_files: bool = Field(default=False, description="是否保存文件")
    image_save_path: str = Field(
        default="./uploads/images", description="图片保存路径"
    )
    file_save_path: str = Field(
        default="./uploads/files", description="文件保存路径"
    )
    api_call_min_interval: float = Field(
        default=3.0, description="消息发送最低间隔（秒），两次发送之间的最小时间间隔"
    )
    api_call_delay_range_min: float = Field(
        default=1.0,
        description="消息发送延时范围最小值（秒），当间隔不足时的最小额外延时",
    )
    api_call_delay_range_max: float = Field(
        default=5.0,
        description="消息发送延时范围最大值（秒），当间隔不足时的最大额外延时",
    )


class XianyuSystemConfigUpdate(BaseModel):
    """更新闲鱼系统配置"""

    enable_tools_calling: Optional[bool] = Field(
        default=None, description="启用工具调用功能"
    )
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null 表示全选"
    )
    manual_takeover_command: Optional[str] = Field(
        default=None, description="人工接管命令，发送此命令可切换自动回复状态"
    )
    manual_takeover_close_message: Optional[str] = Field(
        default=None, description="自动回复关闭的提示信息"
    )
    manual_takeover_open_message: Optional[str] = Field(
        default=None, description="自动回复开启的提示信息"
    )
    save_images: Optional[bool] = Field(
        default=None, description="是否保存图片"
    )
    save_files: Optional[bool] = Field(
        default=None, description="是否保存文件"
    )
    image_save_path: Optional[str] = Field(
        default=None, description="图片保存路径"
    )
    file_save_path: Optional[str] = Field(
        default=None, description="文件保存路径"
    )
    api_call_min_interval: Optional[float] = Field(
        default=None, description="消息发送最低间隔（秒），两次发送之间的最小时间间隔"
    )
    api_call_delay_range_min: Optional[float] = Field(
        default=None,
        description="消息发送延时范围最小值（秒），当间隔不足时的最小额外延时",
    )
    api_call_delay_range_max: Optional[float] = Field(
        default=None,
        description="消息发送延时范围最大值（秒），当间隔不足时的最大额外延时",
    )


class XianyuSystemConfigInDB(XianyuSystemConfigBase):
    """数据库中的闲鱼系统配置（通过统一配置系统间接存储）"""

    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CreateItemChatConfigFromItemRequest(BaseModel):
    """按单个宝贝创建宝贝聊天配置的请求体"""

    config_id: int = Field(..., description="闲鱼配置ID")
    item_id: str = Field(..., min_length=1, description="宝贝ID")

