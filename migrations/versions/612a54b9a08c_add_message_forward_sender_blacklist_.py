"""add_message_forward_sender_blacklist_column_only

Revision ID: 612a54b9a08c
Revises: bd66ff215010
Create Date: 2025-09-21 16:39:26.276839

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '612a54b9a08c'
down_revision = 'add_message_forward_config'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 添加消息转发黑名单字段
    op.add_column('wechat_groups', sa.Column('message_forward_sender_blacklist', sa.Text(), nullable=True, server_default='self', comment='转发黑名单，多个微信名用回车分隔，缺省为self(自己发的消息不转发)'))


def downgrade() -> None:
    # 删除消息转发黑名单字段
    op.drop_column('wechat_groups', 'message_forward_sender_blacklist')