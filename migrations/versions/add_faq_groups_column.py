"""Add groups column to faqs table

Revision ID: add_faq_groups
Revises: c3d4e5f6a7b8
Create Date: 2025-03-12

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

revision = 'add_faq_groups'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'faqs',
        sa.Column('groups', sqlite.JSON(), nullable=True, comment='适用群组列表')
    )


def downgrade() -> None:
    op.drop_column('faqs', 'groups')
