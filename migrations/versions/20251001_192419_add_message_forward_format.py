"""add_message_forward_format

Revision ID: 20251001_192419
Revises: 612a54b9a08c
Create Date: 2025-10-01 19:24:19.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20251001_192419'
down_revision = '612a54b9a08c'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """添加消息转发格式字段（如果不存在）"""
    # 检查字段是否已存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 获取 wechat_groups 表的所有列
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    # 只有当字段不存在时才添加
    if 'message_forward_format' not in columns:
        op.add_column('wechat_groups', sa.Column(
            'message_forward_format', 
            sa.Text(), 
            nullable=True, 
            comment='消息转发格式模板，支持 {_from_group_}, {_sender_}, {_content_}, {_keyword_} 占位符'
        ))


def downgrade() -> None:
    """删除消息转发格式字段（如果存在）"""
    # 检查字段是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 获取 wechat_groups 表的所有列
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    # 只有当字段存在时才删除
    if 'message_forward_format' in columns:
        op.drop_column('wechat_groups', 'message_forward_format')


