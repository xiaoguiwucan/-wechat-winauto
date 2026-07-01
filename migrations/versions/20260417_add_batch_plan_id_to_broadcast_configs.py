"""add batch_plan_id to broadcast_configs

Revision ID: 20260417_batch_plan_id
Revises: 20260319_add_assistant_faq_fts5
Create Date: 2026-04-17
"""

from alembic import op
import sqlalchemy as sa


revision = "20260417_batch_plan_id"
down_revision = "20260319_add_assistant_faq_fts5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "broadcast_configs",
        sa.Column("batch_plan_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "idx_broadcast_config_batch_plan_id",
        "broadcast_configs",
        ["batch_plan_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_broadcast_config_batch_plan_id", table_name="broadcast_configs")
    op.drop_column("broadcast_configs", "batch_plan_id")
