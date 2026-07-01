"""add wecom third party instance table

Revision ID: add_wecom_third_party_instance
Revises: 
Create Date: 2025-01-15 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision = 'add_wecom_third_party_instance'
down_revision = 'add_wechat_indexes_multi_account'  # 基于最新的迁移版本
branch_labels = None
depends_on = None


def upgrade():
    """创建企业微信第三方APIiPad设备表"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    # 检查表是否存在，不存在才创建
    table_created = False
    if 'wecom_third_party_instances' not in existing_tables:
        op.create_table(
            'wecom_third_party_instances',
            sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
            sa.Column('guid', sa.String(length=100), nullable=False, comment='iPad设备ID（UUID）'),
            sa.Column('device_name', sa.String(length=200), nullable=False, comment='设备名称'),
            sa.Column('device_type', sa.Integer(), nullable=True, server_default='1', comment='设备类型：1-ipad, 2-windows, 3-macOS, 4-android, 5-iOS'),
            sa.Column('license_code', sa.String(length=500), nullable=False, comment='运行实例授权码（格式：guid_encrypted_password）'),
            sa.Column('expire_time', sa.DateTime(), nullable=False, comment='过期时间'),
            sa.Column('status', sa.Integer(), nullable=True, server_default='0', comment='状态：-1=登录状态失效, 0=未登陆, 1=已扫码待确认, 2=登陆成功, 3=登陆失败, 4=用户取消登陆, 10=已扫码确认待检测6位验证码'),
            sa.Column('wecom_user_id', sa.String(length=100), nullable=True, comment='当前登录企业微信用户ID'),
            sa.Column('wecom_user_info', sa.JSON(), nullable=True, comment='企业微信用户详细信息（JSON）'),
            sa.Column('instance_data', sa.JSON(), nullable=True, comment='实例数据（JSON，存储服务器地址、回调地址等配置）'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True, comment='创建时间'),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True, comment='更新时间'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('guid'),
            comment='企业微信第三方API运行实例表'
        )
        table_created = True
    
    # 检查索引是否存在，不存在才创建（表存在时才检查索引）
    # 如果表刚创建，索引肯定不存在，直接创建；如果表已存在，需要检查索引
    if table_created or 'wecom_third_party_instances' in existing_tables:
        # 如果表已存在，检查现有索引
        if not table_created:
            existing_indexes = [idx['name'] for idx in inspector.get_indexes('wecom_third_party_instances')]
        else:
            existing_indexes = []
        
        if 'idx_wecom_instance_status' not in existing_indexes:
            op.create_index('idx_wecom_instance_status', 'wecom_third_party_instances', ['status'])
        
        if 'idx_wecom_instance_expire' not in existing_indexes:
            op.create_index('idx_wecom_instance_expire', 'wecom_third_party_instances', ['expire_time'])
        
        if 'ix_wecom_third_party_instances_guid' not in existing_indexes:
            op.create_index(op.f('ix_wecom_third_party_instances_guid'), 'wecom_third_party_instances', ['guid'], unique=True)


def downgrade():
    """删除企业微信第三方API运行实例表"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()
    
    # 检查表是否存在，存在才删除
    if 'wecom_third_party_instances' not in existing_tables:
        return
    
    # 检查索引是否存在，存在才删除
    existing_indexes = [idx['name'] for idx in inspector.get_indexes('wecom_third_party_instances')]
    
    if 'ix_wecom_third_party_instances_guid' in existing_indexes:
        op.drop_index(op.f('ix_wecom_third_party_instances_guid'), table_name='wecom_third_party_instances')
    
    if 'idx_wecom_instance_expire' in existing_indexes:
        op.drop_index('idx_wecom_instance_expire', table_name='wecom_third_party_instances')
    
    if 'idx_wecom_instance_status' in existing_indexes:
        op.drop_index('idx_wecom_instance_status', table_name='wecom_third_party_instances')
    
    # 删除表
    op.drop_table('wecom_third_party_instances')

