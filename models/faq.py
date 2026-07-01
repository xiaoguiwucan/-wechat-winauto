"""
FAQ数据模型 - 添加自动FTS5同步
"""
from sqlalchemy import Column, String, Text, Boolean, Integer, Enum as SQLEnum, event
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class FAQ(BaseModel):
    """FAQ模型"""
    __tablename__ = "faqs"
    
    question = Column(Text, nullable=False, comment="问题")
    answer = Column(Text, nullable=False, comment="答案")
    category = Column(String(50), nullable=True, index=True, comment="分类")
    keywords = Column(JSON, nullable=True, comment="关键词列表")
    priority = Column(Boolean, default=False, comment="是否优先匹配")
    status = Column(
        SQLEnum("active", "inactive", name="faq_status"), 
        default="active", 
        nullable=False, 
        comment="状态"
    )
    hit_count = Column(Integer, default=0, comment="命中次数")
    groups = Column(JSON, nullable=True, comment="适用群组列表")

    def __repr__(self) -> str:
        return f"<FAQ(id={self.id}, category={self.category}, status={self.status})>"


# SQLAlchemy事件监听器
@event.listens_for(FAQ, 'after_insert')
@event.listens_for(FAQ, 'after_update')
@event.listens_for(FAQ, 'after_delete')
def sync_faq_to_fts5(mapper, connection, target):
    """FAQ变更后自动同步到FTS5"""
    import logging
    try:
        from services.fts5_sync_service import FTS5SyncService
        # 使用后台任务异步同步，避免阻塞主线程
        logging.info(f"同步FAQ到FTS5: {target.id}")
        FTS5SyncService.schedule_faq_sync(target.id if hasattr(target, 'id') else None)
    except ImportError:
        # FTS5服务不可用时跳过
        pass
    except Exception as e:
        # 记录错误但不影响主要操作
        logging.error(f"FTS5同步失败: {e}")


class FAQCategory(BaseModel):
    """FAQ分类模型"""
    __tablename__ = "faq_categories"
    
    name = Column(String(50), unique=True, nullable=False, index=True, comment="分类名称")
    description = Column(Text, nullable=True, comment="分类描述")
    sort_order = Column(Integer, default=0, comment="排序顺序")
    status = Column(
        SQLEnum("active", "inactive", name="category_status"), 
        default="active", 
        nullable=False, 
        comment="状态"
    )
    
    def __repr__(self) -> str:
        return f"<FAQCategory(id={self.id}, name={self.name})>"