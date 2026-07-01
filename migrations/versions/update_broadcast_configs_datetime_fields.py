"""update broadcast configs datetime fields

Revision ID: update_broadcast_configs_datetime_fields
Revises: create_broadcast_configs_table
Create Date: 2025-01-25 16:53:20.000000

"""
from alembic import op
import sqlalchemy as sa
from datetime import datetime

# revision identifiers, used by Alembic.
revision = 'update_broadcast_configs_datetime_fields'
down_revision = 'create_broadcast_configs_table'
branch_labels = None
depends_on = None


def upgrade():
    # Update existing records that have NULL values for datetime fields
    current_time = datetime.utcnow()
    
    # Update created_at field for records where it's NULL
    op.execute(
        f"UPDATE broadcast_configs SET created_at = '{current_time.isoformat()}' WHERE created_at IS NULL"
    )
    
    # Update updated_at field for records where it's NULL
    op.execute(
        f"UPDATE broadcast_configs SET updated_at = '{current_time.isoformat()}' WHERE updated_at IS NULL"
    )


def downgrade():
    # This migration only updates data, no schema changes to revert
    pass
