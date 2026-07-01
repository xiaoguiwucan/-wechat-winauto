"""
数据库初始化
"""
import asyncio
import os
import sys
from sqlalchemy import text
from config.logging import db_logger
from .base import engine, Base, SessionLocal

# 导入所有模型以确保它们被注册
from models import *

# 初始化模型关系
from models import initialize_model_relationships


def get_resource_path(relative_path):
    """
    获取资源文件的绝对路径，兼容exe环境
    资源文件（如alembic.ini、migrations目录）在exe环境中位于临时解压目录
    
    Args:
        relative_path: 相对于backend目录的路径
        
    Returns:
        绝对路径
    """
    # 检测是否在exe环境中运行
    if getattr(sys, 'frozen', False):
        # PyInstaller打包后的exe环境
        # sys._MEIPASS是临时解压目录，资源文件在这里
        if hasattr(sys, '_MEIPASS'):
            base_path = sys._MEIPASS
        else:
            # 如果不在_MEIPASS中，使用exe所在目录
            base_path = os.path.dirname(sys.executable)
    else:
        # 正常Python环境，使用当前文件所在目录的父目录（backend目录）
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    return os.path.join(base_path, relative_path)


def get_data_path(relative_path):
    """
    获取数据文件的绝对路径，兼容exe环境
    数据文件（如数据库文件）应该保存在exe所在目录，而不是临时解压目录
    
    Args:
        relative_path: 相对于backend目录的路径（如'wxservice.db'）
        
    Returns:
        绝对路径
    """
    # 检测是否在exe环境中运行
    if getattr(sys, 'frozen', False):
        # PyInstaller打包后的exe环境
        # 数据文件应该保存在exe所在目录
        base_path = os.path.dirname(sys.executable)
    else:
        # 正常Python环境，使用当前文件所在目录的父目录（backend目录）
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    return os.path.join(base_path, relative_path)


def get_alembic_config():
    """
    获取Alembic配置，兼容exe环境
    
    Returns:
        Config: Alembic配置对象
    """
    from alembic.config import Config
    
    # 获取alembic.ini的路径
    alembic_cfg_path = get_resource_path('alembic.ini')
    
    # 创建Alembic配置
    alembic_cfg = Config(alembic_cfg_path)
    
    # 如果在exe环境中，需要手动设置script_location
    if getattr(sys, 'frozen', False):
        # 获取migrations目录的绝对路径
        migrations_path = get_resource_path('migrations')
        # 手动设置script_location
        alembic_cfg.set_main_option('script_location', migrations_path)
        db_logger.debug(f"Exe环境: 手动设置script_location为: {migrations_path}")
    
    return alembic_cfg


def _is_database_structurally_initialized() -> bool:
    """
    宽松检查：无 database.initialized 标记时，若表结构已就绪（alembic 在 head、关键表存在），
    则视为已初始化，避免对迁移/备份恢复的库重复执行 create_all。
    """
    try:
        import sqlite3
        alembic_cfg = get_alembic_config()
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(alembic_cfg)
        heads = script.get_revisions("head")
        if not heads:
            return False
        target_revision = heads[0].revision

        db_path = get_data_path("wxservice.db")
        if not os.path.exists(db_path):
            return False
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            )
            if not cursor.fetchone():
                return False
            cursor.execute("SELECT version_num FROM alembic_version")
            row = cursor.fetchone()
            if not row or row[0] != target_revision:
                return False
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
            )
            if not cursor.fetchone():
                return False
            return True
        finally:
            conn.close()
    except Exception as e:
        db_logger.debug(f"宽松初始化检查失败: {e}")
        return False


async def is_database_initialized() -> bool:
    """检查数据库是否已经初始化过（含标记存在或结构已就绪的宽松判断）"""
    try:
        from models.system_config import SystemConfig

        db = SessionLocal()
        try:
            result = db.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='system_configs'"
                )
            )
            if not result.fetchone():
                return False

            init_marker = (
                db.query(SystemConfig)
                .filter(SystemConfig.key == "database.initialized")
                .first()
            )
            if init_marker is not None:
                return True

            # 无标记但表结构已就绪（如仅用迁移建库或从备份恢复）→ 补写标记并视为已初始化
            if _is_database_structurally_initialized():
                db_logger.info(
                    "检测到数据库表结构已就绪但缺少初始化标记，补写标记并视为已初始化"
                )
                await mark_database_initialized()
                return True
            return False
        finally:
            db.close()

    except Exception as e:
        db_logger.error(f"检查数据库初始化状态失败: {e}")
        return False


