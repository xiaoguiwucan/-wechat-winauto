"""
认证相关API路由
"""
import time
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database.base import get_db
from schemas.auth import (
    UserLogin, LoginResponse, UserProfile, UserChangePassword,
    UserCreate, UserUpdate, UserInDB
)
from services.auth_service import AuthService
from services.user_service import UserService
from core.dependencies import (
    get_current_active_user, require_admin, require_user_read,
    require_user_write, require_user_delete
)
from models.user import User
from utils.response import success_response, error_response, pagination_response
from config.logging import api_logger
from config.license_mode import LICENSE_MODE
from core.server_license_manager import (
    ServerLicenseManager,
    is_heartbeat_401_session_invalid,
    extract_expires_from_activate_response,
)
from core.license_status import (
    set_server_license_valid,
    set_server_license_expiry,
    get_server_license_valid,
    get_server_license_expiry,
)
from utils.config_manager import get_config_manager

router = APIRouter()


def _format_server_expiry_display(iso_s: Optional[str]) -> Optional[str]:
    """将 SDK/服务器返回的 ISO 时间转为本地可读字符串。"""
    if not iso_s or not str(iso_s).strip():
        return None
    s = str(iso_s).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(iso_s).strip()


@router.post("/login", response_model=dict, summary="用户登录")
async def login(
    user_credentials: UserLogin,
    db: Session = Depends(get_db)
):
    """
    用户登录接口
    
    - **username**: 用户名
    - **password**: 密码
    - **activate_code**: 激活码（可选，服务器授权模式时使用）
    """
    auth_service = AuthService(db)
    
    login_result = auth_service.login(
        username=user_credentials.username,
        password=user_credentials.password
    )
    
    if not login_result:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误"
        )
    
    # 在 server license mode 下验证激活码
    if LICENSE_MODE == 'server':
        try:
            license_manager = ServerLicenseManager()
            config_manager = get_config_manager(db)
            device_id = license_manager.get_machine_id()
            
            # 获取激活码：优先使用前端传入的，否则从配置读取
            activate_code = None
            if user_credentials.activate_code and user_credentials.activate_code.strip():
                # 前端提供了激活码，保存到配置
                activate_code = user_credentials.activate_code.strip()
                config_manager.set_config(
                    key='server_license.activate_code',
                    value=activate_code,
                    user_id=login_result.user.id,
                    reason="用户登录时提供激活码"
                )
                api_logger.info(f"[服务器授权] 保存新激活码，用户: {user_credentials.username}")
            else:
                # 前端没有提供激活码，从配置读取
                activate_code = config_manager.get_config('server_license.activate_code')
            
            # 检查是否有激活码
            if not activate_code:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="服务器授权模式需要激活码，请提供激活码"
                )
            
            # 验证激活码
            if user_credentials.activate_code and user_credentials.activate_code.strip():
                # 前端提供了激活码，使用 activate_license() 验证（激活）
                success, message, response_data = license_manager.activate_license(
                    device_id=device_id,
                    activate_code=activate_code
                )
                if not success:
                    api_logger.error(f"[服务器授权] 激活码激活失败: {message}")
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"激活码验证失败: {message}"
                    )
                # 新码激活成功时持久化 session_token，供后续心跳使用
                if response_data and response_data.get("session_token"):
                    config_manager.set_config(
                        key="server_license.session_token",
                        value=response_data["session_token"],
                        user_id=login_result.user.id,
                        reason="新激活码激活成功，保存会话令牌",
                    )
                # 激活成功，更新授权状态
                set_server_license_valid(True, "登录时激活码激活成功")
                set_server_license_expiry(extract_expires_from_activate_response(response_data))
                api_logger.info(f"[服务器授权] 激活码激活成功: {message}")
            else:
                # 前端没有提供激活码，使用 verify_license_status() 验证（使用保存的激活码）
                session_token = config_manager.get_config("server_license.session_token")
                valid, status_code, message, used_new_sdk, srv_exp = license_manager.verify_license_status(
                    device_id=device_id,
                    activate_code=activate_code,
                    session_token=session_token,
                )
                if not valid or status_code != "SC":
                    if status_code in ("E1", "E2", "E3", "E4"):
                        error_msg = f"激活码验证失败: {message}"
                        if status_code:
                            error_msg += f" (状态码: {status_code})"
                        api_logger.error(f"[服务器授权] {error_msg}")
                        set_server_license_valid(False, error_msg)
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail=error_msg
                        )
                    if is_heartbeat_401_session_invalid(message, used_new_sdk):
                        success, reactivate_msg, response_data = license_manager.activate_license(
                            device_id=device_id,
                            activate_code=activate_code,
                        )
                        if success and response_data and response_data.get("session_token"):
                            config_manager.set_config(
                                key="server_license.session_token",
                                value=response_data["session_token"],
                                user_id=login_result.user.id,
                                reason="登录时 Token 过期自动重新激活",
                            )
                            set_server_license_valid(True, "登录时 Token 过期已重新激活")
                            set_server_license_expiry(extract_expires_from_activate_response(response_data))
                            api_logger.info("[服务器授权] 登录时 Token 过期已自动重新激活")
                        else:
                            error_msg = f"激活码验证失败: {reactivate_msg}"
                            api_logger.error(f"[服务器授权] {error_msg}")
                            set_server_license_valid(False, error_msg)
                            raise HTTPException(
                                status_code=status.HTTP_403_FORBIDDEN,
                                detail=error_msg
                            )
                    else:
                        error_msg = f"激活码验证失败: {message}"
                        if status_code:
                            error_msg += f" (状态码: {status_code})"
                        api_logger.error(f"[服务器授权] {error_msg}")
                        set_server_license_valid(False, error_msg)
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail=error_msg
                        )
                else:
                    # 验证成功，更新授权状态
                    set_server_license_valid(True, "登录时激活码验证成功")
                    if srv_exp:
                        set_server_license_expiry(srv_exp)
                    api_logger.info(f"[服务器授权] 激活码验证成功: {message}")
                
        except HTTPException:
            # 重新抛出 HTTP 异常
            raise
        except Exception as e:
            # 其他异常，记录日志并返回错误
            api_logger.error(f"[服务器授权] 激活码验证时发生错误: {str(e)}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"激活码验证失败: {str(e)}"
            )
    
    return success_response(
        data=login_result.dict(),
        message="登录成功"
    )


