"""update stats null values

Revision ID: 20250730_update_stats
Revises: 20250730_add_stats
Create Date: 2025-07-30 05:53:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250730_update_stats'
down_revision = '20250730_add_stats'
branch_labels = None
depends_on = None


def upgrade():
    # 更新 groups 表中 stats 为 NULL 的记录
    op.execute("UPDATE groups SET stats = '{}' WHERE stats IS NULL")
    
    # 更新 group_members 表中 stats 为 NULL 的记录
    op.execute("UPDATE group_members SET stats = '{}' WHERE stats IS NULL")


def downgrade():
    # 这个迁移不需要回滚，因为只是更新了 NULL 值
    pass 