"""
聊天记录数据模型
"""
from sqlalchemy import Column, String, Text, Float, Enum as SQLEnum, Index
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class ChatRecord(BaseModel):
    """聊天记录模型"""
    __tablename__ = "chat_records"
    
    group_id = Column(String(50), nullable=False, index=True, comment="聊天配置ID")
    user_id = Column(String(50), nullable=True, comment="用户ID")
    username = Column(String(100), nullable=True, comment="用户名")
    question = Column(Text, nullable=False, comment="用户问题")
    answer = Column(Text, nullable=True, comment="系统回复")
    hit_type = Column(
        SQLEnum("local", "fallback", "no_reply", name="hit_type"), 
        nullable=False, 
        comment="命中类型"
    )
    confidence = Column(Float, nullable=True, comment="置信度")
    record_metadata = Column(JSON, nullable=True, comment="元数据")
    
    def __repr__(self) -> str:
        return f"<ChatRecord(id={self.id}, group_id={self.group_id}, hit_type={self.hit_type})>"

    __table_args__ = (
        Index('idx_chat_records_group_date', 'group_id', 'created_at'),
        Index('idx_chat_records_question', 'question'),
        Index('idx_chat_records_hit_type', 'hit_type'),
    )