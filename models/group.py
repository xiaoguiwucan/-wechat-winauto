"""
群组数据模型
"""
from sqlalchemy import Column, String, Text, Integer, Boolean, Enum as SQLEnum, DateTime
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class Group(BaseModel):
    """群组模型"""
    __tablename__ = "groups"
    
    name = Column(String(100), nullable=False, comment="群组/私聊名称")
    description = Column(Text, nullable=True, comment="群组描述")
    wx_group_id = Column(String(100), unique=True, nullable=True, index=True, comment="微信群ID")
    platform_group_id = Column(String(100), unique=True, nullable=True, index=True, comment="平台聊天配置ID")
    
    # 群组类型和分类
    group_type = Column(
        SQLEnum("wechat", "qq", "telegram", "discord", "other", name="group_type"),
        default="wechat", 
        nullable=False, 
        comment="群组类型"
    )
    category = Column(String(50), nullable=True, comment="群组分类")
    tags = Column(JSON, nullable=True, comment="群组标签")
    
    # 成员和状态信息
    member_count = Column(Integer, default=0, comment="群成员数量")
    max_members = Column(Integer, nullable=True, comment="最大成员数")
    owner_id = Column(String(100), nullable=True, comment="群主ID")
    owner_name = Column(String(100), nullable=True, comment="群主名称")
    is_public = Column(Boolean, default=True, nullable=False, comment="是否公开群组")
    status = Column(
        SQLEnum("active", "inactive", "archived", name="group_status"), 
        default="active", 
        nullable=False, 
        comment="群组状态"
    )
    
    # 配置信息
    config = Column(JSON, nullable=True, comment="群组配置")
    stats = Column(JSON, nullable=True, comment="群组统计数据")
    
    # 时间信息
    created_by = Column(String(100), nullable=True, comment="创建者")
    last_active_time = Column(DateTime, nullable=True, comment="最后活跃时间")
    
    def __repr__(self) -> str:
        return f"<Group(id={self.id}, name={self.name}, status={self.status})>"
    
    @property
    def default_config(self) -> dict:
        """默认配置"""
        return {
            "welcome_message": "欢迎加入群聊！",
            "work_time": {
                "start": "09:00",
                "end": "18:00"
            },
            "modules": {
                "faq": True,
                "keywords": True,
                "products": True,
                "conversations": False,
                "llm": True
            },
            "auto_reply": True,
            "fallback_enabled": True,
            "fallback_threshold": 0.8
        }