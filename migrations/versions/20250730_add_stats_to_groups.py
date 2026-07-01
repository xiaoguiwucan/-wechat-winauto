"""add stats to groups

Revision ID: 20250730_add_stats
Revises: 7fa72fd61568
Create Date: 2025-07-30 05:47:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250730_add_stats'
down_revision = '7fa72fd61568'
branch_labels = None
depends_on = None


def upgrade():
    """添加 stats 字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    if 'stats' not in columns:
        op.add_column('groups', sa.Column('stats', sa.JSON(), nullable=True, comment='群组统计数据'))


def downgrade():
    """删除 stats 字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    if 'stats' in columns:
        op.drop_column('groups', 'stats') 