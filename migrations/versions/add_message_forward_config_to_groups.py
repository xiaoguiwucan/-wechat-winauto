"""add message forward config to groups

Revision ID: add_message_forward_config
Revises: add_message_save_config
Create Date: 2025-01-27 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_message_forward_config'
down_revision = 'add_welcome_message_fields'
branch_labels = None
depends_on = None


def upgrade():
    """添加消息转发配置字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'message_forward_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('message_forward_enabled', sa.Boolean(), nullable=False, server_default='0', comment='是否启用消息转发'))
    if 'message_forward_scope' not in columns:
        op.add_column('wechat_groups', sa.Column('message_forward_scope', sa.String(20), nullable=False, server_default='all', comment='转发消息范围: all/keyword_only'))
    if 'message_forward_sender' not in columns:
        op.add_column('wechat_groups', sa.Column('message_forward_sender', sa.Text(), nullable=True, comment='转发消息发送人，空为所有人，否则指定发送人名称，多个用回车分隔'))
    if 'message_forward_target' not in columns:
        op.add_column('wechat_groups', sa.Column('message_forward_target', sa.Text(), nullable=True, comment='转发目标群组或聊天名称，多个用回车分隔'))


def downgrade():
    """删除消息转发配置字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'message_forward_target' in columns:
        op.drop_column('wechat_groups', 'message_forward_target')
    if 'message_forward_sender' in columns:
        op.drop_column('wechat_groups', 'message_forward_sender')
    if 'message_forward_scope' in columns:
        op.drop_column('wechat_groups', 'message_forward_scope')
    if 'message_forward_enabled' in columns:
        op.drop_column('wechat_groups', 'message_forward_enabled')
