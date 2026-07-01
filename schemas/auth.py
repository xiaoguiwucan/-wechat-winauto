"""
认证相关数据模式
"""
from typing import Optional, List
from pydantic import BaseModel, Field, EmailStr


class UserLogin(BaseModel):
    """用户登录请求"""
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=100, description="密码")
    activate_code: Optional[str] = Field(None, description="激活码（可选，服务器授权模式时使用）")


class Token(BaseModel):
    """令牌响应"""
    access_token: str = Field(..., description="访问令牌")
    token_type: str = Field(default="bearer", description="令牌类型")
    expires_in: int = Field(..., description="过期时间(秒)")


class TokenData(BaseModel):
    """令牌数据"""
    username: Optional[str] = None


class UserBase(BaseModel):
    """用户基础信息"""
    username: str = Field(..., description="用户名")
    nickname: str = Field(..., description="昵称")
    email: Optional[EmailStr] = Field(None, description="邮箱")
    role: str = Field(..., description="角色")
    status: str = Field(..., description="状态")


class UserCreate(UserBase):
    """创建用户"""
    password: str = Field(..., min_length=6, max_length=100, description="密码")
    permissions: Optional[List[str]] = Field(default=[], description="权限列表")


class UserUpdate(BaseModel):
    """更新用户"""
    nickname: Optional[str] = Field(None, description="昵称")
    email: Optional[EmailStr] = Field(None, description="邮箱")
    role: Optional[str] = Field(None, description="角色")
    status: Optional[str] = Field(None, description="状态")
    permissions: Optional[List[str]] = Field(None, description="权限列表")


class UserChangePassword(BaseModel):
    """修改密码"""
    old_password: str = Field(..., description="旧密码")
    new_password: str = Field(..., min_length=6, max_length=100, description="新密码")


class UserInDB(UserBase):
    """数据库中的用户信息"""
    id: int
    permissions: Optional[List[str]] = Field(default=[], description="权限列表")
    avatar: Optional[str] = Field(None, description="头像URL")
    last_login: Optional[str] = Field(None, description="最后登录时间")
    created_at: str = Field(..., description="创建时间")
    updated_at: str = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class UserProfile(UserInDB):
    """用户个人信息"""
    pass


class LoginResponse(BaseModel):
    """登录响应"""
    token: Token
    user: UserProfile