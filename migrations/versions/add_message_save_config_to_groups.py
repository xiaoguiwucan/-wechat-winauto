"""add message save config to groups

Revision ID: add_message_save_config
Revises: add_intelligent_reply_fields
Create Date: 2025-01-27 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_message_save_config'
down_revision = 'add_intelligent_reply_fields'
branch_labels = None
depends_on = None


def upgrade():
    """添加消息保存配置字段（如果不存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'message_save_enabled' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_enabled', sa.Boolean(), nullable=False, server_default='1', comment='是否启用消息保存'))
    if 'message_save_type' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_type', sa.String(20), nullable=False, server_default='database', comment='消息保存类型: database/file/none'))
    if 'message_save_scope' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_scope', sa.String(20), nullable=False, server_default='all', comment='消息保存范围: all/keyword_only'))
    if 'message_save_filename' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_filename', sa.String(200), nullable=True, comment='消息保存文件名(当保存到文件时)'))
    if 'message_save_cache_size' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_cache_size', sa.Integer(), nullable=False, server_default='10', comment='文件保存缓存大小'))
    if 'message_save_cache_timeout' not in columns:
        op.add_column('wechat_groups', sa.Column('message_save_cache_timeout', sa.Integer(), nullable=False, server_default='60', comment='文件保存缓存超时时间(秒)'))


def downgrade():
    """删除消息保存配置字段（如果存在）"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('wechat_groups')]
    
    if 'message_save_cache_timeout' in columns:
        op.drop_column('wechat_groups', 'message_save_cache_timeout')
    if 'message_save_cache_size' in columns:
        op.drop_column('wechat_groups', 'message_save_cache_size')
    if 'message_save_filename' in columns:
        op.drop_column('wechat_groups', 'message_save_filename')
    if 'message_save_scope' in columns:
        op.drop_column('wechat_groups', 'message_save_scope')
    if 'message_save_type' in columns:
        op.drop_column('wechat_groups', 'message_save_type')
    if 'message_save_enabled' in columns:
        op.drop_column('wechat_groups', 'message_save_enabled')
