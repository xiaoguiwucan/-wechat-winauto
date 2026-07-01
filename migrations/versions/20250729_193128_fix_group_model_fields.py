"""fix group model fields

Revision ID: 20250729_193128
Revises: 7fa72fd61568
Create Date: 2025-07-29 19:31:28.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250729_193128'
down_revision = '7fa72fd61568'
branch_labels = None
depends_on = None


def upgrade():
    """修复群组模型字段（如果需要）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    # 添加 owner_name 字段（如果不存在）
    if 'owner_name' not in columns:
        op.add_column('groups', sa.Column('owner_name', sa.String(length=100), nullable=True, comment='群主名称'))
    
    # 重命名 last_activity_time 为 last_active_time（如果需要）
    if 'last_activity_time' in columns and 'last_active_time' not in columns:
        op.alter_column('groups', 'last_activity_time', new_column_name='last_active_time')


def downgrade():
    """回滚群组模型字段修改"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('groups')]
    
    # 重命名 last_active_time 为 last_activity_time（如果需要）
    if 'last_active_time' in columns and 'last_activity_time' not in columns:
        op.alter_column('groups', 'last_active_time', new_column_name='last_activity_time')
    
    # 删除 owner_name 字段（如果存在）
    if 'owner_name' in columns:
        op.drop_column('groups', 'owner_name')