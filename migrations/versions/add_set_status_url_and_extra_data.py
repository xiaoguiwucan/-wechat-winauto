"""add set_status_url and extra_data columns

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f6
Create Date: 2026-03-10 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite


# revision identifiers, used by Alembic.
revision = 'c3d4e5f6a7b8'
down_revision = 'add_wecom_third_party_instance'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    # Add set_status_url to external_api_configs
    if 'external_api_configs' in inspector.get_table_names():
        columns = [col['name'] for col in inspector.get_columns('external_api_configs')]
        if 'set_status_url' not in columns:
            op.add_column('external_api_configs',
                sa.Column('set_status_url', sa.String(length=500), nullable=True,
                          comment='设置消息状态的API URL'))

    # Add extra_data to broadcast_message_queue
    if 'broadcast_message_queue' in inspector.get_table_names():
        columns = [col['name'] for col in inspector.get_columns('broadcast_message_queue')]
        if 'extra_data' not in columns:
            op.add_column('broadcast_message_queue',
                sa.Column('extra_data', sqlite.JSON(), nullable=True,
                          comment='额外数据（如外部API消息ID等）'))


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if 'broadcast_message_queue' in inspector.get_table_names():
        columns = [col['name'] for col in inspector.get_columns('broadcast_message_queue')]
        if 'extra_data' in columns:
            op.drop_column('broadcast_message_queue', 'extra_data')

    if 'external_api_configs' in inspector.get_table_names():
        columns = [col['name'] for col in inspector.get_columns('external_api_configs')]
        if 'set_status_url' in columns:
            op.drop_column('external_api_configs', 'set_status_url')
