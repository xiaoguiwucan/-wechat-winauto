"""
商品相关数据模式
"""
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, validator
from decimal import Decimal
from enum import Enum
from datetime import datetime


class ProductStatus(str, Enum):
    """商品状态"""
    ACTIVE = "active"        # 正常销售
    INACTIVE = "inactive"    # 下架
    OUT_OF_STOCK = "out_of_stock"  # 缺货
    DISCONTINUED = "discontinued"   # 停产


class PriceType(str, Enum):
    """价格类型"""
    FIXED = "fixed"          # 固定价格
    RANGE = "range"          # 价格区间
    NEGOTIABLE = "negotiable"  # 面议


class ProductBase(BaseModel):
    """商品基础信息"""
    name: str = Field(..., min_length=1, max_length=200, description="商品名称")
    description: Optional[str] = Field(None, max_length=2000, description="商品描述")
    category: Optional[str] = Field(None, max_length=100, description="商品分类")
    brand: Optional[str] = Field(None, max_length=100, description="品牌")
    model: Optional[str] = Field(None, max_length=100, description="型号")
    price: Decimal = Field(..., ge=0, description="价格")
    original_price: Optional[Decimal] = Field(None, ge=0, description="原价")
    price_type: PriceType = Field(default=PriceType.FIXED, description="价格类型")
    unit: Optional[str] = Field("件", max_length=20, description="计量单位")
    stock_quantity: int = Field(default=0, ge=0, description="库存数量")
    min_order_quantity: int = Field(default=1, ge=1, description="最小起订量")
    tags: Optional[List[str]] = Field(default=[], description="标签列表")
    specifications: Optional[Dict[str, Any]] = Field(default={}, description="规格参数")
    images: Optional[List[str]] = Field(default=[], description="商品图片URL列表")
    weight: Optional[float] = Field(None, ge=0, description="重量(kg)")
    dimensions: Optional[Dict[str, float]] = Field(None, description="尺寸(长宽高)")
    sku: Optional[str] = Field(None, max_length=100, description="SKU编码")
    barcode: Optional[str] = Field(None, max_length=50, description="条形码")


class ProductCreate(ProductBase):
    """创建商品"""
    pass


class ProductUpdate(BaseModel):
    """更新商品"""
    name: Optional[str] = Field(None, min_length=1, max_length=200, description="商品名称")
    description: Optional[str] = Field(None, max_length=2000, description="商品描述")
    category: Optional[str] = Field(None, max_length=100, description="商品分类")
    brand: Optional[str] = Field(None, max_length=100, description="品牌")
    model: Optional[str] = Field(None, max_length=100, description="型号")
    price: Optional[Decimal] = Field(None, ge=0, description="价格")
    original_price: Optional[Decimal] = Field(None, ge=0, description="原价")
    price_type: Optional[PriceType] = Field(None, description="价格类型")
    unit: Optional[str] = Field(None, max_length=20, description="计量单位")
    stock_quantity: Optional[int] = Field(None, ge=0, description="库存数量")
    min_order_quantity: Optional[int] = Field(None, ge=1, description="最小起订量")
    tags: Optional[List[str]] = Field(None, description="标签列表")
    specifications: Optional[Dict[str, Any]] = Field(None, description="规格参数")
    images: Optional[List[str]] = Field(None, description="商品图片URL列表")
    weight: Optional[float] = Field(None, ge=0, description="重量(kg)")
    dimensions: Optional[Dict[str, float]] = Field(None, description="尺寸(长宽高)")
    sku: Optional[str] = Field(None, max_length=100, description="SKU编码")
    barcode: Optional[str] = Field(None, max_length=50, description="条形码")
    status: Optional[ProductStatus] = Field(None, description="商品状态")


