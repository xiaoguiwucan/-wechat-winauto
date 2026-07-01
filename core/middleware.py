"""
中间件
"""
import time
import json
from typing import Callable
from fastapi import Request, Response, HTTPException, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from config.logging import api_logger
from utils.response import error_response


class AuthMiddleware(BaseHTTPMiddleware):
    """认证中间件"""
    
    def __init__(self, app, exclude_paths: list = None):
        super().__init__(app)
        # 不需要认证的路径
        self.exclude_paths = exclude_paths or [
            "/",
            "/health", 
            "/docs",
            "/redoc",
            "/openapi.json",
            "/api/v1/auth/login",
            "/api/v1/ping"
        ]
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """处理请求"""
        # 检查是否需要认证
        if self._should_exclude(request.url.path):
            return await call_next(request)
        
        # 检查授权头
        auth_header = request.headers.get("authorization")
        if not auth_header or not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=error_response(
                    code=status.HTTP_401_UNAUTHORIZED,
                    message="未提供有效的访问令牌"
                )
            )
        
        return await call_next(request)
    
    def _should_exclude(self, path: str) -> bool:
        """检查路径是否需要排除认证"""
        return any(path.startswith(exclude_path) for exclude_path in self.exclude_paths)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """请求日志中间件"""
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """处理请求"""
        start_time = time.time()
        
        # 记录请求信息
        client_ip = request.client.host if request.client else "unknown"
        user_agent = request.headers.get("user-agent", "unknown")
        
        api_logger.info(
            f"Request: {request.method} {request.url.path} "
            f"from {client_ip} - {user_agent}"
        )
        
        # 处理请求
        try:
            response = await call_next(request)
            
            # 计算处理时间
            process_time = time.time() - start_time
            
            # 记录响应信息
            api_logger.info(
                f"Response: {response.status_code} "
                f"({process_time:.3f}s) - {request.method} {request.url.path}"
            )
            
            # 添加处理时间头
            response.headers["X-Process-Time"] = str(process_time)
            
            return response
            
        except Exception as e:
            # 记录错误
            process_time = time.time() - start_time
            api_logger.error(
                f"Request Error: {str(e)} "
                f"({process_time:.3f}s) - {request.method} {request.url.path}"
            )
            raise


class RateLimitMiddleware(BaseHTTPMiddleware):
    """限流中间件"""
    
    def __init__(self, app, max_requests: int = 100, window_seconds: int = 60):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests = {}  # 简单的内存存储，生产环境建议使用Redis
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """处理请求"""
        client_ip = request.client.host if request.client else "unknown"
        current_time = time.time()
        
        # 清理过期记录
        self._cleanup_expired_records(current_time)
        
        # 检查请求频率
        if self._is_rate_limited(client_ip, current_time):
            api_logger.warning(f"Rate limit exceeded for {client_ip}")
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content=error_response(
                    code=status.HTTP_429_TOO_MANY_REQUESTS,
                    message="请求过于频繁，请稍后再试"
                )
            )
        
        # 记录请求
        self._record_request(client_ip, current_time)
        
        return await call_next(request)
    
    def _cleanup_expired_records(self, current_time: float):
        """清理过期记录"""
        expired_ips = []
        for ip, timestamps in self.requests.items():
            # 移除过期的时间戳
            self.requests[ip] = [
                ts for ts in timestamps 
                if current_time - ts < self.window_seconds
            ]
            # 如果没有记录了，标记为可删除
            if not self.requests[ip]:
                expired_ips.append(ip)
        
        # 删除空记录
        for ip in expired_ips:
            del self.requests[ip]
    
    def _is_rate_limited(self, client_ip: str, current_time: float) -> bool:
        """检查是否超过限制"""
        if client_ip not in self.requests:
            return False
        
        recent_requests = [
            ts for ts in self.requests[client_ip]
            if current_time - ts < self.window_seconds
        ]
        
        return len(recent_requests) >= self.max_requests
    
    def _record_request(self, client_ip: str, current_time: float):
        """记录请求"""
        if client_ip not in self.requests:
            self.requests[client_ip] = []
        
        self.requests[client_ip].append(current_time)


class ServerLicenseMiddleware(BaseHTTPMiddleware):
    """服务器授权验证中间件"""
    
    def __init__(self, app, exclude_paths: list = None):
        super().__init__(app)
        # 不需要检查授权的路径
        self.exclude_paths = exclude_paths or [
            "/api/v1/auth/login",
            "/api/v1/ping"
        ]
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """处理请求"""
        # 检查是否是API路径
        path = request.url.path
        if not path.startswith("/api/v1/"):
            # 非API路径，直接通过
            return await call_next(request)
        
        # 检查是否在排除列表中
        if self._should_exclude(path):
            return await call_next(request)
        
        # 检查授权模式（仅在服务器授权模式下生效）
        try:
            from config.license_mode import LICENSE_MODE
            if LICENSE_MODE != 'server':
                # 非服务器授权模式，直接通过
                return await call_next(request)
        except ImportError:
            # 如果配置文件不存在，默认为本地模式，直接通过
            return await call_next(request)
        
        # 检查服务器授权状态
        try:
            from core.license_status import get_server_license_valid
            if not get_server_license_valid():
                # 授权失效，返回401
                api_logger.warning(
                    f"[服务器授权] 请求被拒绝: {request.method} {path} - 授权已失效"
                )
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content=error_response(
                        code=status.HTTP_401_UNAUTHORIZED,
                        message="服务器授权已失效，请联系管理员"
                    )
                )
        except ImportError:
            # 如果授权状态模块不可用，记录警告但允许通过
            api_logger.warning("[服务器授权] 授权状态模块不可用，跳过授权检查")
            return await call_next(request)
        
        # 授权有效，继续处理请求
        return await call_next(request)
    
    def _should_exclude(self, path: str) -> bool:
        """检查路径是否需要排除授权检查"""
        # 规范化路径（移除尾部斜杠，除了根路径）
        normalized_path = path.rstrip('/') if path != '/' else path
        
        for exclude_path in self.exclude_paths:
            # 精确匹配
            if normalized_path == exclude_path:
                return True
            # 子路径匹配（排除路径必须是父路径）
            if normalized_path.startswith(exclude_path + "/"):
                return True
        
        return False


class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    """错误处理中间件"""
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """处理请求"""
        try:
            return await call_next(request)
        except HTTPException:
            # FastAPI的HTTP异常，直接抛出
            raise
        except Exception as e:
            # 其他异常，记录并返回通用错误
            api_logger.error(
                f"Unhandled exception: {str(e)} - {request.method} {request.url.path}",
                exc_info=True
            )
            
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=error_response(
                    code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    message="服务器内部错误"
                )
            )