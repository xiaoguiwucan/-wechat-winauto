"""
用户数据模型
"""
from sqlalchemy import Column, String, Text, Enum as SQLEnum
from sqlalchemy.dialects.sqlite import JSON
from .base import BaseModel


class User(BaseModel):
    """用户模型"""
    __tablename__ = "users"
    
    username = Column(String(50), unique=True, nullable=False, index=True, comment="用户名")
    password_hash = Column(String(255), nullable=False, comment="密码哈希")
    nickname = Column(String(100), nullable=False, comment="昵称")
    email = Column(String(100), unique=True, nullable=True, index=True, comment="邮箱")
    avatar = Column(String(255), nullable=True, comment="头像URL")
    role = Column(
        SQLEnum("admin", "operator", "viewer", name="user_role"), 
        default="viewer", 
        nullable=False, 
        comment="用户角色"
    )
    status = Column(
        SQLEnum("active", "inactive", name="user_status"), 
        default="active", 
        nullable=False, 
        comment="用户状态"
    )
    permissions = Column(JSON, nullable=True, comment="权限列表")
    last_login = Column(String(30), nullable=True, comment="最后登录时间")
    
    def __repr__(self) -> str:
        return f"<User(id={self.id}, username={self.username}, role={self.role})>"