class ProductInDB(ProductBase):
    """数据库中的商品信息"""
    id: int
    status: ProductStatus = Field(..., description="商品状态")
    view_count: int = Field(default=0, description="查看次数")
    sales_count: int = Field(default=0, description="销售次数")
    favorite_count: int = Field(default=0, description="收藏次数")
    rating: Optional[float] = Field(None, ge=0, le=5, description="评分")
    review_count: int = Field(default=0, description="评价数量")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class ProductSearchRequest(BaseModel):
    """商品搜索请求"""
    query: Optional[str] = Field(None, description="搜索关键词")
    category: Optional[str] = Field(None, description="分类过滤")
    brand: Optional[str] = Field(None, description="品牌过滤")
    min_price: Optional[Decimal] = Field(None, ge=0, description="最低价格")
    max_price: Optional[Decimal] = Field(None, ge=0, description="最高价格")
    tags: Optional[List[str]] = Field(None, description="标签过滤")
    status: Optional[ProductStatus] = Field(None, description="状态过滤")
    in_stock_only: bool = Field(default=False, description="仅显示有库存商品")
    sort_by: str = Field(default="created_at", description="排序字段")
    sort_order: str = Field(default="desc", description="排序方向")
    limit: int = Field(default=20, ge=1, le=100, description="返回结果数量")


class ProductSearchResponse(BaseModel):
    """商品搜索响应"""
    query: Optional[str] = Field(None, description="搜索查询")
    products: List[ProductInDB] = Field(..., description="商品列表")
    total_count: int = Field(..., description="总结果数")
    categories: List[str] = Field(default=[], description="相关分类")
    brands: List[str] = Field(default=[], description="相关品牌")
    price_range: Dict[str, float] = Field(default={}, description="价格范围")


class ProductRecommendRequest(BaseModel):
    """商品推荐请求"""
    product_id: Optional[int] = Field(None, description="基于商品ID推荐")
    user_preferences: Optional[Dict[str, Any]] = Field(None, description="用户偏好")
    categories: Optional[List[str]] = Field(None, description="偏好分类")
    price_range: Optional[Dict[str, float]] = Field(None, description="价格范围")
    exclude_ids: Optional[List[int]] = Field(default=[], description="排除的商品ID")
    limit: int = Field(default=10, ge=1, le=50, description="推荐数量")
    strategy: str = Field(default="similar", description="推荐策略")


class ProductRecommendResponse(BaseModel):
    """商品推荐响应"""
    recommendations: List[ProductInDB] = Field(..., description="推荐商品")
    strategy: str = Field(..., description="推荐策略")
    confidence: float = Field(..., ge=0, le=1, description="推荐置信度")


class ProductCategoryBase(BaseModel):
    """商品分类基础信息"""
    name: str = Field(..., min_length=1, max_length=100, description="分类名称")
    parent_id: Optional[int] = Field(None, description="父分类ID")
    description: Optional[str] = Field(None, max_length=500, description="分类描述")
    sort_order: int = Field(default=0, description="排序顺序")
    is_featured: bool = Field(default=False, description="是否推荐")


class ProductCategoryCreate(ProductCategoryBase):
    """创建商品分类"""
    pass


