"""make_customer_phone_nullable

Revision ID: ec85d9fd609a
Revises: 910a87d27dd0
Create Date: 2025-10-29 19:28:10.596976

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite


# revision identifiers, used by Alembic.
revision = 'ec85d9fd609a'
down_revision = '635913188c4b'  # 跳过同步迁移 910a87d27dd0
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    将 customers 表的 phone 字段从 NOT NULL 改为允许 NULL
    
    由于 SQLite 不支持直接修改列的约束，需要重建表
    """
    # 检查表是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'customers' not in existing_tables:
        # 如果表不存在，直接创建新表（phone 已经是 nullable=True）
        op.create_table('customers',
            sa.Column('name', sa.String(length=100), nullable=False, comment='客户姓名'),
            sa.Column('phone', sa.String(length=20), nullable=True, comment='手机号码'),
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
        # 创建索引
        op.create_index('idx_customer_phone', 'customers', ['phone'], unique=False)
        op.create_index('idx_customer_email', 'customers', ['email'], unique=False)
        op.create_index('idx_customer_name', 'customers', ['name'], unique=False)
        return
    
    # SQLite 不支持直接修改列约束，需要重建表
    # 1. 创建新表，phone 字段改为 nullable=True
    op.execute("""
        CREATE TABLE customers_new (
            name VARCHAR(100) NOT NULL,
            phone VARCHAR(20),
            email VARCHAR(100),
            company VARCHAR(200),
            title VARCHAR(100),
            address TEXT,
            city VARCHAR(50),
            province VARCHAR(50),
            postal_code VARCHAR(20),
            country VARCHAR(50) DEFAULT '中国',
            wechat_id VARCHAR(100),
            qq_id VARCHAR(50),
            notes TEXT,
            tags JSON,
            total_orders INTEGER DEFAULT 0,
            total_amount NUMERIC(12, 2) DEFAULT 0,
            last_order_date DATETIME,
            status VARCHAR(20) DEFAULT 'active',
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id)
        )
    """)
    
    # 2. 复制数据（phone 字段可能已经是 NULL，或者有值）
    op.execute("""
        INSERT INTO customers_new 
        SELECT 
            name,
            phone,
            email,
            company,
            title,
            address,
            city,
            province,
            postal_code,
            country,
            wechat_id,
            qq_id,
            notes,
            tags,
            total_orders,
            total_amount,
            last_order_date,
            status,
            id,
            created_at,
            updated_at
        FROM customers
    """)
    
    # 3. 删除旧表
    op.execute("DROP TABLE customers")
    
    # 4. 重命名新表
    op.execute("ALTER TABLE customers_new RENAME TO customers")
    
    # 5. 重建索引
    op.create_index('idx_customer_phone', 'customers', ['phone'], unique=False)
    op.create_index('idx_customer_email', 'customers', ['email'], unique=False)
    op.create_index('idx_customer_name', 'customers', ['name'], unique=False)


def downgrade() -> None:
    """
    将 customers 表的 phone 字段从允许 NULL 改回 NOT NULL
    """
    # 检查表是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'customers' not in existing_tables:
        return
    
    # 1. 创建新表，phone 字段改为 nullable=False
    op.execute("""
        CREATE TABLE customers_old (
            name VARCHAR(100) NOT NULL,
            phone VARCHAR(20) NOT NULL,
            email VARCHAR(100),
            company VARCHAR(200),
            title VARCHAR(100),
            address TEXT,
            city VARCHAR(50),
            province VARCHAR(50),
            postal_code VARCHAR(20),
            country VARCHAR(50) DEFAULT '中国',
            wechat_id VARCHAR(100),
            qq_id VARCHAR(50),
            notes TEXT,
            tags JSON,
            total_orders INTEGER DEFAULT 0,
            total_amount NUMERIC(12, 2) DEFAULT 0,
            last_order_date DATETIME,
            status VARCHAR(20) DEFAULT 'active',
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id)
        )
    """)
    
    # 2. 复制数据（将 phone 为 NULL 的记录设置为空字符串）
    op.execute("""
        INSERT INTO customers_old 
        SELECT 
            name,
            COALESCE(phone, '') as phone,
            email,
            company,
            title,
            address,
            city,
            province,
            postal_code,
            country,
            wechat_id,
            qq_id,
            notes,
            tags,
            total_orders,
            total_amount,
            last_order_date,
            status,
            id,
            created_at,
            updated_at
        FROM customers
    """)
    
    # 3. 删除当前表
    op.execute("DROP TABLE customers")
    
    # 4. 重命名旧表
    op.execute("ALTER TABLE customers_old RENAME TO customers")
    
    # 5. 重建索引
    op.create_index('idx_customer_phone', 'customers', ['phone'], unique=False)
    op.create_index('idx_customer_email', 'customers', ['email'], unique=False)
    op.create_index('idx_customer_name', 'customers', ['name'], unique=False)