async def mark_database_initialized():
    """标记数据库已初始化"""
    try:
        from models.system_config import SystemConfig
        from models.user import User
        
        db = SessionLocal()
        
        # 获取管理员用户ID（用于创建系统配置）
        admin_user = db.query(User).filter(User.username == "admin").first()
        admin_id = admin_user.id if admin_user else 1
        
        # 创建数据库初始化标记
        init_marker = SystemConfig(
            key="database.initialized",
            value=True,
            type="boolean",
            category="system",
            title="数据库初始化状态",
            description="标记数据库是否已经完成初始化",
            is_system=True,
            created_by=admin_id
        )
        
        db.add(init_marker)
        db.commit()
        db.close()
        
        db_logger.info("数据库初始化标记已创建")
        
    except Exception as e:
        db_logger.error(f"创建数据库初始化标记失败: {e}")
        raise


async def run_database_migrations():
    """运行数据库迁移"""
    try:
        from alembic import command
        import sqlite3
        from datetime import datetime
        
        db_logger.info("开始执行数据库迁移...")
        
        # 获取 Alembic 配置（兼容exe环境）
        alembic_cfg = get_alembic_config()
        
        # 检查数据库状态（数据库文件应该在exe所在目录）
        db_path = get_data_path('wxservice.db')
        
        try:
            # 检查 alembic_version 表是否存在
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            # 检查 alembic_version 表
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'")
            alembic_table_exists = cursor.fetchone() is not None
            
            # 检查是否有表存在（通过 create_all 创建的）
            cursor.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'")
            table_count = cursor.fetchone()[0]
            
            # 获取当前版本（在关闭连接之前）
            current_version = None
            if alembic_table_exists:
                try:
                    cursor.execute("SELECT version_num FROM alembic_version")
                    result = cursor.fetchone()
                    if result:
                        current_version = result[0]
                except Exception as e:
                    db_logger.warning(f"查询当前版本失败: {e}")
            
            conn.close()
            
            db_logger.info(f"数据库状态检查: alembic_version表存在={alembic_table_exists}, 其他表数量={table_count}, 当前版本={current_version}")
            
            # 情况1: alembic_version 表不存在，但有其他表（通过 create_all 创建）
            if not alembic_table_exists and table_count > 0:
                db_logger.info("检测到通过 create_all 创建的数据库，需要同步 Alembic 状态...")
                
                # 直接标记当前数据库为最新版本，不生成迁移
                # 因为表已经存在，不需要再创建，只需要同步版本状态
                command.stamp(alembic_cfg, "head")
                db_logger.info(f"已标记数据库为最新版本（表已存在，共{table_count}个表，跳过迁移生成）")
                return True
            
            # 情况2: 正常情况，直接执行迁移
            else:
                db_logger.info("执行标准迁移流程...")
                try:
                    # 先检查是否有多个 head
                    from alembic.script import ScriptDirectory
                    script = ScriptDirectory.from_config(alembic_cfg)
                    heads = script.get_revisions("head")
                    if len(heads) > 1:
                        db_logger.warning(f"检测到多个 head: {[h.revision for h in heads]}")
                        db_logger.warning("这可能导致迁移失败，需要创建合并迁移")

                    # 释放应用侧连接池，避免与 Alembic 争用同一 SQLite 文件导致长时间等待
                    engine.dispose()
                    command.upgrade(alembic_cfg, "head")
                    db_logger.info("数据库迁移执行完成")
                    return True
                except Exception as upgrade_error:
                    import traceback
                    db_logger.error(f"数据库迁移执行失败: {upgrade_error}")
                    db_logger.error(f"错误详情: {traceback.format_exc()}")
                    # 不直接 raise，让外层处理
                    raise
                
        except Exception as e:
            import traceback
            db_logger.warning(f"检查数据库状态失败: {e}")
            db_logger.warning(f"错误详情: {traceback.format_exc()}")
            # 尝试直接执行迁移
            try:
                engine.dispose()
                command.upgrade(alembic_cfg, "head")
                db_logger.info("数据库迁移执行完成")
                return True
            except Exception as e2:
                import traceback
                db_logger.error(f"直接迁移也失败: {e2}")
                db_logger.error(f"错误详情: {traceback.format_exc()}")
                db_logger.warning("将使用基本的表创建方式")
                return False
        
    except Exception as e:
        import traceback
        db_logger.error(f"数据库迁移执行失败: {e}")
        db_logger.error(f"错误详情: {traceback.format_exc()}")
        db_logger.warning("将使用基本的表创建方式")
        return False


