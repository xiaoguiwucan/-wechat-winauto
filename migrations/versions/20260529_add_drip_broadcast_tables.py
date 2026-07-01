"""add drip broadcast tables

Revision ID: 20260529_drip_broadcast
Revises: 20260417_batch_plan_id
Create Date: 2026-05-29
"""

from alembic import op
import sqlalchemy as sa


revision = "20260529_drip_broadcast"
down_revision = "20260417_batch_plan_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drip_broadcast_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("wechat_config_id", sa.Integer(), nullable=True),
        sa.Column("channel", sa.String(length=20), nullable=False, server_default="personal"),
        sa.Column("interval_min_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("interval_max_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("time_windows", sa.JSON(), nullable=True),
        sa.Column("day_mode", sa.String(length=20), nullable=False, server_default="daily"),
        sa.Column("weekdays", sa.JSON(), nullable=True),
        sa.Column("month_days", sa.JSON(), nullable=True),
        sa.Column("dates", sa.JSON(), nullable=True),
        sa.Column("message_groups", sa.JSON(), nullable=False),
        sa.Column("tag_on_success", sa.String(length=100), nullable=True),
        sa.Column("contacts_source", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True, server_default="idle"),
        sa.Column("stop_requested", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("current_round", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_contacts", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("sent_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=True, server_default="0"),
        sa.ForeignKeyConstraint(["wechat_config_id"], ["wechat_configs.id"]),
        sa.PrimaryKeyConstraint("id"),
        comment="顺序滴灌式群发配置表",
    )
    op.create_index("ix_drip_broadcast_configs_id", "drip_broadcast_configs", ["id"])
    op.create_index("idx_drip_config_status", "drip_broadcast_configs", ["status"])
    op.create_index(
        "idx_drip_config_wechat_config_id", "drip_broadcast_configs", ["wechat_config_id"]
    )

    op.create_table(
        "drip_broadcast_contacts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_id", sa.Integer(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("identifier", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True, server_default="pending"),
        sa.Column("message_group_index", sa.Integer(), nullable=True),
        sa.Column("messages_sent", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("tag_set", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("tag_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=True, server_default="0"),
        sa.ForeignKeyConstraint(["config_id"], ["drip_broadcast_configs.id"]),
        sa.PrimaryKeyConstraint("id"),
        comment="顺序滴灌式群发逐联系人记录表",
    )
    op.create_index("ix_drip_broadcast_contacts_id", "drip_broadcast_contacts", ["id"])
    op.create_index(
        "idx_drip_contact_config_round_status",
        "drip_broadcast_contacts",
        ["config_id", "round_number", "status"],
    )
    op.create_index(
        "idx_drip_contact_config_round_seq",
        "drip_broadcast_contacts",
        ["config_id", "round_number", "sequence"],
    )


def downgrade() -> None:
    op.drop_index("idx_drip_contact_config_round_seq", table_name="drip_broadcast_contacts")
    op.drop_index("idx_drip_contact_config_round_status", table_name="drip_broadcast_contacts")
    op.drop_index("ix_drip_broadcast_contacts_id", table_name="drip_broadcast_contacts")
    op.drop_table("drip_broadcast_contacts")

    op.drop_index("idx_drip_config_wechat_config_id", table_name="drip_broadcast_configs")
    op.drop_index("idx_drip_config_status", table_name="drip_broadcast_configs")
    op.drop_index("ix_drip_broadcast_configs_id", table_name="drip_broadcast_configs")
    op.drop_table("drip_broadcast_configs")
