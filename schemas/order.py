"""
订单相关数据模式
"""
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, validator
from decimal import Decimal
from enum import Enum
from datetime import datetime


class OrderStatus(str, Enum):
    """订单状态枚举"""
    PENDING = "pending"          # 待处理
    CONFIRMED = "confirmed"      # 已确认
    PROCESSING = "processing"    # 处理中
    SHIPPED = "shipped"          # 已发货
    DELIVERED = "delivered"      # 已送达
    COMPLETED = "completed"      # 已完成
    CANCELLED = "cancelled"      # 已取消
    REFUNDED = "refunded"        # 已退款


class PaymentStatus(str, Enum):
    """支付状态枚举"""
    PENDING = "pending"          # 待支付
    PAID = "paid"               # 已支付
    PARTIAL_PAID = "partial_paid"  # 部分支付
    FAILED = "failed"           # 支付失败
    REFUNDED = "refunded"       # 已退款


class PaymentMethod(str, Enum):
    """支付方式枚举"""
    CASH = "cash"               # 现金
    BANK_TRANSFER = "bank_transfer"  # 银行转账
    WECHAT_PAY = "wechat_pay"   # 微信支付
    ALIPAY = "alipay"           # 支付宝
    CREDIT_CARD = "credit_card" # 信用卡
    OTHER = "other"             # 其他


# Customer相关Schema
class CustomerBase(BaseModel):
    """客户基础信息"""
    name: str = Field(..., min_length=1, max_length=100, description="客户姓名")
    phone: Optional[str] = Field(None, max_length=20, description="手机号码")
    email: Optional[str] = Field(None, max_length=100, description="邮箱地址")
    company: Optional[str] = Field(None, max_length=200, description="公司名称")
    title: Optional[str] = Field(None, max_length=100, description="职位")
    address: Optional[str] = Field(None, description="详细地址")
    city: Optional[str] = Field(None, max_length=50, description="城市")
    province: Optional[str] = Field(None, max_length=50, description="省份")
    postal_code: Optional[str] = Field(None, max_length=20, description="邮政编码")
    country: str = Field("中国", max_length=50, description="国家")
    wechat_id: Optional[str] = Field(None, max_length=100, description="微信号")
    qq_id: Optional[str] = Field(None, max_length=50, description="QQ号")
    notes: Optional[str] = Field(None, description="备注")
    tags: Optional[List[str]] = Field(default=[], description="客户标签")
    status: str = Field("active", max_length=20, description="状态")

    @validator('phone')
    def validate_phone(cls, v):
        if v and len(v) < 11:
            raise ValueError('手机号码格式不正确')
        return v

    @validator('email')
    def validate_email(cls, v):
        if v and '@' not in v:
            raise ValueError('邮箱格式不正确')
        return v


class CustomerCreate(CustomerBase):
    """创建客户"""
    pass


