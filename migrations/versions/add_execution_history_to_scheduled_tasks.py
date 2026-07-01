"""Add execution_history column to scheduled_tasks table

Revision ID: add_execution_history
Revises: 7fa72fd61568
Create Date: 2025-07-28 08:35:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision = 'add_execution_history'
down_revision = '7fa72fd61568'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """添加 execution_history 列（如果不存在）"""
    # 检查列是否已存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 获取 scheduled_tasks 表的所有列
    columns = [col['name'] for col in inspector.get_columns('scheduled_tasks')]
    
    # 只有当列不存在时才添加
    if 'execution_history' not in columns:
        op.add_column('scheduled_tasks', sa.Column(
            'execution_history', 
            sqlite.JSON(), 
            nullable=True, 
            comment='执行历史记录'
        ))


def downgrade() -> None:
    """删除 execution_history 列（如果存在）"""
    # 检查列是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 获取 scheduled_tasks 表的所有列
    columns = [col['name'] for col in inspector.get_columns('scheduled_tasks')]
    
    # 只有当列存在时才删除
    if 'execution_history' in columns:
        op.drop_column('scheduled_tasks', 'execution_history') 