@router.post("/logout", response_model=dict, summary="用户登出")
async def logout(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    用户登出接口
    """
    auth_service = AuthService(db)
    auth_service.logout(current_user)
    
    return success_response(message="登出成功")


@router.get("/profile", response_model=dict, summary="获取当前用户信息")
async def get_profile(
    current_user: User = Depends(get_current_active_user)
):
    """
    获取当前登录用户的个人信息
    """
    user_profile = UserProfile(
        id=current_user.id,
        username=current_user.username,
        nickname=current_user.nickname,
        email=current_user.email,
        role=current_user.role,
        status=current_user.status,
        permissions=current_user.permissions or [],
        avatar=current_user.avatar,
        last_login=current_user.last_login,
        created_at=current_user.created_at.isoformat() if current_user.created_at else "",
        updated_at=current_user.updated_at.isoformat() if current_user.updated_at else ""
    )
    
    return success_response(
        data=user_profile.dict(),
        message="获取用户信息成功"
    )


@router.get("/license-summary", response_model=dict, summary="软件授权摘要")
async def get_license_summary(current_user: User = Depends(get_current_active_user)):
    """供管理端欢迎页等展示：本地注册表授权或服务器授权模式下的到期时间与有效性。"""
    if LICENSE_MODE == "server":
        raw = get_server_license_expiry()
        data = {
            "mode": "server",
            "valid": get_server_license_valid(),
            "expires_at_raw": raw,
            "expires_at_display": _format_server_expiry_display(raw),
            "has_precise_expiry": bool(raw),
            "expiry_time": None,
            "remaining_days": None,
            "remaining_hours": None,
        }
        return success_response(data=data, message="ok")

    try:
        from core.license_manager import LicenseManager
    except ImportError:
        return success_response(
            data={
                "mode": "none",
                "valid": True,
                "expires_at_raw": None,
                "expires_at_display": None,
                "has_precise_expiry": False,
                "expiry_time": None,
                "remaining_days": None,
                "remaining_hours": None,
            },
            message="授权模块不可用",
        )

    info = LicenseManager().get_license_info()
    if not info:
        return success_response(
            data={
                "mode": "local",
                "valid": False,
                "expires_at_raw": None,
                "expires_at_display": None,
                "has_precise_expiry": False,
                "expiry_time": None,
                "remaining_days": None,
                "remaining_hours": None,
            },
            message="ok",
        )

    exp_unix = float(info.get("expiry_time") or 0)
    display = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp_unix)) if exp_unix else None
    return success_response(
        data={
            "mode": "local",
            "valid": not info.get("is_expired", True),
            "expires_at_raw": None,
            "expires_at_display": display,
            "has_precise_expiry": True,
            "expiry_time": exp_unix,
            "remaining_days": info.get("remaining_days"),
            "remaining_hours": info.get("remaining_hours"),
        },
        message="ok",
    )


@router.put("/profile", response_model=dict, summary="更新当前用户信息")
async def update_profile(
    user_data: UserUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    更新当前登录用户的个人信息
    
    - **nickname**: 昵称
    - **email**: 邮箱
    """
    user_service = UserService(db)
    
    try:
        # 只允许更新特定字段
        update_data = UserUpdate(
            nickname=user_data.nickname,
            email=user_data.email
        )
        
        updated_user = user_service.update_user(current_user.id, update_data)
        if not updated_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        user_profile = UserProfile(
            id=updated_user.id,
            username=updated_user.username,
            nickname=updated_user.nickname,
            email=updated_user.email,
            role=updated_user.role,
            status=updated_user.status,
            permissions=updated_user.permissions or [],
            avatar=updated_user.avatar,
            last_login=updated_user.last_login,
            created_at=updated_user.created_at.isoformat() if updated_user.created_at else "",
            updated_at=updated_user.updated_at.isoformat() if updated_user.updated_at else ""
        )
        
        return success_response(
            data=user_profile.dict(),
            message="用户信息更新成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/change-password", response_model=dict, summary="修改密码")
async def change_password(
    password_data: UserChangePassword,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    修改当前用户密码
    
    - **old_password**: 旧密码
    - **new_password**: 新密码
    """
    user_service = UserService(db)
    
    try:
        success = user_service.change_password(current_user.id, password_data)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        return success_response(message="密码修改成功")
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/permissions", response_model=dict, summary="获取当前用户权限")
async def get_permissions(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    获取当前用户的所有权限
    """
    auth_service = AuthService(db)
    permissions = auth_service.get_user_permissions(current_user)
    
    return success_response(
        data={"permissions": permissions},
        message="获取权限列表成功"
    )


# 用户管理相关接口(需要管理员权限)

@router.get("/users", response_model=dict, summary="获取用户列表")
async def get_users(
    page: int = 1,
    page_size: int = 10,
    role: str = None,
    status: str = None,
    keyword: str = None,
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取用户列表(需要用户读取权限)
    
    - **page**: 页码
    - **page_size**: 每页大小
    - **role**: 角色过滤
    - **status**: 状态过滤
    - **keyword**: 关键词搜索
    """
    user_service = UserService(db)
    
    skip = (page - 1) * page_size
    users, total = user_service.get_users(
        skip=skip,
        limit=page_size,
        role=role,
        status=status,
        keyword=keyword
    )
    
    # 转换为响应格式
    user_list = []
    for user in users:
        user_dict = UserInDB(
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
        ).dict()
        user_list.append(user_dict)
    
    return pagination_response(
        list_data=user_list,
        total=total,
        page=page,
        page_size=page_size
    )


@router.post("/users", response_model=dict, summary="创建用户")
async def create_user(
    user_data: UserCreate,
    current_user: User = Depends(require_user_write),
    db: Session = Depends(get_db)
):
    """
    创建新用户(需要用户写入权限)
    """
    user_service = UserService(db)
    
    try:
        new_user = user_service.create_user(user_data)
        
        user_dict = UserInDB(
            id=new_user.id,
            username=new_user.username,
            nickname=new_user.nickname,
            email=new_user.email,
            role=new_user.role,
            status=new_user.status,
            permissions=new_user.permissions or [],
            avatar=new_user.avatar,
            last_login=new_user.last_login,
            created_at=new_user.created_at.isoformat() if new_user.created_at else "",
            updated_at=new_user.updated_at.isoformat() if new_user.updated_at else ""
        ).dict()
        
        return success_response(
            data=user_dict,
            message="用户创建成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.put("/users/{user_id}", response_model=dict, summary="更新用户")
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    current_user: User = Depends(require_user_write),
    db: Session = Depends(get_db)
):
    """
    更新用户信息(需要用户写入权限)
    """
    user_service = UserService(db)
    
    try:
        updated_user = user_service.update_user(user_id, user_data)
        if not updated_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        user_dict = UserInDB(
            id=updated_user.id,
            username=updated_user.username,
            nickname=updated_user.nickname,
            email=updated_user.email,
            role=updated_user.role,
            status=updated_user.status,
            permissions=updated_user.permissions or [],
            avatar=updated_user.avatar,
            last_login=updated_user.last_login,
            created_at=updated_user.created_at.isoformat() if updated_user.created_at else "",
            updated_at=updated_user.updated_at.isoformat() if updated_user.updated_at else ""
        ).dict()
        
        return success_response(
            data=user_dict,
            message="用户信息更新成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.delete("/users/{user_id}", response_model=dict, summary="删除用户")
async def delete_user(
    user_id: int,
    current_user: User = Depends(require_user_delete),
    db: Session = Depends(get_db)
):
    """
    删除用户(需要用户删除权限)
    """
    # 不能删除自己
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不能删除自己"
        )
    
    user_service = UserService(db)
    success = user_service.delete_user(user_id)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在"
        )
    
    return success_response(message="用户删除成功")


@router.post("/users/{user_id}/reset-password", response_model=dict, summary="重置用户密码")
async def reset_user_password(
    user_id: int,
    new_password: str,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    重置用户密码(需要管理员权限)
    """
    user_service = UserService(db)
    success = user_service.reset_password(user_id, new_password)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在"
        )
    
    return success_response(message="密码重置成功")