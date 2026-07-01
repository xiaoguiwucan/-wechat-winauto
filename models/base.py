"""
数据模型基类
"""
from datetime import datetime, timezone

from sqlalchemy import Column, Integer, DateTime, String
from sqlalchemy.sql import func

from database.base import Base


def utcnow():
    """获取当前 UTC 时间（timezone-aware，全站统一）。"""
    return datetime.now(timezone.utc)


class BaseModel(Base):
    """数据模型基类"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True, comment="主键ID")
    created_at = Column(
        DateTime(timezone=True), 
        default=utcnow,
        comment="创建时间"
    )
    updated_at = Column(
        DateTime(timezone=True), 
        default=utcnow,
        onupdate=utcnow, 
        comment="更新时间"
    )
    
    def to_dict(self) -> dict:
        """转换为字典"""
        result = {}
        for column in self.__table__.columns:
            value = getattr(self, column.name)
            if isinstance(value, datetime):
                value = value.isoformat()
            elif hasattr(value, 'to_dict'):  # Handle nested models
                value = value.to_dict()
            elif isinstance(value, list):  # Handle lists of models
                value = [item.to_dict() if hasattr(item, 'to_dict') else item for item in value]
            result[column.name] = value
        return result
    
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(id={self.id})>"