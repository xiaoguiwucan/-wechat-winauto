"""merge multiple heads

Revision ID: f8c21e50cfea
Revises: 20250730_add_is_public, 20250730_update_stats, add_execution_history, add_message_save_config, update_broadcast_configs_datetime_fields
Create Date: 2025-08-29 18:30:26.625994

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f8c21e50cfea'
down_revision = ('20250730_add_is_public', '20250730_update_stats', 'add_execution_history', 'add_message_save_config', 'update_broadcast_configs_datetime_fields')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass