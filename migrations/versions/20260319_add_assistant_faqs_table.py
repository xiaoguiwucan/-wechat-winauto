"""add assistant faqs table

Revision ID: 20260319_add_assistant_faqs
Revises: add_faq_groups
Create Date: 2026-03-19
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.orm import Session
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision = "20260319_add_assistant_faqs"
down_revision = "add_faq_groups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("assistant_faqs"):
        op.create_table(
            "assistant_faqs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source", sa.String(length=64), nullable=False),
            sa.Column("source_doc", sa.String(length=255), nullable=True),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("answer", sa.Text(), nullable=False),
            sa.Column("category", sa.String(length=50), nullable=True),
            sa.Column("keywords", sqlite.JSON(), nullable=True),
            sa.Column("priority", sa.Boolean(), nullable=True),
            sa.Column(
                "status",
                sa.Enum("active", "inactive", name="assistant_faq_status"),
                nullable=False,
            ),
            sa.Column("hit_count", sa.Integer(), nullable=True),
            sa.Column("groups", sqlite.JSON(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("source", "question", name="uq_assistant_faq_source_question"),
        )
        op.create_index(
            op.f("ix_assistant_faqs_category"),
            "assistant_faqs",
            ["category"],
            unique=False,
            if_not_exists=True,
        )
        op.create_index(
            op.f("ix_assistant_faqs_id"),
            "assistant_faqs",
            ["id"],
            unique=False,
            if_not_exists=True,
        )
        op.create_index(
            op.f("ix_assistant_faqs_source"),
            "assistant_faqs",
            ["source"],
            unique=False,
            if_not_exists=True,
        )

    session = Session(bind=bind)
    try:
        from database.seed_data import upsert_assistant_faq_seed_data

        upsert_assistant_faq_seed_data(db=session, skip_fts=True)
    finally:
        session.close()


def downgrade() -> None:
    op.drop_index(
        op.f("ix_assistant_faqs_source"), table_name="assistant_faqs", if_exists=True
    )
    op.drop_index(op.f("ix_assistant_faqs_id"), table_name="assistant_faqs", if_exists=True)
    op.drop_index(
        op.f("ix_assistant_faqs_category"), table_name="assistant_faqs", if_exists=True
    )
    op.drop_table("assistant_faqs", if_exists=True)
