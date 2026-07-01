"""
商品数据模型 - 添加自动FTS5同步
"""
from sqlalchemy import Column, String, Text, Numeric, Integer, Enum as SQLEnum, Float, event
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class Product(BaseModel):
    """商品模型"""
    __tablename__ = "products"
    
    name = Column(String(200), nullable=False, comment="商品名称")
    description = Column(Text, nullable=True, comment="商品描述")
    category = Column(String(50), nullable=True, index=True, comment="商品分类")
    brand = Column(String(100), nullable=True, index=True, comment="品牌")
    model = Column(String(100), nullable=True, comment="型号")
    price = Column(Numeric(10, 2), nullable=True, comment="商品价格")
    original_price = Column(Numeric(10, 2), nullable=True, comment="原价")
    price_type = Column(String(20), default="fixed", comment="价格类型")
    unit = Column(String(20), default="件", comment="计量单位")
    sku = Column(String(100), nullable=True, unique=True, index=True, comment="SKU编码")
    barcode = Column(String(100), nullable=True, unique=True, index=True, comment="条形码")
    stock_quantity = Column(Integer, default=0, comment="库存数量")
    min_order_quantity = Column(Integer, default=1, comment="最小起订量")
    tags = Column(JSON, nullable=True, comment="标签列表")
    images = Column(JSON, nullable=True, comment="图片URL列表")
    specifications = Column(JSON, nullable=True, comment="商品规格")
    weight = Column(Float, nullable=True, comment="重量(kg)")
    dimensions = Column(JSON, nullable=True, comment="尺寸(长宽高)")
    status = Column(
        SQLEnum("active", "inactive", "sold_out", name="product_status"), 
        default="active", 
        nullable=False, 
        comment="商品状态"
    )
    sales_count = Column(Integer, default=0, comment="销售数量")
    view_count = Column(Integer, default=0, comment="查看次数")
    favorite_count = Column(Integer, default=0, comment="收藏次数")
    rating = Column(Numeric(3, 2), default=0, comment="评分")
    review_count = Column(Integer, default=0, comment="评价数量")
    
    def __repr__(self) -> str:
        return f"<Product(id={self.id}, name={self.name}, price={self.price})>"


# SQLAlchemy事件监听器
@event.listens_for(Product, 'after_insert')
@event.listens_for(Product, 'after_update') 
@event.listens_for(Product, 'after_delete')
def sync_product_to_fts5(mapper, connection, target):
    """产品变更后自动同步到FTS5"""
    import logging
    try:
        from services.fts5_sync_service import FTS5SyncService
        # 使用后台任务异步同步，避免阻塞主线程
        logging.info(f"同步产品到FTS5: {target.id}")
        FTS5SyncService.schedule_product_sync(target.id if hasattr(target, 'id') else None)
    except ImportError:
        # FTS5服务不可用时跳过
        pass
    except Exception as e:
        # 记录错误但不影响主要操作
        logging.error(f"FTS5同步失败: {e}")


class ProductCategory(BaseModel):
    """商品分类模型"""
    __tablename__ = "product_categories"
    
    name = Column(String(50), unique=True, nullable=False, index=True, comment="分类名称")
    description = Column(Text, nullable=True, comment="分类描述")
    parent_id = Column(Integer, nullable=True, comment="父分类ID")
    sort_order = Column(Integer, default=0, comment="排序顺序")
    status = Column(
        SQLEnum("active", "inactive", name="category_status"), 
        default="active", 
        nullable=False, 
        comment="状态"
    )
    
    def __repr__(self) -> str:
        return f"<ProductCategory(id={self.id}, name={self.name})>"