"""
用户服务
"""
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from datetime import datetime

from models.user import User
from schemas.auth import UserCreate, UserUpdate, UserChangePassword
from core.security import get_password_hash, verify_password
from database.repository import BaseRepository
from config.logging import api_logger


class UserRepository(BaseRepository[User]):
    """用户数据访问层"""
    
    def get_by_username(self, username: str) -> Optional[User]:
        """根据用户名获取用户"""
        return self.db.query(User).filter(User.username == username).first()
    
    def get_by_email(self, email: str) -> Optional[User]:
        """根据邮箱获取用户"""
        return self.db.query(User).filter(User.email == email).first()
    
    def is_username_taken(self, username: str, exclude_id: Optional[int] = None) -> bool:
        """检查用户名是否被占用"""
        query = self.db.query(User).filter(User.username == username)
        if exclude_id:
            query = query.filter(User.id != exclude_id)
        return query.first() is not None
    
    def is_email_taken(self, email: str, exclude_id: Optional[int] = None) -> bool:
        """检查邮箱是否被占用"""
        if not email:
            return False
        query = self.db.query(User).filter(User.email == email)
        if exclude_id:
            query = query.filter(User.id != exclude_id)
        return query.first() is not None
    
    def get_active_users(self, skip: int = 0, limit: int = 100) -> List[User]:
        """获取活跃用户列表"""
        return self.db.query(User).filter(
            User.status == "active"
        ).offset(skip).limit(limit).all()


class UserService:
    """用户业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.user_repo = UserRepository(User, db)
    
    def get_user_by_id(self, user_id: int) -> Optional[User]:
        """根据ID获取用户"""
        return self.user_repo.get(user_id)
    
    def get_user_by_username(self, username: str) -> Optional[User]:
        """根据用户名获取用户"""
        return self.user_repo.get_by_username(username)
    
    def get_user_by_email(self, email: str) -> Optional[User]:
        """根据邮箱获取用户"""
        return self.user_repo.get_by_email(email)
    
    def authenticate_user(self, username: str, password: str) -> Optional[User]:
        """验证用户登录"""
        user = self.get_user_by_username(username)
        if not user:
            api_logger.warning(f"用户名不存在: {username}")
            return None
        
        if user.status != "active":
            api_logger.warning(f"用户状态异常: {username} - {user.status}")
            return None
        
        if not verify_password(password, user.password_hash):
            api_logger.warning(f"密码错误: {username}")
            return None
        
        # 更新最后登录时间
        user.last_login = datetime.now().isoformat()
        self.db.commit()
        
        api_logger.info(f"用户登录成功: {username}")
        return user
    
    def create_user(self, user_data: UserCreate) -> User:
        """创建用户"""
        # 检查用户名是否重复
        if self.user_repo.is_username_taken(user_data.username):
            raise ValueError(f"用户名已存在: {user_data.username}")
        
        # 检查邮箱是否重复
        if user_data.email and self.user_repo.is_email_taken(user_data.email):
            raise ValueError(f"邮箱已存在: {user_data.email}")
        
        # 创建用户数据
        user_dict = user_data.dict(exclude={"password"})
        user_dict["password_hash"] = get_password_hash(user_data.password)
        
        user = self.user_repo.create(user_dict)
        api_logger.info(f"用户创建成功: {user.username}")
        return user
    
    def update_user(self, user_id: int, user_data: UserUpdate) -> Optional[User]:
        """更新用户信息"""
        user = self.user_repo.get(user_id)
        if not user:
            return None
        
        # 检查用户名是否重复
        if user_data.username and self.user_repo.is_username_taken(
            user_data.username, exclude_id=user_id
        ):
            raise ValueError(f"用户名已存在: {user_data.username}")
        
        # 检查邮箱是否重复
        if user_data.email and self.user_repo.is_email_taken(
            user_data.email, exclude_id=user_id
        ):
            raise ValueError(f"邮箱已存在: {user_data.email}")
        
        # 更新用户数据
        update_data = user_data.dict(exclude_unset=True)
        updated_user = self.user_repo.update(user, update_data)
        
        api_logger.info(f"用户信息更新: {user.username}")
        return updated_user
    
    def change_password(self, user_id: int, password_data: UserChangePassword) -> bool:
        """修改用户密码"""
        user = self.user_repo.get(user_id)
        if not user:
            return False
        
        # 验证旧密码
        if not verify_password(password_data.old_password, user.password_hash):
            raise ValueError("旧密码错误")
        
        # 更新密码
        user.password_hash = get_password_hash(password_data.new_password)
        self.db.commit()
        
        api_logger.info(f"用户密码修改: {user.username}")
        return True
    
    def delete_user(self, user_id: int) -> bool:
        """删除用户(软删除)"""
        user = self.user_repo.get(user_id)
        if not user:
            return False
        
        # 软删除 - 设置状态为inactive
        user.status = "inactive"
        self.db.commit()
        
        api_logger.info(f"用户删除: {user.username}")
        return True
    
    def get_users(
        self,
        skip: int = 0,
        limit: int = 100,
        role: Optional[str] = None,
        status: Optional[str] = None,
        keyword: Optional[str] = None
    ) -> tuple[List[User], int]:
        """获取用户列表"""
        filters = {}
        if role:
            filters["role"] = role
        if status:
            filters["status"] = status
        
        if keyword:
            # 使用搜索功能
            users = self.user_repo.search(
                search_fields=["username", "nickname", "email"],
                search_term=keyword,
                skip=skip,
                limit=limit
            )
            total = len(users)  # 搜索结果的近似总数
        else:
            users = self.user_repo.get_multi(
                skip=skip,
                limit=limit,
                filters=filters,
                order_by="-created_at"
            )
            total = self.user_repo.count(filters=filters)
        
        return users, total
    
    def reset_password(self, user_id: int, new_password: str) -> bool:
        """重置用户密码(管理员操作)"""
        user = self.user_repo.get(user_id)
        if not user:
            return False
        
        user.password_hash = get_password_hash(new_password)
        self.db.commit()
        
        api_logger.info(f"管理员重置密码: {user.username}")
        return True
    
    def check_user_permission(self, user: User, permission: str) -> bool:
        """检查用户权限"""
        if not user or user.status != "active":
            return False
        
        # 管理员拥有所有权限
        if user.role == "admin":
            return True
        
        # 检查具体权限
        if user.permissions:
            if "*" in user.permissions:  # 通配符权限
                return True
            if permission in user.permissions:
                return True
            
            # 检查模块权限 (例如: faq:read, faq:*)
            module = permission.split(":")[0] if ":" in permission else permission
            if f"{module}:*" in user.permissions:
                return True
        
        return False