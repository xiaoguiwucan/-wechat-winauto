"""make_broadcast_config_id_nullable

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2025-12-03 17:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b2c3d4e5f6a7'
down_revision = 'ec85d9fd609a'  # 修改：调整顺序，a1b2c3d4e5f6 移到前面
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    将 broadcast_message_queue 表的 broadcast_config_id 字段从 NOT NULL 改为允许 NULL
    以支持外部API消息（没有对应的BroadcastConfig）
    
    由于 SQLite 不支持直接修改列的约束，需要重建表
    """
    # 检查表是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'broadcast_message_queue' not in existing_tables:
        return
    
    # 检查字段是否已经是nullable（通过检查表结构）
    columns = inspector.get_columns('broadcast_message_queue')
    broadcast_config_id_col = next((col for col in columns if col['name'] == 'broadcast_config_id'), None)
    
    # 如果字段已经是nullable，跳过迁移
    if broadcast_config_id_col and broadcast_config_id_col.get('nullable', False):
        return
    
    # SQLite 不支持直接修改列约束，需要重建表
    # 1. 创建新表，broadcast_config_id 字段改为 nullable=True
    op.execute("""
        CREATE TABLE broadcast_message_queue_new (
            schedule_id INTEGER NOT NULL,
            broadcast_config_id INTEGER,
            message_type VARCHAR(20) NOT NULL,
            message_content TEXT NOT NULL,
            target_groups JSON NOT NULL,
            status VARCHAR(20) DEFAULT 'pending',
            priority INTEGER DEFAULT 0,
            scheduled_time DATETIME NOT NULL,
            started_at DATETIME,
            completed_at DATETIME,
            result JSON,
            error_message TEXT,
            retry_count INTEGER DEFAULT 0,
            max_retries INTEGER DEFAULT 3,
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id),
            FOREIGN KEY (broadcast_config_id) REFERENCES broadcast_configs(id)
        )
    """)
    
    # 2. 复制数据
    op.execute("""
        INSERT INTO broadcast_message_queue_new 
        SELECT 
            schedule_id,
            broadcast_config_id,
            message_type,
            message_content,
            target_groups,
            status,
            priority,
            scheduled_time,
            started_at,
            completed_at,
            result,
            error_message,
            retry_count,
            max_retries,
            id,
            created_at,
            updated_at
        FROM broadcast_message_queue
    """)
    
    # 3. 删除旧表
    op.execute("DROP TABLE broadcast_message_queue")
    
    # 4. 重命名新表
    op.execute("ALTER TABLE broadcast_message_queue_new RENAME TO broadcast_message_queue")
    
    # 5. 重建索引
    op.create_index('idx_queue_config', 'broadcast_message_queue', ['broadcast_config_id'], unique=False)
    op.create_index('idx_queue_status', 'broadcast_message_queue', ['status'], unique=False)
    op.create_index('idx_queue_priority', 'broadcast_message_queue', ['priority'], unique=False)
    op.create_index('idx_queue_scheduled_time', 'broadcast_message_queue', ['scheduled_time'], unique=False)


def downgrade() -> None:
    """
    将 broadcast_message_queue 表的 broadcast_config_id 字段从允许 NULL 改回 NOT NULL
    """
    # 检查表是否存在
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    if 'broadcast_message_queue' not in existing_tables:
        return
    
    # 1. 创建新表，broadcast_config_id 字段改为 nullable=False
    op.execute("""
        CREATE TABLE broadcast_message_queue_old (
            schedule_id INTEGER NOT NULL,
            broadcast_config_id INTEGER NOT NULL,
            message_type VARCHAR(20) NOT NULL,
            message_content TEXT NOT NULL,
            target_groups JSON NOT NULL,
            status VARCHAR(20) DEFAULT 'pending',
            priority INTEGER DEFAULT 0,
            scheduled_time DATETIME NOT NULL,
            started_at DATETIME,
            completed_at DATETIME,
            result JSON,
            error_message TEXT,
            retry_count INTEGER DEFAULT 0,
            max_retries INTEGER DEFAULT 3,
            id INTEGER NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id),
            FOREIGN KEY (broadcast_config_id) REFERENCES broadcast_configs(id)
        )
    """)
    
    # 2. 复制数据（过滤掉 broadcast_config_id 为 NULL 的记录）
    op.execute("""
        INSERT INTO broadcast_message_queue_old 
        SELECT 
            schedule_id,
            broadcast_config_id,
            message_type,
            message_content,
            target_groups,
            status,
            priority,
            scheduled_time,
            started_at,
            completed_at,
            result,
            error_message,
            retry_count,
            max_retries,
            id,
            created_at,
            updated_at
        FROM broadcast_message_queue
        WHERE broadcast_config_id IS NOT NULL
    """)
    
    # 3. 删除当前表
    op.execute("DROP TABLE broadcast_message_queue")
    
    # 4. 重命名旧表
    op.execute("ALTER TABLE broadcast_message_queue_old RENAME TO broadcast_message_queue")
    
    # 5. 重建索引
    op.create_index('idx_queue_config', 'broadcast_message_queue', ['broadcast_config_id'], unique=False)
    op.create_index('idx_queue_status', 'broadcast_message_queue', ['status'], unique=False)
    op.create_index('idx_queue_priority', 'broadcast_message_queue', ['priority'], unique=False)
    op.create_index('idx_queue_scheduled_time', 'broadcast_message_queue', ['scheduled_time'], unique=False)