class ProductCategoryUpdate(BaseModel):
    """更新商品分类"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="分类名称")
    parent_id: Optional[int] = Field(None, description="父分类ID")
    description: Optional[str] = Field(None, max_length=500, description="分类描述")
    sort_order: Optional[int] = Field(None, description="排序顺序")
    is_featured: Optional[bool] = Field(None, description="是否推荐")
    status: Optional[str] = Field(None, description="状态")


class ProductCategoryInDB(ProductCategoryBase):
    """数据库中的商品分类信息"""
    id: int
    status: str = Field(..., description="状态")
    product_count: int = Field(default=0, description="商品数量")
    level: int = Field(default=1, description="分类层级")
    path: str = Field(..., description="分类路径")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class ProductInventoryUpdate(BaseModel):
    """库存更新"""
    stock_quantity: int = Field(..., ge=0, description="库存数量")
    operation: str = Field(..., description="操作类型: set/add/subtract")
    reason: Optional[str] = Field(None, description="变更原因")


class ProductPriceUpdate(BaseModel):
    """价格更新"""
    price: Decimal = Field(..., ge=0, description="新价格")
    original_price: Optional[Decimal] = Field(None, ge=0, description="原价")
    effective_date: Optional[str] = Field(None, description="生效日期")
    reason: Optional[str] = Field(None, description="调价原因")


class ProductBatchUpdate(BaseModel):
    """批量更新商品"""
    product_ids: List[int] = Field(..., description="商品ID列表")
    updates: ProductUpdate = Field(..., description="更新数据")


class ProductImportRequest(BaseModel):
    """商品导入请求"""
    products: List[ProductCreate] = Field(..., description="商品列表")
    overwrite: bool = Field(default=False, description="是否覆盖同名商品")
    update_inventory: bool = Field(default=True, description="是否更新库存")


class ProductImportResult(BaseModel):
    """商品导入结果"""
    total: int = Field(..., description="总数")
    success: int = Field(..., description="成功数")
    failed: int = Field(..., description="失败数")
    updated: int = Field(default=0, description="更新数")
    errors: List[str] = Field(default=[], description="错误信息")
    imported_ids: List[int] = Field(default=[], description="导入的商品ID")


class ProductStats(BaseModel):
    """商品统计"""
    total_products: int = Field(..., description="商品总数")
    active_products: int = Field(..., description="在售商品数")
    categories_count: int = Field(..., description="分类总数")
    brands_count: int = Field(..., description="品牌总数")
    avg_price: float = Field(..., description="平均价格")
    total_inventory_value: float = Field(..., description="库存总价值")
    low_stock_products: int = Field(..., description="低库存商品数")
    top_categories: List[Dict[str, Any]] = Field(..., description="热门分类")
    top_brands: List[Dict[str, Any]] = Field(..., description="热门品牌")
    price_distribution: Dict[str, int] = Field(..., description="价格分布")


class ProductAnalytics(BaseModel):
    """商品分析"""
    date_range: str = Field(..., description="日期范围")
    view_trends: Dict[str, int] = Field(..., description="浏览趋势")
    sales_trends: Dict[str, int] = Field(..., description="销售趋势")
    popular_products: List[ProductInDB] = Field(..., description="热门商品")
    category_performance: List[Dict[str, Any]] = Field(..., description="分类表现")
    inventory_alerts: List[Dict[str, Any]] = Field(..., description="库存预警")


class ProductFilter(BaseModel):
    """商品过滤器"""
    categories: List[str] = Field(default=[], description="分类列表")
    brands: List[str] = Field(default=[], description="品牌列表")
    price_ranges: List[Dict[str, float]] = Field(default=[], description="价格区间")
    attributes: Dict[str, List[str]] = Field(default={}, description="属性过滤")
    tags: List[str] = Field(default=[], description="标签列表")


class ProductCompareRequest(BaseModel):
    """商品对比请求"""
    product_ids: List[int] = Field(..., min_items=2, max_items=5, description="商品ID列表")
    compare_fields: Optional[List[str]] = Field(None, description="对比字段")


class ProductCompareResponse(BaseModel):
    """商品对比响应"""
    products: List[ProductInDB] = Field(..., description="对比商品")
    comparison_matrix: Dict[str, List[Any]] = Field(..., description="对比矩阵")
    differences: List[str] = Field(..., description="主要差异")
    similarities: List[str] = Field(..., description="相似之处")


class ProductSuggestion(BaseModel):
    """商品建议"""
    name: str = Field(..., description="建议商品名称")
    confidence: float = Field(..., description="置信度")
    source: str = Field(..., description="建议来源")
    category: Optional[str] = Field(None, description="建议分类")
    estimated_price: Optional[float] = Field(None, description="预估价格")
    related_tags: List[str] = Field(default=[], description="相关标签")