"""
订单相关数据模型
"""
from sqlalchemy import Column, String, Text, Numeric, Integer, DateTime, Boolean, ForeignKey, JSON, Index
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON
from datetime import datetime
from enum import Enum

from utils.datetime_utc import UtcDateTime, utc_now

from .base import BaseModel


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


class Customer(BaseModel):
    """客户信息表"""
    __tablename__ = "customers"
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="客户姓名")
    phone = Column(String(20), nullable=True, index=True, comment="手机号码")
    email = Column(String(100), nullable=True, index=True, comment="邮箱地址")
    
    # 联系信息
    company = Column(String(200), nullable=True, comment="公司名称")
    title = Column(String(100), nullable=True, comment="职位")
    
    # 地址信息
    address = Column(Text, nullable=True, comment="详细地址")
    city = Column(String(50), nullable=True, comment="城市")
    province = Column(String(50), nullable=True, comment="省份")
    postal_code = Column(String(20), nullable=True, comment="邮政编码")
    country = Column(String(50), default="中国", comment="国家")
    
    # 其他信息
    wechat_id = Column(String(100), nullable=True, comment="微信号")
    qq_id = Column(String(50), nullable=True, comment="QQ号")
    notes = Column(Text, nullable=True, comment="备注")
    tags = Column(SQLiteJSON, nullable=True, comment="客户标签")
    
    # 统计信息
    total_orders = Column(Integer, default=0, comment="总订单数")
    total_amount = Column(Numeric(12, 2), default=0, comment="总消费金额")
    last_order_date = Column(DateTime, nullable=True, comment="最后订单日期")
    
    # 状态
    status = Column(String(20), default="active", comment="状态")
    
    # 关系
    orders = relationship("Order", back_populates="customer")
    
    # 索引
    __table_args__ = (
        Index('idx_customer_phone', 'phone'),
        Index('idx_customer_email', 'email'),
        Index('idx_customer_name', 'name'),
        {"comment": "客户信息表"},
    )
    
    def __repr__(self):
        return f"<Customer(id={self.id}, name={self.name}, phone={self.phone})>"


class Order(BaseModel):
    """订单主表"""
    __tablename__ = "orders"
    
    # 订单基本信息
    order_number = Column(String(50), unique=True, nullable=False, index=True, comment="订单号")
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, comment="客户ID")
    
    # 订单状态
    status = Column(String(20), default=OrderStatus.PENDING, nullable=False, index=True, comment="订单状态")
    payment_status = Column(String(20), default=PaymentStatus.PENDING, nullable=False, comment="支付状态")
    payment_method = Column(String(20), nullable=True, comment="支付方式")
    
    # 金额信息
    subtotal = Column(Numeric(12, 2), nullable=False, comment="小计")
    tax_amount = Column(Numeric(12, 2), default=0, comment="税费")
    discount_amount = Column(Numeric(12, 2), default=0, comment="折扣金额")
    shipping_cost = Column(Numeric(12, 2), default=0, comment="运费")
    total_amount = Column(Numeric(12, 2), nullable=False, comment="总金额")
    paid_amount = Column(Numeric(12, 2), default=0, comment="已支付金额")
    
    # 收货信息
    shipping_name = Column(String(100), nullable=True, comment="收货人姓名")
    shipping_phone = Column(String(20), nullable=True, comment="收货人电话")
    shipping_address = Column(Text, nullable=True, comment="收货地址")
    shipping_city = Column(String(50), nullable=True, comment="收货城市")
    shipping_province = Column(String(50), nullable=True, comment="收货省份")
    shipping_postal_code = Column(String(20), nullable=True, comment="收货邮编")
    
    # 时间信息（UTC，timezone-aware）
    order_date = Column(UtcDateTime, default=utc_now, nullable=False, comment="订单日期(UTC)")
    payment_date = Column(UtcDateTime, nullable=True, comment="支付日期(UTC)")
    shipped_date = Column(UtcDateTime, nullable=True, comment="发货日期(UTC)")
    delivered_date = Column(UtcDateTime, nullable=True, comment="送达日期(UTC)")
    expected_delivery_date = Column(UtcDateTime, nullable=True, comment="预计送达日期(UTC)")
    
    # 备注信息
    notes = Column(Text, nullable=True, comment="订单备注")
    internal_notes = Column(Text, nullable=True, comment="内部备注")
    
    # 其他信息
    source = Column(String(50), default="manual", comment="订单来源")
    priority = Column(Integer, default=1, comment="优先级")
    tags = Column(SQLiteJSON, nullable=True, comment="订单标签")
    
    # 关系
    customer = relationship("Customer", back_populates="orders")
    order_items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    order_logs = relationship("OrderLog", back_populates="order", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_order_number', 'order_number'),
        Index('idx_order_customer', 'customer_id'),
        Index('idx_order_status', 'status'),
        Index('idx_order_date', 'order_date'),
        {"comment": "订单主表"},
    )
    
    def __repr__(self):
        return f"<Order(id={self.id}, order_number={self.order_number}, total_amount={self.total_amount})>"


