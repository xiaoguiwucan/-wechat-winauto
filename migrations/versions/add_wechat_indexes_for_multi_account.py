"""add wechat indexes for multi account support

Revision ID: add_wechat_indexes_multi_account
Revises: 0c6a3176e3e8
Create Date: 2025-01-27 15:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_wechat_indexes_multi_account'
down_revision = 'a1b2c3d4e5f6'  # 修改：将 a1b2c3d4e5f6 插入到前面
branch_labels = None
depends_on = None


def upgrade():
    """添加微信多账号支持的性能优化索引"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 检查 wechat_groups 表的索引
    wechat_groups_indexes = [idx['name'] for idx in inspector.get_indexes('wechat_groups')]
    
    # 为 wechat_groups 表添加索引
    if 'idx_wechat_groups_config_id' not in wechat_groups_indexes:
        op.create_index('idx_wechat_groups_config_id', 'wechat_groups', ['config_id'], unique=False)
    
    if 'idx_wechat_groups_config_name' not in wechat_groups_indexes:
        op.create_index('idx_wechat_groups_config_name', 'wechat_groups', ['config_id', 'group_name'], unique=False)
    
    # 检查 wechat_messages 表的索引
    wechat_messages_indexes = [idx['name'] for idx in inspector.get_indexes('wechat_messages')]
    
    # 为 wechat_messages 表添加索引
    if 'idx_wechat_messages_config_id' not in wechat_messages_indexes:
        op.create_index('idx_wechat_messages_config_id', 'wechat_messages', ['config_id'], unique=False)
    
    if 'idx_wechat_messages_config_group' not in wechat_messages_indexes:
        op.create_index('idx_wechat_messages_config_group', 'wechat_messages', ['config_id', 'group_id'], unique=False)
    
    if 'idx_wechat_messages_config_timestamp' not in wechat_messages_indexes:
        op.create_index('idx_wechat_messages_config_timestamp', 'wechat_messages', ['config_id', 'timestamp'], unique=False)


def downgrade():
    """删除微信多账号支持的性能优化索引"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 检查 wechat_messages 表的索引
    wechat_messages_indexes = [idx['name'] for idx in inspector.get_indexes('wechat_messages')]
    
    # 删除 wechat_messages 表的索引
    if 'idx_wechat_messages_config_timestamp' in wechat_messages_indexes:
        op.drop_index('idx_wechat_messages_config_timestamp', table_name='wechat_messages')
    
    if 'idx_wechat_messages_config_group' in wechat_messages_indexes:
        op.drop_index('idx_wechat_messages_config_group', table_name='wechat_messages')
    
    if 'idx_wechat_messages_config_id' in wechat_messages_indexes:
        op.drop_index('idx_wechat_messages_config_id', table_name='wechat_messages')
    
    # 检查 wechat_groups 表的索引
    wechat_groups_indexes = [idx['name'] for idx in inspector.get_indexes('wechat_groups')]
    
    # 删除 wechat_groups 表的索引
    if 'idx_wechat_groups_config_name' in wechat_groups_indexes:
        op.drop_index('idx_wechat_groups_config_name', table_name='wechat_groups')
    
    if 'idx_wechat_groups_config_id' in wechat_groups_indexes:
        op.drop_index('idx_wechat_groups_config_id', table_name='wechat_groups')

