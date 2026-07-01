"""添加智能回复相关字段

Revision ID: add_intelligent_reply_fields
Revises: 7fa72fd61568
Create Date: 2024-01-01 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision = 'add_intelligent_reply_fields'
down_revision = '7fa72fd61568'
branch_labels = None
depends_on = None


def upgrade():
    """为wechat_groups表添加智能回复相关字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'auto_reply_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('auto_reply_enabled', sa.Boolean(), nullable=True, server_default='1'))
    if 'keyword_detection_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('keyword_detection_enabled', sa.Boolean(), nullable=True, server_default='1'))
    if 'faq_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('faq_enabled', sa.Boolean(), nullable=True, server_default='1'))
    if 'llm_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('llm_enabled', sa.Boolean(), nullable=True, server_default='1'))
    if 'llm_prompt' not in columns:
        op.add_column('wechat_groups', sa.Column('llm_prompt', sa.Text(), nullable=True))
    if 'knowledge_base' not in columns:
        op.add_column('wechat_groups', sa.Column('knowledge_base', sa.Text(), nullable=True))
    if 'trigger_word' not in columns:
        op.add_column('wechat_groups', sa.Column('trigger_word', sa.String(50), nullable=True, server_default=''))
    if 'context_config' not in columns:
        op.add_column('wechat_groups', sa.Column('context_config', sqlite.JSON, nullable=True))


def downgrade():
    """删除添加的字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'context_config' in columns:
        op.drop_column('wechat_groups', 'context_config')
    if 'trigger_word' in columns:
        op.drop_column('wechat_groups', 'trigger_word')
    if 'knowledge_base' in columns:
        op.drop_column('wechat_groups', 'knowledge_base')
    if 'llm_prompt' in columns:
        op.drop_column('wechat_groups', 'llm_prompt')
    if 'llm_enabled' in columns:
        op.drop_column('wechat_groups', 'llm_enabled')
    if 'faq_enabled' in columns:
        op.drop_column('wechat_groups', 'faq_enabled')
    if 'keyword_detection_enabled' in columns:
        op.drop_column('wechat_groups', 'keyword_detection_enabled')
    if 'auto_reply_enabled' in columns:
        op.drop_column('wechat_groups', 'auto_reply_enabled')