class CustomerUpdate(BaseModel):
    """更新客户"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="客户姓名")
    phone: Optional[str] = Field(None, max_length=20, description="手机号码")
    email: Optional[str] = Field(None, max_length=100, description="邮箱地址")
    company: Optional[str] = Field(None, max_length=200, description="公司名称")
    title: Optional[str] = Field(None, max_length=100, description="职位")
    address: Optional[str] = Field(None, description="详细地址")
    city: Optional[str] = Field(None, max_length=50, description="城市")
    province: Optional[str] = Field(None, max_length=50, description="省份")
    postal_code: Optional[str] = Field(None, max_length=20, description="邮政编码")
    country: Optional[str] = Field(None, max_length=50, description="国家")
    wechat_id: Optional[str] = Field(None, max_length=100, description="微信号")
    qq_id: Optional[str] = Field(None, max_length=50, description="QQ号")
    notes: Optional[str] = Field(None, description="备注")
    tags: Optional[List[str]] = Field(None, description="客户标签")
    status: Optional[str] = Field(None, max_length=20, description="状态")

    @validator('phone')
    def validate_phone(cls, v):
        if v and len(v) < 11:
            raise ValueError('手机号码格式不正确')
        return v

    @validator('email')
    def validate_email(cls, v):
        if v and '@' not in v:
            raise ValueError('邮箱格式不正确')
        return v


class CustomerInDB(CustomerBase):
    """数据库中的客户信息"""
    id: int
    total_orders: int = 0
    total_amount: Decimal = Decimal('0.00')
    last_order_date: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CustomerResponse(CustomerInDB):
    """客户响应数据"""
    pass


# OrderItem相关Schema
class OrderItemBase(BaseModel):
    """订单条目基础信息"""
    product_id: Optional[int] = Field(None, description="产品ID")
    product_name: str = Field(..., min_length=1, max_length=200, description="产品名称")
    product_sku: Optional[str] = Field(None, max_length=100, description="产品SKU")
    product_description: Optional[str] = Field(None, description="产品描述")
    specifications: Optional[Dict[str, Any]] = Field(default={}, description="产品规格")
    material: Optional[str] = Field(None, max_length=100, description="材质")
    color: Optional[str] = Field(None, max_length=50, description="颜色")
    size: Optional[str] = Field(None, max_length=50, description="尺寸")
    weight: Optional[Decimal] = Field(None, ge=0, description="重量")
    dimensions: Optional[Dict[str, float]] = Field(None, description="尺寸信息")
    quantity: int = Field(..., ge=1, description="数量")
    unit_price: Decimal = Field(..., ge=0, description="单价")
    total_price: Optional[Decimal] = Field(None, ge=0, description="总价")
    notes: Optional[str] = Field(None, description="条目备注")
    custom_attributes: Optional[Dict[str, Any]] = Field(default={}, description="自定义属性")

    @validator('total_price', always=True)
    def calculate_total_price(cls, v, values):
        if 'quantity' in values and 'unit_price' in values:
            return values['quantity'] * values['unit_price']
        return v


class OrderItemCreate(OrderItemBase):
    """创建订单条目"""
    pass


class OrderItemUpdate(BaseModel):
    """更新订单条目"""
    product_id: Optional[int] = Field(None, description="产品ID")
    product_name: Optional[str] = Field(None, min_length=1, max_length=200, description="产品名称")
    product_sku: Optional[str] = Field(None, max_length=100, description="产品SKU")
    product_description: Optional[str] = Field(None, description="产品描述")
    specifications: Optional[Dict[str, Any]] = Field(None, description="产品规格")
    material: Optional[str] = Field(None, max_length=100, description="材质")
    color: Optional[str] = Field(None, max_length=50, description="颜色")
    size: Optional[str] = Field(None, max_length=50, description="尺寸")
    weight: Optional[Decimal] = Field(None, ge=0, description="重量")
    dimensions: Optional[Dict[str, float]] = Field(None, description="尺寸信息")
    quantity: Optional[int] = Field(None, ge=1, description="数量")
    unit_price: Optional[Decimal] = Field(None, ge=0, description="单价")
    notes: Optional[str] = Field(None, description="条目备注")
    custom_attributes: Optional[Dict[str, Any]] = Field(None, description="自定义属性")


class OrderItemInDB(OrderItemBase):
    """数据库中的订单条目"""
    id: int
    order_id: int
    total_price: Decimal
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class OrderItemResponse(OrderItemInDB):
    """订单条目响应数据"""
    pass


# Order相关Schema
class OrderBase(BaseModel):
    """订单基础信息"""
    customer_id: int = Field(..., description="客户ID")
    status: OrderStatus = Field(OrderStatus.PENDING, description="订单状态")
    payment_status: PaymentStatus = Field(PaymentStatus.PENDING, description="支付状态")
    payment_method: Optional[PaymentMethod] = Field(None, description="支付方式")
    subtotal: Decimal = Field(..., ge=0, description="小计")
    tax_amount: Decimal = Field(Decimal('0'), ge=0, description="税费")
    discount_amount: Decimal = Field(Decimal('0'), ge=0, description="折扣金额")
    shipping_cost: Decimal = Field(Decimal('0'), ge=0, description="运费")
    total_amount: Decimal = Field(..., ge=0, description="总金额")
    paid_amount: Decimal = Field(Decimal('0'), ge=0, description="已支付金额")
    shipping_name: Optional[str] = Field(None, max_length=100, description="收货人姓名")
    shipping_phone: Optional[str] = Field(None, max_length=20, description="收货人电话")
    shipping_address: Optional[str] = Field(None, description="收货地址")
    shipping_city: Optional[str] = Field(None, max_length=50, description="收货城市")
    shipping_province: Optional[str] = Field(None, max_length=50, description="收货省份")
    shipping_postal_code: Optional[str] = Field(None, max_length=20, description="收货邮编")
    expected_delivery_date: Optional[datetime] = Field(None, description="预计送达日期")
    notes: Optional[str] = Field(None, description="订单备注")
    internal_notes: Optional[str] = Field(None, description="内部备注")
    source: str = Field("manual", max_length=50, description="订单来源")
    priority: int = Field(1, ge=1, le=10, description="优先级")
    tags: Optional[List[str]] = Field(default=[], description="订单标签")
    order_items: List[OrderItemCreate] = Field(..., min_items=1, description="订单条目")

    @validator('total_amount')
    def validate_total_amount(cls, v, values):
        if 'subtotal' in values and 'tax_amount' in values and 'discount_amount' in values and 'shipping_cost' in values:
            calculated = values['subtotal'] + values['tax_amount'] + values['shipping_cost'] - values['discount_amount']
            if abs(v - calculated) > Decimal('0.01'):
                raise ValueError('总金额计算不正确')
        return v


class OrderCreate(OrderBase):
    """创建订单"""
    pass


class OrderUpdate(BaseModel):
    """更新订单"""
    status: Optional[OrderStatus] = Field(None, description="订单状态")
    payment_status: Optional[PaymentStatus] = Field(None, description="支付状态")
    payment_method: Optional[PaymentMethod] = Field(None, description="支付方式")
    subtotal: Optional[Decimal] = Field(None, ge=0, description="小计")
    tax_amount: Optional[Decimal] = Field(None, ge=0, description="税费")
    discount_amount: Optional[Decimal] = Field(None, ge=0, description="折扣金额")
    shipping_cost: Optional[Decimal] = Field(None, ge=0, description="运费")
    total_amount: Optional[Decimal] = Field(None, ge=0, description="总金额")
    paid_amount: Optional[Decimal] = Field(None, ge=0, description="已支付金额")
    shipping_name: Optional[str] = Field(None, max_length=100, description="收货人姓名")
    shipping_phone: Optional[str] = Field(None, max_length=20, description="收货人电话")
    shipping_address: Optional[str] = Field(None, description="收货地址")
    shipping_city: Optional[str] = Field(None, max_length=50, description="收货城市")
    shipping_province: Optional[str] = Field(None, max_length=50, description="收货省份")
    shipping_postal_code: Optional[str] = Field(None, max_length=20, description="收货邮编")
    expected_delivery_date: Optional[datetime] = Field(None, description="预计送达日期")
    notes: Optional[str] = Field(None, description="订单备注")
    internal_notes: Optional[str] = Field(None, description="内部备注")
    source: Optional[str] = Field(None, max_length=50, description="订单来源")
    priority: Optional[int] = Field(None, ge=1, le=10, description="优先级")
    tags: Optional[List[str]] = Field(None, description="订单标签")


class OrderInDB(OrderBase):
    """数据库中的订单信息"""
    id: int
    order_number: str
    order_date: datetime
    payment_date: Optional[datetime] = None
    shipped_date: Optional[datetime] = None
    delivered_date: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    order_items: List[OrderItemInDB] = []

    class Config:
        from_attributes = True


class OrderResponse(OrderInDB):
    """订单响应数据"""
    customer: Optional[CustomerResponse] = None


class OrderListResponse(BaseModel):
    """订单列表响应"""
    items: List[OrderResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class CustomerListResponse(BaseModel):
    """客户列表响应"""
    items: List[CustomerResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class OrderLineStatisticsRow(BaseModel):
    """订单行级统计明细（每条 order_item 一行）"""
    order_date: datetime = Field(..., description="订单时间")
    customer_name: Optional[str] = Field(None, description="客户名称")
    source: Optional[str] = Field(None, description="订单来源")
    order_notes: Optional[str] = Field(None, description="订单备注")
    product_name: str = Field(..., description="商品名称")
    quantity: int = Field(..., description="商品数量")
    unit_price: Decimal = Field(..., description="商品单价")
    product_notes: Optional[str] = Field(None, description="商品备注")

    class Config:
        from_attributes = True


class OrderLineStatisticsResponse(BaseModel):
    """订单行级统计汇总与明细"""
    total_quantity: int = Field(0, description="商品总数量")
    total_price: Decimal = Field(Decimal("0"), description="总价格")
    rows: List[OrderLineStatisticsRow] = Field(default_factory=list, description="明细行")


class OrderSearchRequest(BaseModel):
    """订单搜索请求"""
    keyword: Optional[str] = Field(None, description="搜索关键词")
    customer_id: Optional[int] = Field(None, description="客户ID")
    status: Optional[OrderStatus] = Field(None, description="订单状态")
    payment_status: Optional[PaymentStatus] = Field(None, description="支付状态")
    payment_method: Optional[PaymentMethod] = Field(None, description="支付方式")
    start_date: Optional[datetime] = Field(None, description="开始日期")
    end_date: Optional[datetime] = Field(None, description="结束日期")
    min_amount: Optional[Decimal] = Field(None, ge=0, description="最小金额")
    max_amount: Optional[Decimal] = Field(None, ge=0, description="最大金额")
    source: Optional[str] = Field(None, description="订单来源")
    priority: Optional[int] = Field(None, ge=1, le=10, description="优先级")


class CustomerSearchRequest(BaseModel):
    """客户搜索请求"""
    keyword: Optional[str] = Field(None, description="搜索关键词")
    status: Optional[str] = Field(None, description="客户状态")
    city: Optional[str] = Field(None, description="城市")
    province: Optional[str] = Field(None, description="省份")
    company: Optional[str] = Field(None, description="公司名称")
    tags: Optional[List[str]] = Field(None, description="客户标签")
    min_orders: Optional[int] = Field(None, ge=0, description="最小订单数")
    max_orders: Optional[int] = Field(None, ge=0, description="最大订单数")
    min_amount: Optional[Decimal] = Field(None, ge=0, description="最小消费金额")
    max_amount: Optional[Decimal] = Field(None, ge=0, description="最大消费金额")


class OrderStats(BaseModel):
    """订单统计信息"""
    total_orders: int = 0
    total_amount: Decimal = Decimal('0.00')
    pending_orders: int = 0
    completed_orders: int = 0
    cancelled_orders: int = 0
    average_order_value: Decimal = Decimal('0.00')
    orders_by_status: Dict[str, int] = {}
    orders_by_payment_status: Dict[str, int] = {}
    orders_by_month: Dict[str, int] = {}


class CustomerStats(BaseModel):
    """客户统计信息"""
    total_customers: int = 0
    active_customers: int = 0
    new_customers_this_month: int = 0
    average_order_value: Decimal = Decimal('0.00')
    customers_by_city: Dict[str, int] = {}
    customers_by_province: Dict[str, int] = {}
    top_customers: List[CustomerResponse] = []


class PDDOrderImportResult(BaseModel):
    """拼多多订单导入结果"""
    total: int = Field(..., description="总记录数")
    success: int = Field(..., description="成功导入数")
    failed: int = Field(..., description="失败数")
    skipped: int = Field(..., description="跳过数（重复订单号等）")
    errors: List[str] = Field(default=[], description="错误列表")