class OrderItem(BaseModel):
    """订单条目表"""
    __tablename__ = "order_items"
    
    # 关联信息
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, comment="订单ID")
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True, comment="产品ID")
    
    # 产品信息（冗余存储，防止产品删除后信息丢失）
    product_name = Column(String(200), nullable=False, comment="产品名称")
    product_sku = Column(String(100), nullable=True, comment="产品SKU")
    product_description = Column(Text, nullable=True, comment="产品描述")
    
    # 规格信息
    specifications = Column(SQLiteJSON, nullable=True, comment="产品规格")
    material = Column(String(100), nullable=True, comment="材质")
    color = Column(String(50), nullable=True, comment="颜色")
    size = Column(String(50), nullable=True, comment="尺寸")
    weight = Column(Numeric(10, 3), nullable=True, comment="重量")
    dimensions = Column(SQLiteJSON, nullable=True, comment="尺寸信息")
    
    # 数量和价格
    quantity = Column(Integer, nullable=False, comment="数量")
    unit_price = Column(Numeric(10, 2), nullable=False, comment="单价")
    total_price = Column(Numeric(12, 2), nullable=False, comment="总价")
    
    # 其他信息
    notes = Column(Text, nullable=True, comment="条目备注")
    custom_attributes = Column(SQLiteJSON, nullable=True, comment="自定义属性")
    
    # 关系
    order = relationship("Order", back_populates="order_items")
    product = relationship("Product")
    
    # 索引
    __table_args__ = (
        Index('idx_order_item_order', 'order_id'),
        Index('idx_order_item_product', 'product_id'),
        {"comment": "订单条目表"},
    )
    
    def __repr__(self):
        return f"<OrderItem(id={self.id}, product_name={self.product_name}, quantity={self.quantity})>"


class OrderLog(BaseModel):
    """订单操作日志表"""
    __tablename__ = "order_logs"
    
    # 关联信息
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, comment="订单ID")
    
    # 操作信息
    action = Column(String(50), nullable=False, comment="操作类型")
    description = Column(Text, nullable=False, comment="操作描述")
    operator = Column(String(100), nullable=True, comment="操作人")
    
    # 变更信息
    old_value = Column(SQLiteJSON, nullable=True, comment="原值")
    new_value = Column(SQLiteJSON, nullable=True, comment="新值")
    
    # 其他信息
    ip_address = Column(String(50), nullable=True, comment="IP地址")
    user_agent = Column(String(500), nullable=True, comment="用户代理")
    
    # 关系
    order = relationship("Order", back_populates="order_logs")
    
    # 索引
    __table_args__ = (
        Index('idx_order_log_order', 'order_id'),
        Index('idx_order_log_action', 'action'),
        Index('idx_order_log_created', 'created_at'),
        {"comment": "订单操作日志表"},
    )
    
    def __repr__(self):
        return f"<OrderLog(id={self.id}, order_id={self.order_id}, action={self.action})>"


class OrderTemplate(BaseModel):
    """订单模板表"""
    __tablename__ = "order_templates"
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="模板名称")
    description = Column(Text, nullable=True, comment="模板描述")
    
    # 模板内容
    template_data = Column(SQLiteJSON, nullable=False, comment="模板数据")
    default_items = Column(SQLiteJSON, nullable=True, comment="默认商品条目")
    
    # 其他信息
    category = Column(String(50), nullable=True, comment="模板分类")
    tags = Column(SQLiteJSON, nullable=True, comment="模板标签")
    is_default = Column(Boolean, default=False, comment="是否默认模板")
    
    # 状态
    status = Column(String(20), default="active", comment="状态")
    
    def __repr__(self):
        return f"<OrderTemplate(id={self.id}, name={self.name})>"
