"""add is_public to groups

Revision ID: 20250730_add_is_public
Revises: 20250729_193128
Create Date: 2025-07-30 05:40:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250730_add_is_public'
down_revision = '20250729_193128'
branch_labels = None
depends_on = None


def upgrade():
    """添加 is_public 字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    if 'is_public' not in columns:
        # 添加 is_public 字段 (先允许为空)
        op.add_column('groups', sa.Column('is_public', sa.Boolean(), nullable=True, comment='是否公开群组'))
        
        # 更新现有记录的默认值
        op.execute("UPDATE groups SET is_public = 1 WHERE is_public IS NULL")
        
        # 修改列为不允许为空并设置默认值
        with op.batch_alter_table('groups') as batch_op:
            batch_op.alter_column('is_public', nullable=False, server_default='1')


def downgrade():
    """删除 is_public 字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    if 'is_public' in columns:
        op.drop_column('groups', 'is_public') 