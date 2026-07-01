"""
认证服务
"""
from typing import Optional
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from models.user import User
from schemas.auth import Token, LoginResponse, UserProfile
from core.security import create_access_token, verify_token
from services.user_service import UserService
from config.settings import settings
from config.logging import api_logger


class AuthService:
    """认证业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.user_service = UserService(db)
    
    def login(self, username: str, password: str) -> Optional[LoginResponse]:
        """用户登录"""
        # 验证用户
        user = self.user_service.authenticate_user(username, password)
        if not user:
            return None
        
        # 生成访问令牌
        access_token = create_access_token(subject=user.username)
        
        # 构建令牌对象
        token = Token(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.jwt_access_token_expire_minutes * 60
        )
        
        # 构建用户信息
        user_profile = UserProfile(
            id=user.id,
            username=user.username,
            nickname=user.nickname,
            email=user.email,
            role=user.role,
            status=user.status,
            permissions=user.permissions or [],
            avatar=user.avatar,
            last_login=user.last_login,
            created_at=user.created_at.isoformat() if user.created_at else "",
            updated_at=user.updated_at.isoformat() if user.updated_at else ""
        )
        
        api_logger.info(f"用户登录: {username}")
        
        return LoginResponse(token=token, user=user_profile)
    
    def get_current_user(self, token: str) -> Optional[User]:
        """根据令牌获取当前用户"""
        username = verify_token(token)
        if not username:
            return None
        
        user = self.user_service.get_user_by_username(username)
        if not user or user.status != "active":
            return None
        
        return user
    
    def refresh_token(self, token: str) -> Optional[Token]:
        """刷新访问令牌"""
        user = self.get_current_user(token)
        if not user:
            return None
        
        # 生成新的访问令牌
        new_access_token = create_access_token(subject=user.username)
        
        return Token(
            access_token=new_access_token,
            token_type="bearer",
            expires_in=settings.jwt_access_token_expire_minutes * 60
        )
    
    def logout(self, user: User) -> bool:
        """用户登出"""
        # 这里可以实现令牌黑名单机制
        # 目前只记录日志
        api_logger.info(f"用户登出: {user.username}")
        return True
    
    def check_permission(self, user: User, permission: str) -> bool:
        """检查用户权限"""
        return self.user_service.check_user_permission(user, permission)
    
    def get_user_permissions(self, user: User) -> list[str]:
        """获取用户所有权限"""
        if not user or user.status != "active":
            return []
        
        # 管理员拥有所有权限
        if user.role == "admin":
            return ["*"]
        
        return user.permissions or []