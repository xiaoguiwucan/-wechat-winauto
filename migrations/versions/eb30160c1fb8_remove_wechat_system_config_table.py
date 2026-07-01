"""remove_wechat_system_config_table

Revision ID: eb30160c1fb8
Revises: 0c6a3176e3e8
Create Date: 2025-10-03 20:32:13.739278

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'eb30160c1fb8'
down_revision = '0c6a3176e3e8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 删除 wechat_system_config 表
    # 该表已被统一配置系统替代，配置现在存储在 system_configs 表中
    op.drop_index(op.f('ix_wechat_system_config_id'), table_name='wechat_system_config')
    op.drop_table('wechat_system_config')


def downgrade() -> None:
    # 重新创建 wechat_system_config 表（用于回滚）
    op.create_table('wechat_system_config',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('timeout', sa.Integer(), nullable=True, comment='操作超时时间(秒)'),
        sa.Column('retry_times', sa.Integer(), nullable=True, comment='重试次数'),
        sa.Column('retry_delay', sa.Float(), nullable=True, comment='重试间隔(秒)'),
        sa.Column('auto_accept_friend', sa.Boolean(), nullable=True, comment='自动接受好友请求'),
        sa.Column('auto_join_group', sa.Boolean(), nullable=True, comment='自动同意群邀请'),
        sa.Column('save_images', sa.Boolean(), nullable=True, comment='是否保存图片'),
        sa.Column('save_files', sa.Boolean(), nullable=True, comment='是否保存文件'),
        sa.Column('image_save_path', sa.String(length=500), nullable=True, comment='图片保存路径'),
        sa.Column('file_save_path', sa.String(length=500), nullable=True, comment='文件保存路径'),
        sa.PrimaryKeyConstraint('id'),
        comment='微信系统配置表'
    )
    op.create_index(op.f('ix_wechat_system_config_id'), 'wechat_system_config', ['id'], unique=False)