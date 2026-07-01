"""remove_reply_type_check_constraint

Revision ID: 635913188c4b
Revises: a0ccac7359fb
Create Date: 2025-10-29 14:40:36.996193

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '635913188c4b'
down_revision = '1cf4723bf5cf'  # 跳过同步迁移 53f8f1e1db19
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite doesn't support DROP CONSTRAINT, so we need to recreate the table
    # without the CHECK constraint
    
    # Create a new table without the CHECK constraint
    op.execute("""
        CREATE TABLE keywords_new (
            keyword VARCHAR(100) NOT NULL,
            match_type VARCHAR(11) NOT NULL,
            reply_type VARCHAR(8) NOT NULL,
            reply_content TEXT NOT NULL,
            priority INTEGER,
            is_case_sensitive BOOLEAN,
            enabled BOOLEAN,
            groups JSON,
            tags JSON,
            status VARCHAR(8) NOT NULL,
            hit_count INTEGER,
            last_hit_time DATETIME,
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id)
        )
    """)
    
    # Copy data from old table to new table
    op.execute("""
        INSERT INTO keywords_new 
        SELECT * FROM keywords
    """)
    
    # Drop the old table
    op.execute("DROP TABLE keywords")
    
    # Rename the new table
    op.execute("ALTER TABLE keywords_new RENAME TO keywords")


def downgrade() -> None:
    # Recreate the table with the original CHECK constraint (without 'action' type)
    op.execute("""
        CREATE TABLE keywords_old (
            keyword VARCHAR(100) NOT NULL,
            match_type VARCHAR(11) NOT NULL,
            reply_type VARCHAR(8) NOT NULL CHECK (reply_type IN ('text', 'image', 'link', 'template', 'combined')),
            reply_content TEXT NOT NULL,
            priority INTEGER,
            is_case_sensitive BOOLEAN,
            enabled BOOLEAN,
            groups JSON,
            tags JSON,
            status VARCHAR(8) NOT NULL,
            hit_count INTEGER,
            last_hit_time DATETIME,
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id)
        )
    """)
    
    # Copy data from current table to old table
    op.execute("""
        INSERT INTO keywords_old 
        SELECT * FROM keywords
    """)
    
    # Drop the current table
    op.execute("DROP TABLE keywords")
    
    # Rename the old table
    op.execute("ALTER TABLE keywords_old RENAME TO keywords")