"""
关键词数据模型
"""
from sqlalchemy import Column, String, Text, Integer, Boolean, DateTime, Enum as SQLEnum
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.sql import func
from .base import BaseModel


class Keyword(BaseModel):
    """关键词模型"""
    __tablename__ = "keywords"
    
    keyword = Column(String(100), nullable=False, index=True, comment="关键词")
    match_type = Column(
        SQLEnum("exact", "contains", "starts_with", "ends_with", "regex", name="match_type"), 
        default="contains", 
        nullable=False, 
        comment="匹配类型"
    )
    reply_type = Column(
        Text,
        default="text", 
        nullable=False, 
        comment="回复类型"
    )
    reply_content = Column(Text, nullable=False, comment="回复内容")
    priority = Column(Integer, default=0, comment="优先级(数字越大优先级越高)")
    is_case_sensitive = Column(Boolean, default=False, comment="是否区分大小写")
    enabled = Column(Boolean, default=True, comment="是否启用")
    groups = Column(JSON, nullable=True, comment="适用群组列表")
    tags = Column(JSON, nullable=True, comment="标签列表")
    status = Column(
        SQLEnum("active", "inactive", name="keyword_status"), 
        default="active", 
        nullable=False, 
        comment="状态"
    )
    hit_count = Column(Integer, default=0, comment="命中次数")
    last_hit_time = Column(DateTime(timezone=True), nullable=True, comment="最后命中时间")
    
    def __repr__(self) -> str:
        return f"<Keyword(id={self.id}, keyword={self.keyword}, priority={self.priority})>"