async def init_database():
    """初始化数据库"""
    try:
        db_logger.info("开始初始化数据库...")
        
        # 确保所有模型都被导入和注册
        initialize_model_relationships()
        
        # 检查数据库文件是否存在（数据库文件应该在exe所在目录）
        db_path = get_data_path('wxservice.db')
        db_exists = os.path.exists(db_path)
        
        # 检查数据库连接
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            if result.fetchone():
                db_logger.info("数据库连接测试成功")
        
        # 检查数据库是否已经初始化过
        is_initialized = await is_database_initialized()
        
        # 如果数据库文件不存在或未初始化，则创建所有表
        if not db_exists or not is_initialized:
            if not db_exists:
                db_logger.info("数据库文件不存在，创建新数据库并初始化所有表...")
            else:
                db_logger.info("数据库文件存在但未初始化，初始化所有表...")
            
            Base.metadata.create_all(bind=engine)
            db_logger.info("所有表创建完成")
            
            # 标记数据库为最新版本
            try:
                # 获取 Alembic 配置（兼容exe环境）
                alembic_cfg = get_alembic_config()
                
                # 先检查是否有多个 head
                from alembic.script import ScriptDirectory
                script = ScriptDirectory.from_config(alembic_cfg)
                heads = script.get_revisions("head")
                
                # 确定目标版本号
                if len(heads) > 1:
                    db_logger.warning(f"检测到多个 head: {[h.revision for h in heads]}")
                    # 如果有多个 head，使用第一个（或者可以创建一个合并迁移）
                    target_revision = heads[0].revision
                    db_logger.info(f"使用第一个 head 作为目标版本: {target_revision}")
                else:
                    target_revision = heads[0].revision if heads else None
                    if target_revision:
                        db_logger.info(f"检测到 head 版本: {target_revision}")
                
                if target_revision:
                    # 确保 alembic_version 表存在并手动插入版本号
                    import sqlite3
                    conn_sqlite = sqlite3.connect(db_path)
                    cursor = conn_sqlite.cursor()
                    try:
                        # 创建表
                        cursor.execute("""
                            CREATE TABLE IF NOT EXISTS alembic_version (
                                version_num VARCHAR(32) NOT NULL,
                                CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
                            )
                        """)
                        conn_sqlite.commit()
                        db_logger.info("alembic_version 表已创建或已存在")
                        
                        # 检查是否已有版本号
                        cursor.execute("SELECT version_num FROM alembic_version")
                        existing_version = cursor.fetchone()
                        
                        if existing_version:
                            if existing_version[0] != target_revision:
                                # 更新版本号
                                cursor.execute("UPDATE alembic_version SET version_num = ?", (target_revision,))
                                conn_sqlite.commit()
                                db_logger.info(f"已更新数据库版本: {existing_version[0]} -> {target_revision}")
                            else:
                                db_logger.info(f"数据库版本已是最新: {target_revision}")
                        else:
                            # 插入版本号
                            cursor.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (target_revision,))
                            conn_sqlite.commit()
                            db_logger.info(f"已插入数据库版本: {target_revision}")
                        
                    except Exception as e:
                        db_logger.warning(f"设置数据库版本时出错: {e}")
                        import traceback
                        db_logger.warning(f"错误详情: {traceback.format_exc()}")
                    finally:
                        conn_sqlite.close()
                    
                    db_logger.info("已标记数据库为最新版本")
                else:
                    db_logger.warning("未找到有效的 head 版本，跳过版本标记")
            except Exception as e:
                import traceback
                db_logger.error(f"标记数据库版本失败: {e}")
                db_logger.error(f"错误详情: {traceback.format_exc()}")
                # 不抛出异常，允许继续执行
            
            # 初始化FTS5表
            try:
                from services.fts5_sync_service import fts5_sync_service
                fts5_sync_service.initialize_fts_tables()
                db_logger.info("FTS5表初始化完成")
            except Exception as e:
                db_logger.warning(f"FTS5表初始化失败: {e}")

            # 标记数据库已初始化
            await mark_database_initialized()
        else:
            db_logger.info("数据库已存在且已初始化，跳过表创建")
        
        db_logger.info("数据库初始化完成")
        
    except Exception as e:
        db_logger.error(f"数据库初始化失败: {e}")
        raise


