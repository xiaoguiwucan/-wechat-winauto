"""add_external_api_config_table

Revision ID: a1b2c3d4e5f6
Revises: 0e55c8734f80
Create Date: 2025-12-03 17:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite


# revision identifiers, used by Alembic.
revision = 'a1b2c3d4e5f6'
down_revision = 'b2c3d4e5f6a7'  # 修改：插入到 add_wechat_indexes_multi_account 前面
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建外部API配置表"""
    # 检查表是否已存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'external_api_configs' in existing_tables:
        # 表已存在，跳过创建，但确保索引存在
        try:
            op.create_index('idx_external_api_enabled', 'external_api_configs', ['enabled'], unique=False, if_not_exists=True)
            op.create_index('idx_external_api_next_run', 'external_api_configs', ['next_run'], unique=False, if_not_exists=True)
            op.create_index('idx_external_api_status', 'external_api_configs', ['status'], unique=False, if_not_exists=True)
        except:
            pass  # 索引可能已存在
        return
    
    op.create_table('external_api_configs',
        sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
        sa.Column('name', sa.String(length=100), nullable=False, comment='配置名称'),
        sa.Column('api_url', sa.String(length=500), nullable=False, comment='API请求URL'),
        sa.Column('merchant_id', sa.String(length=50), nullable=False, comment='商家ID（用于签名）'),
        sa.Column('secret_key', sa.String(length=200), nullable=False, comment='密钥（用于签名）'),
        sa.Column('schedule_type', sa.String(length=20), nullable=False, comment='定时类型: daily/weekly/specific_date'),
        sa.Column('schedule_config', sqlite.JSON(), nullable=False, comment='定时配置JSON'),
        sa.Column('enabled', sa.Boolean(), nullable=True, server_default='1', comment='是否启用'),
        sa.Column('status', sa.String(length=20), nullable=True, server_default='active', comment='状态: active/inactive'),
        sa.Column('next_run', sa.DateTime(), nullable=True, comment='下次执行时间'),
        sa.Column('last_run', sa.DateTime(), nullable=True, comment='最后执行时间'),
        sa.Column('run_count', sa.Integer(), nullable=True, server_default='0', comment='执行次数'),
        sa.Column('success_count', sa.Integer(), nullable=True, server_default='0', comment='成功次数'),
        sa.Column('failure_count', sa.Integer(), nullable=True, server_default='0', comment='失败次数'),
        sa.Column('last_error', sa.Text(), nullable=True, comment='最后错误信息'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='创建时间'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True, comment='更新时间'),
        sa.PrimaryKeyConstraint('id'),
        comment='外部API配置表'
    )
    
    # 创建索引
    op.create_index('idx_external_api_enabled', 'external_api_configs', ['enabled'], unique=False)
    op.create_index('idx_external_api_next_run', 'external_api_configs', ['next_run'], unique=False)
    op.create_index('idx_external_api_status', 'external_api_configs', ['status'], unique=False)
    op.create_index(op.f('ix_external_api_configs_id'), 'external_api_configs', ['id'], unique=False)


def downgrade() -> None:
    """删除外部API配置表"""
    # 检查表是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'external_api_configs' not in existing_tables:
        return
    
    # 删除索引
    op.drop_index('idx_external_api_status', table_name='external_api_configs')
    op.drop_index('idx_external_api_next_run', table_name='external_api_configs')
    op.drop_index('idx_external_api_enabled', table_name='external_api_configs')
    op.drop_index(op.f('ix_external_api_configs_id'), table_name='external_api_configs')
    
    # 删除表
    op.drop_table('external_api_configs')

