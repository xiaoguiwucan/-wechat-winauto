"""merge_heads

Revision ID: 0c6a3176e3e8
Revises: 10b86825edea, 20251001_192419
Create Date: 2025-10-03 20:32:06.078936

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite


# revision identifiers, used by Alembic.
revision = '0c6a3176e3e8'
down_revision = ('10b86825edea', '20251001_192419')
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    合并两个分支的迁移
    确保订单管理表被创建（来自 10b86825edea 分支）
    """
    # 检查表是否存在，如果不存在则创建
    # 这样可以处理从任一分支升级上来的情况
    
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    # 创建 customers 表（如果不存在）
    if 'customers' not in existing_tables:
        op.create_table('customers',
            sa.Column('name', sa.String(length=100), nullable=False, comment='客户姓名'),
            sa.Column('phone', sa.String(length=20), nullable=False, comment='手机号码'),
            sa.Column('email', sa.String(length=100), nullable=True, comment='邮箱地址'),
            sa.Column('company', sa.String(length=200), nullable=True, comment='公司名称'),
            sa.Column('title', sa.String(length=100), nullable=True, comment='职位'),
            sa.Column('address', sa.Text(), nullable=True, comment='详细地址'),
            sa.Column('city', sa.String(length=50), nullable=True, comment='城市'),
            sa.Column('province', sa.String(length=50), nullable=True, comment='省份'),
            sa.Column('postal_code', sa.String(length=20), nullable=True, comment='邮政编码'),
            sa.Column('country', sa.String(length=50), nullable=True, server_default='中国', comment='国家'),
            sa.Column('wechat_id', sa.String(length=100), nullable=True, comment='微信号'),
            sa.Column('qq_id', sa.String(length=50), nullable=True, comment='QQ号'),
            sa.Column('notes', sa.Text(), nullable=True, comment='备注'),
            sa.Column('tags', sqlite.JSON(), nullable=True, comment='客户标签'),
            sa.Column('total_orders', sa.Integer(), nullable=True, server_default='0', comment='总订单数'),
            sa.Column('total_amount', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0', comment='总消费金额'),
            sa.Column('last_order_date', sa.DateTime(), nullable=True, comment='最后订单日期'),
            sa.Column('status', sa.String(length=20), nullable=True, server_default='active', comment='状态'),
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
            sa.PrimaryKeyConstraint('id'),
            comment='客户信息表'
        )
        op.create_index('idx_customer_email', 'customers', ['email'], unique=False)
        op.create_index('idx_customer_name', 'customers', ['name'], unique=False)
        op.create_index('idx_customer_phone', 'customers', ['phone'], unique=False)
        op.create_index(op.f('ix_customers_email'), 'customers', ['email'], unique=False)
        op.create_index(op.f('ix_customers_id'), 'customers', ['id'], unique=False)
        op.create_index(op.f('ix_customers_phone'), 'customers', ['phone'], unique=False)
    
    # 创建 order_templates 表（如果不存在）
    if 'order_templates' not in existing_tables:
        op.create_table('order_templates',
            sa.Column('name', sa.String(length=100), nullable=False, comment='模板名称'),
            sa.Column('description', sa.Text(), nullable=True, comment='模板描述'),
            sa.Column('template_data', sqlite.JSON(), nullable=False, comment='模板数据'),
            sa.Column('default_items', sqlite.JSON(), nullable=True, comment='默认商品条目'),
            sa.Column('category', sa.String(length=50), nullable=True, comment='模板分类'),
            sa.Column('tags', sqlite.JSON(), nullable=True, comment='模板标签'),
            sa.Column('is_default', sa.Boolean(), nullable=True, server_default='0', comment='是否默认模板'),
            sa.Column('status', sa.String(length=20), nullable=True, server_default='active', comment='状态'),
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_order_templates_id'), 'order_templates', ['id'], unique=False)
    
    # 创建 orders 表（如果不存在）
    if 'orders' not in existing_tables:
        op.create_table('orders',
            sa.Column('order_number', sa.String(length=50), nullable=False, comment='订单号'),
            sa.Column('customer_id', sa.Integer(), nullable=False, comment='客户ID'),
            sa.Column('status', sa.String(length=20), nullable=False, comment='订单状态'),
            sa.Column('payment_status', sa.String(length=20), nullable=False, comment='支付状态'),
            sa.Column('payment_method', sa.String(length=20), nullable=True, comment='支付方式'),
            sa.Column('subtotal', sa.Numeric(precision=12, scale=2), nullable=False, comment='小计'),
            sa.Column('tax_amount', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0', comment='税费'),
            sa.Column('discount_amount', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0', comment='折扣金额'),
            sa.Column('shipping_cost', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0', comment='运费'),
            sa.Column('total_amount', sa.Numeric(precision=12, scale=2), nullable=False, comment='总金额'),
            sa.Column('paid_amount', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0', comment='已支付金额'),
            sa.Column('shipping_name', sa.String(length=100), nullable=True, comment='收货人姓名'),
            sa.Column('shipping_phone', sa.String(length=20), nullable=True, comment='收货人电话'),
            sa.Column('shipping_address', sa.Text(), nullable=True, comment='收货地址'),
            sa.Column('shipping_city', sa.String(length=50), nullable=True, comment='收货城市'),
            sa.Column('shipping_province', sa.String(length=50), nullable=True, comment='收货省份'),
            sa.Column('shipping_postal_code', sa.String(length=20), nullable=True, comment='收货邮编'),
            sa.Column('order_date', sa.DateTime(), nullable=False, comment='订单日期'),
            sa.Column('payment_date', sa.DateTime(), nullable=True, comment='支付日期'),
            sa.Column('shipped_date', sa.DateTime(), nullable=True, comment='发货日期'),
            sa.Column('delivered_date', sa.DateTime(), nullable=True, comment='送达日期'),
            sa.Column('expected_delivery_date', sa.DateTime(), nullable=True, comment='预计送达日期'),
            sa.Column('notes', sa.Text(), nullable=True, comment='订单备注'),
            sa.Column('internal_notes', sa.Text(), nullable=True, comment='内部备注'),
            sa.Column('source', sa.String(length=50), nullable=True, server_default='manual', comment='订单来源'),
            sa.Column('priority', sa.Integer(), nullable=True, server_default='1', comment='优先级'),
            sa.Column('tags', sqlite.JSON(), nullable=True, comment='订单标签'),
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
            sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], ),
            sa.PrimaryKeyConstraint('id'),
            comment='订单主表'
        )
        op.create_index('idx_order_customer', 'orders', ['customer_id'], unique=False)
        op.create_index('idx_order_date', 'orders', ['order_date'], unique=False)
        op.create_index('idx_order_number', 'orders', ['order_number'], unique=False)
        op.create_index('idx_order_status', 'orders', ['status'], unique=False)
        op.create_index(op.f('ix_orders_id'), 'orders', ['id'], unique=False)
        op.create_index(op.f('ix_orders_order_number'), 'orders', ['order_number'], unique=True)
        op.create_index(op.f('ix_orders_status'), 'orders', ['status'], unique=False)
    
    # 创建 order_items 表（如果不存在）
    if 'order_items' not in existing_tables:
        op.create_table('order_items',
            sa.Column('order_id', sa.Integer(), nullable=False, comment='订单ID'),
            sa.Column('product_id', sa.Integer(), nullable=True, comment='产品ID'),
            sa.Column('product_name', sa.String(length=200), nullable=False, comment='产品名称'),
            sa.Column('product_sku', sa.String(length=100), nullable=True, comment='产品SKU'),
            sa.Column('product_description', sa.Text(), nullable=True, comment='产品描述'),
            sa.Column('specifications', sqlite.JSON(), nullable=True, comment='产品规格'),
            sa.Column('material', sa.String(length=100), nullable=True, comment='材质'),
            sa.Column('color', sa.String(length=50), nullable=True, comment='颜色'),
            sa.Column('size', sa.String(length=50), nullable=True, comment='尺寸'),
            sa.Column('weight', sa.Numeric(precision=10, scale=3), nullable=True, comment='重量'),
            sa.Column('dimensions', sqlite.JSON(), nullable=True, comment='尺寸信息'),
            sa.Column('quantity', sa.Integer(), nullable=False, comment='数量'),
            sa.Column('unit_price', sa.Numeric(precision=10, scale=2), nullable=False, comment='单价'),
            sa.Column('total_price', sa.Numeric(precision=12, scale=2), nullable=False, comment='总价'),
            sa.Column('notes', sa.Text(), nullable=True, comment='条目备注'),
            sa.Column('custom_attributes', sqlite.JSON(), nullable=True, comment='自定义属性'),
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
            sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
            sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
            sa.PrimaryKeyConstraint('id'),
            comment='订单条目表'
        )
        op.create_index('idx_order_item_order', 'order_items', ['order_id'], unique=False)
        op.create_index('idx_order_item_product', 'order_items', ['product_id'], unique=False)
        op.create_index(op.f('ix_order_items_id'), 'order_items', ['id'], unique=False)
    
    # 创建 order_logs 表（如果不存在）
    if 'order_logs' not in existing_tables:
        op.create_table('order_logs',
            sa.Column('order_id', sa.Integer(), nullable=False, comment='订单ID'),
            sa.Column('action', sa.String(length=50), nullable=False, comment='操作类型'),
            sa.Column('description', sa.Text(), nullable=False, comment='操作描述'),
            sa.Column('operator', sa.String(length=100), nullable=True, comment='操作人'),
            sa.Column('old_value', sqlite.JSON(), nullable=True, comment='原值'),
            sa.Column('new_value', sqlite.JSON(), nullable=True, comment='新值'),
            sa.Column('ip_address', sa.String(length=50), nullable=True, comment='IP地址'),
            sa.Column('user_agent', sa.String(length=500), nullable=True, comment='用户代理'),
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
            sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
            sa.PrimaryKeyConstraint('id'),
            comment='订单操作日志表'
        )
        op.create_index('idx_order_log_action', 'order_logs', ['action'], unique=False)
        op.create_index('idx_order_log_created', 'order_logs', ['created_at'], unique=False)
        op.create_index('idx_order_log_order', 'order_logs', ['order_id'], unique=False)
        op.create_index(op.f('ix_order_logs_id'), 'order_logs', ['id'], unique=False)


def downgrade() -> None:
    """回滚合并迁移"""
    # 删除订单相关表
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'order_logs' in existing_tables:
        op.drop_index(op.f('ix_order_logs_id'), table_name='order_logs')
        op.drop_index('idx_order_log_order', table_name='order_logs')
        op.drop_index('idx_order_log_created', table_name='order_logs')
        op.drop_index('idx_order_log_action', table_name='order_logs')
        op.drop_table('order_logs')
    
    if 'order_items' in existing_tables:
        op.drop_index(op.f('ix_order_items_id'), table_name='order_items')
        op.drop_index('idx_order_item_product', table_name='order_items')
        op.drop_index('idx_order_item_order', table_name='order_items')
        op.drop_table('order_items')
    
    if 'orders' in existing_tables:
        op.drop_index(op.f('ix_orders_status'), table_name='orders')
        op.drop_index(op.f('ix_orders_order_number'), table_name='orders')
        op.drop_index(op.f('ix_orders_id'), table_name='orders')
        op.drop_index('idx_order_status', table_name='orders')
        op.drop_index('idx_order_number', table_name='orders')
        op.drop_index('idx_order_date', table_name='orders')
        op.drop_index('idx_order_customer', table_name='orders')
        op.drop_table('orders')
    
    if 'order_templates' in existing_tables:
        op.drop_index(op.f('ix_order_templates_id'), table_name='order_templates')
        op.drop_table('order_templates')
    
    if 'customers' in existing_tables:
        op.drop_index(op.f('ix_customers_phone'), table_name='customers')
        op.drop_index(op.f('ix_customers_id'), table_name='customers')
        op.drop_index(op.f('ix_customers_email'), table_name='customers')
        op.drop_index('idx_customer_phone', table_name='customers')
        op.drop_index('idx_customer_name', table_name='customers')
        op.drop_index('idx_customer_email', table_name='customers')
        op.drop_table('customers')