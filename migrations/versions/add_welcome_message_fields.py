"""add welcome message fields

Revision ID: add_welcome_message_fields
Revises: 
Create Date: 2024-01-01 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_welcome_message_fields'
down_revision = 'f8c21e50cfea'
branch_labels = None
depends_on = None


def upgrade():
    """添加欢迎消息字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'welcome_message2' not in columns:
        op.add_column('wechat_groups', sa.Column('welcome_message2', sa.Text(), nullable=True, comment='第二个欢迎消息模板'))
    if 'welcome_message3' not in columns:
        op.add_column('wechat_groups', sa.Column('welcome_message3', sa.Text(), nullable=True, comment='第三个欢迎消息模板'))
    if 'welcome_message_type' not in columns:
        op.add_column('wechat_groups', sa.Column('welcome_message_type', sa.String(20), nullable=False, server_default='text', comment='第一个欢迎消息类型: text/image/file'))
    if 'welcome_message2_type' not in columns:
        op.add_column('wechat_groups', sa.Column('welcome_message2_type', sa.String(20), nullable=False, server_default='text', comment='第二个欢迎消息类型: text/image/file'))
    if 'welcome_message3_type' not in columns:
        op.add_column('wechat_groups', sa.Column('welcome_message3_type', sa.String(20), nullable=False, server_default='text', comment='第三个欢迎消息类型: text/image/file'))


def downgrade():
    """删除欢迎消息字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'welcome_message3_type' in columns:
        op.drop_column('wechat_groups', 'welcome_message3_type')
    if 'welcome_message2_type' in columns:
        op.drop_column('wechat_groups', 'welcome_message2_type')
    if 'welcome_message_type' in columns:
        op.drop_column('wechat_groups', 'welcome_message_type')
    if 'welcome_message3' in columns:
        op.drop_column('wechat_groups', 'welcome_message3')
    if 'welcome_message2' in columns:
        op.drop_column('wechat_groups', 'welcome_message2')