async def create_default_data():
    """创建默认数据"""
    try:
        from database.base import SessionLocal
        from models.user import User
        from models.system_config import SystemConfig
        from models.faq import FAQCategory
        from models.product import ProductCategory
        from core.security import get_password_hash
        
        db = SessionLocal()
        
        # 创建默认用户和权限
        admin = db.query(User).filter(User.username == "admin").first()
        if not admin:
            # 基础权限
            base_permissions = [
                "user:read", "user:write", "user:delete",
                "group:read", "group:write", "group:delete"
            ]
            
            # FAQ权限
            faq_permissions = [
                "faq:read", "faq:write", "faq:delete"
            ]
            
            # 关键词权限
            keyword_permissions = [
                "keyword:read", "keyword:write", "keyword:delete"
            ]
            
            # 商品权限
            product_permissions = [
                "product:read", "product:write", "product:delete"
            ]
            
            # 微信权限
            wechat_permissions = [
                "wechat:read", "wechat:write", "wechat:delete"
            ]
            
            # LLM权限
            llm_permissions = [
                "llm:read", "llm:write", "llm:delete"
            ]
            
            # 消息处理权限
            message_permissions = [
                "message:read", "message:write", "message:process", "message:test"
            ]
            
            # 定时推送权限
            scheduled_task_permissions = [
                "scheduled_task:read", "scheduled_task:write", "scheduled_task:delete", 
                "scheduled_task:execute", "scheduled_task:admin"
            ]
            
            # 统计分析权限
            statistics_permissions = [
                "statistics:read", "statistics:write", "statistics:delete",
                "statistics:export", "statistics:admin"
            ]
            
            # 系统配置权限
            system_permissions = [
                "system:read", "system:write", "system:delete",
                "system:admin", "system:export", "system:backup", "system:restore"
            ]
            
            # 聊天配置管理权限
            group_permissions = [
                "group:read", "group:write", "group:delete", "group:admin", "group:export",
                "group_member:read", "group_member:write", "group_member:delete",
                "group_rule:read", "group_rule:write", "group_rule:delete", "group_rule:execute",
                "group_strategy:read", "group_strategy:write", "group_strategy:delete", "group_strategy:execute"
            ]
            
            # 用户管理权限
            user_management_permissions = [
                "user_management:read", "user_management:write", "user_management:delete", 
                "user_management:admin", "user_management:create", "user_management:update",
                "user_management:password_reset", "user_management:status_change", 
                "user_management:role_change", "user_management:batch_operation",
                "user_management:export", "user_management:import", "user_management:statistics",
                "user_management:activity_view", "user_management:security_view"
            ]
            
            # 管理员用户(所有权限)
            admin_permissions = ["*"]  # 或者具体列出所有权限
            
            admin_user = User(
                username="admin",
                password_hash=get_password_hash("admin123"),
                nickname="系统管理员",
                email="admin@wxservice.com",
                role="admin",
                status="active",
                permissions=admin_permissions
            )
            db.add(admin_user)
            db_logger.info("创建默认管理员用户: admin/admin123")
            
        # 创建操作员用户
        operator = db.query(User).filter(User.username == "operator").first()
        if not operator:
            operator_permissions = []
            operator_permissions.extend(base_permissions)
            operator_permissions.extend(faq_permissions)
            operator_permissions.extend(keyword_permissions)
            operator_permissions.extend(product_permissions)
            operator_permissions.extend(wechat_permissions)
            operator_permissions.extend(llm_permissions)
            operator_permissions.extend(message_permissions)
            operator_permissions.extend(scheduled_task_permissions)
            operator_permissions.extend(statistics_permissions)
            operator_permissions.extend(system_permissions)
            operator_permissions.extend(group_permissions)
            operator_permissions.extend(user_management_permissions)
            
            operator_user = User(
                username="operator",
                password_hash=get_password_hash("operator123"),
                nickname="系统操作员",
                email="operator@wxservice.com",
                role="operator",
                status="active",
                permissions=operator_permissions
            )
            db.add(operator_user)
            db_logger.info("创建默认操作员用户: operator/operator123")
        
        # 创建查看员用户
        viewer = db.query(User).filter(User.username == "viewer").first()
        if not viewer:
            viewer_permissions = [
                "faq:read", "keyword:read", "product:read", "wechat:read", "llm:read", "message:read",
                "scheduled_task:read", "statistics:read", "system:read",
                "group:read", "group_member:read", "group_rule:read", "group_strategy:read",
                "user_management:read", "user_management:activity_view"
            ]
            
            viewer_user = User(
                username="viewer",
                password_hash=get_password_hash("viewer123"),
                nickname="系统查看员",
                email="viewer@wxservice.com",
                role="viewer",
                status="active",
                permissions=viewer_permissions
            )
            db.add(viewer_user)
            db_logger.info("创建默认查看员用户: viewer/viewer123")
        
        # 创建默认系统配置
        default_configs = [
            {"key": "app.name", "value": "智能微信客服机器人系统", "title": "应用名称", "description": "应用名称", "category": "app", "type": "string"},
            {"key": "app.version", "value": "1.0.0", "title": "应用版本", "description": "应用版本", "category": "app", "type": "string"},
            {"key": "wechat.timeout", "value": "30", "title": "微信操作超时时间", "description": "微信操作超时时间(秒)", "category": "wechat", "type": "integer"},
            {"key": "wechat.monitor_all_groups", "value": "true", "title": "监听所有群组", "description": "监听所有的微信群和私聊", "category": "wechat", "type": "boolean"},
            {"key": "wechat.monitor_excluded_groups", "value": "[]", "title": "排除监听的群组", "description": "在monitor_all_groups为true的情况下，不监听这些聊天群", "category": "wechat", "type": "list"},
            {"key": "wechat.new_messages_polling_interval", "value": "15", "title": "轮询间隔", "description": "获取新消息的轮询间隔(秒)", "category": "wechat", "type": "integer"},
            {"key": "wechat.message_callback_url", "value": "", "title": "消息回调地址", "description": "收到个人微信消息时批量转发到该URL，留空则不转发", "category": "wechat", "type": "string"},
            {"key": "llm.fallback_threshold", "value": "0.8", "title": "LLM fallback阈值", "description": "LLM fallback阈值", "category": "llm", "type": "float"},
            {"key": "faq.similarity_threshold", "value": "0.7", "title": "FAQ相似度阈值", "description": "FAQ相似度阈值", "category": "faq", "type": "float"},
            {"key": "analytics.retention_days", "value": "90", "title": "数据保留天数", "description": "数据保留天数", "category": "analytics", "type": "integer"},
             
             # LLM配置
             {"key": "llm.enabled", "value": "true", "title": "启用大模型", "description": "是否启用大模型", "category": "llm", "type": "boolean"},
             {"key": "llm.default_provider", "value": "openai", "title": "默认LLM服务商", "description": "默认LLM服务商", "category": "llm", "type": "string"},
             {"key": "llm.max_tokens", "value": "2048", "title": "最大Token数", "description": "默认最大Token数", "category": "llm", "type": "integer"},
             {"key": "llm.temperature", "value": "0.3", "title": "温度参数", "description": "默认温度参数", "category": "llm", "type": "float"},
             {"key": "llm.request_timeout", "value": "30", "title": "请求超时时间", "description": "请求超时时间(秒)", "category": "llm", "type": "integer"},
             {"key": "llm.enable_fallback", "value": "true", "title": "启用fallback", "description": "是否启用fallback", "category": "llm", "type": "boolean"},
              
              # 消息处理配置
              {"key": "message.processing_strategy", "value": "smart", "title": "处理策略", "description": "默认处理策略", "category": "message", "type": "string"},
              {"key": "message.intent_threshold", "value": "0.7", "title": "意图识别阈值", "description": "意图识别阈值", "category": "message", "type": "float"},
              {"key": "message.response_threshold", "value": "0.6", "title": "回复置信度阈值", "description": "回复置信度阈值", "category": "message", "type": "float"},
              {"key": "message.enable_context", "value": "true", "title": "启用上下文", "description": "启用上下文", "category": "message", "type": "boolean"},
              {"key": "message.enable_learning", "value": "true", "title": "启用学习", "description": "启用学习", "category": "message", "type": "boolean"},
              {"key": "message.timeout_seconds", "value": "30", "title": "处理超时时间", "description": "处理超时时间", "category": "message", "type": "integer"},
              {"key": "message.fallback_to_human", "value": "true", "title": "回退到人工", "description": "回退到人工", "category": "message", "type": "boolean"},
          ]
        
        for config_data in default_configs:
            existing = db.query(SystemConfig).filter(SystemConfig.key == config_data["key"]).first()
            if not existing:
                config = SystemConfig(**config_data, created_by=1)  # admin user ID
                db.add(config)
        
        # 创建默认FAQ分类
        default_faq_categories = [
            {"name": "物流配送", "description": "关于发货、配送时间、快递公司等问题"},
            {"name": "售后服务", "description": "关于退货、换货、维修等售后问题"},
            {"name": "产品咨询", "description": "关于产品功能、参数、使用方法等问题"},
            {"name": "支付相关", "description": "关于支付方式、优惠券、发票等问题"},
            {"name": "账户管理", "description": "关于注册、登录、密码重置等账户问题"},
        ]
        
        for cat_data in default_faq_categories:
            existing = db.query(FAQCategory).filter(FAQCategory.name == cat_data["name"]).first()
            if not existing:
                category = FAQCategory(**cat_data)
                db.add(category)
        
        # 创建默认商品分类
        default_product_categories = [
            {"name": "电子产品", "description": "手机、电脑、平板等电子设备"},
            {"name": "服装鞋帽", "description": "男装、女装、鞋子、帽子等"},
            {"name": "美妆护肤", "description": "化妆品、护肤品、香水等"},
            {"name": "家居用品", "description": "家具、装饰品、生活用品等"},
            {"name": "食品保健", "description": "食品、保健品、营养品等"},
        ]
        
        for cat_data in default_product_categories:
            existing = db.query(ProductCategory).filter(ProductCategory.name == cat_data["name"]).first()
            if not existing:
                category = ProductCategory(**cat_data)
                db.add(category)
        
        db.commit()
        db.close()
        db_logger.info("默认数据创建完成")
        
        # 创建示例数据
        from database.seed_data import create_all_sample_data
        create_all_sample_data()
        
    except Exception as e:
        db_logger.error(f"创建默认数据失败: {e}")
        if 'db' in locals():
            db.rollback()
            db.close()


async def reset_database():
    """重置数据库(删除所有表并重新创建)"""
    try:
        db_logger.warning("开始重置数据库...")
        
        # 删除所有表
        Base.metadata.drop_all(bind=engine)
        db_logger.info("删除所有表完成")
        
        # 重新创建表
        await init_database()
        
        # 创建默认数据
        await create_default_data()
        
        db_logger.info("数据库重置完成")
        
    except Exception as e:
        db_logger.error(f"数据库重置失败: {e}")
        raise


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "reset":
        # 重置数据库
        asyncio.run(reset_database())
    else:
        # 正常初始化
        asyncio.run(init_database())
        asyncio.run(create_default_data())