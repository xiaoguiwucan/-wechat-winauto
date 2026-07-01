"""
Assistant FAQ model used by admin assistant only.
"""
from sqlalchemy import Column, String, Text, Boolean, Integer, Enum as SQLEnum, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON

from .base import BaseModel


class AssistantFAQ(BaseModel):
    """Assistant-only FAQ table, isolated from customer FAQ."""

    __tablename__ = "assistant_faqs"
    __table_args__ = (
        UniqueConstraint("source", "question", name="uq_assistant_faq_source_question"),
    )

    source = Column(String(64), nullable=False, index=True, comment="来源标识")
    source_doc = Column(String(255), nullable=True, comment="来源文档路径")
    question = Column(Text, nullable=False, comment="问题")
    answer = Column(Text, nullable=False, comment="答案")
    category = Column(String(50), nullable=True, index=True, comment="分类")
    keywords = Column(JSON, nullable=True, comment="关键词列表")
    priority = Column(Boolean, default=False, comment="是否优先匹配")
    status = Column(
        SQLEnum("active", "inactive", name="assistant_faq_status"),
        default="active",
        nullable=False,
        comment="状态",
    )
    hit_count = Column(Integer, default=0, comment="命中次数")
    groups = Column(JSON, nullable=True, comment="适用群组列表")

    def __repr__(self) -> str:
        return f"<AssistantFAQ(id={self.id}, source={self.source}, status={self.status})>"
