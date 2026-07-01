"""
多轮对话数据模型
"""
from sqlalchemy import Column, String, Text, Integer, Enum as SQLEnum
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class ConversationConfig(BaseModel):
    """多轮对话配置模型"""
    __tablename__ = "conversation_configs"
    
    name = Column(String(100), nullable=False, comment="对话名称")
    description = Column(Text, nullable=True, comment="对话描述")
    trigger_keywords = Column(JSON, nullable=True, comment="触发关键词")
    steps = Column(JSON, nullable=False, comment="对话步骤配置")
    status = Column(
        SQLEnum("active", "inactive", name="conversation_status"), 
        default="active", 
        nullable=False, 
        comment="状态"
    )
    usage_count = Column(Integer, default=0, comment="使用次数")
    
    def __repr__(self) -> str:
        return f"<ConversationConfig(id={self.id}, name={self.name}, status={self.status})>"
    
    @property
    def default_steps(self) -> list:
        """默认步骤配置"""
        return [
            {
                "id": 1,
                "type": "question",
                "content": "您好，请问有什么可以帮助您的吗？",
                "next_step": 2,
                "timeout": 300
            },
            {
                "id": 2,
                "type": "response",
                "content": "好的，我们的客服将为您处理。",
                "next_step": None,
                "timeout": None
            }
        ]


class ConversationSession(BaseModel):
    """对话会话模型"""
    __tablename__ = "conversation_sessions"
    
    conversation_id = Column(Integer, nullable=False, comment="对话配置ID")
    group_id = Column(String(50), nullable=False, comment="聊天配置ID")
    user_id = Column(String(50), nullable=False, comment="用户ID")
    current_step = Column(Integer, default=1, comment="当前步骤")
    context = Column(JSON, nullable=True, comment="会话上下文")
    status = Column(
        SQLEnum("active", "completed", "timeout", "cancelled", name="session_status"), 
        default="active", 
        nullable=False, 
        comment="会话状态"
    )
    expires_at = Column(String(30), nullable=True, comment="过期时间")
    
    def __repr__(self) -> str:
        return f"<ConversationSession(id={self.id}, conversation_id={self.conversation_id}, status={self.status})>"