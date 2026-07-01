"""add assistant faq fts5 table

Revision ID: 20260319_add_assistant_faq_fts5
Revises: 20260319_add_assistant_faqs
Create Date: 2026-03-19
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "20260319_add_assistant_faq_fts5"
down_revision = "20260319_add_assistant_faqs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS assistant_faq_fts5 USING fts5(
            id UNINDEXED,
            question,
            answer,
            keywords,
            prefix='2 3',
            tokenize='unicode61 remove_diacritics 1'
        )
        """
    )
    # 清空后重建，避免表已存在时重复 INSERT（如由服务层提前建过 FTS）
    op.execute("DELETE FROM assistant_faq_fts5")
    op.execute(
        """
        INSERT INTO assistant_faq_fts5 (id, question, answer, keywords)
        SELECT id, question, answer, COALESCE(CAST(keywords AS TEXT), '[]')
        FROM assistant_faqs
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS assistant_faq_fts5")
