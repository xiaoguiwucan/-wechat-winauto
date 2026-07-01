"""
FastAPI应用主入口
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
import logging
import time
import os
import webbrowser
import threading
import sys

from config.settings import settings
from config.logging import setup_logging, app_logger
from database.init_db import init_database, create_default_data, is_database_initialized
from database.base import SessionLocal
from database.seed_data import upsert_assistant_faq_seed_data
from core.wechat_manager import initialize_wechat_service, cleanup_wechat_service, is_wechat_service_initialized
from core.llm_manager import initialize_llm_service, cleanup_llm_service
from core.tool_execution_manager import initialize_tool_execution_service, cleanup_tool_execution_service
from core.extension_manager import initialize_extension_manager
from services.llm_service import LLMService

# 导入授权验证模块
try:
    from core.license_manager import LicenseManager
    LICENSE_SYSTEM_AVAILABLE = True
except ImportError as e:
    app_logger.warning(f"授权系统不可用: {e}")
    LICENSE_SYSTEM_AVAILABLE = False

# 确保所有模型都被导入和注册
from models import *
from models import initialize_model_relationships

from api.router import api_router

# 导入队列处理服务
try:
    from services.schedule_manage_service import ScheduleManageService
    from core.schedule_manager import set_schedule_manager, get_schedule_manager, is_schedule_manager_initialized
    QUEUE_SERVICE_AVAILABLE = True
except ImportError as e:
    app_logger.warning(f"队列处理服务不可用: {e}")
    QUEUE_SERVICE_AVAILABLE = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    
    # 启动时执行
    app_logger.info("启动智能微信客服系统后台服务...")
    
    # 设置日志
    setup_logging()
    
    # 软件授权验证（仅在本地授权模式下执行）
    if LICENSE_SYSTEM_AVAILABLE:
        try:
            from config.license_mode import LICENSE_MODE
            if LICENSE_MODE == 'server':
                app_logger.info("服务器授权模式，跳过启动时的本地授权验证（激活码将在登录时验证）")
            else:
                app_logger.info("开始软件授权验证...")
                try:
                    license_manager = LicenseManager()
                    license_result = license_manager.verify_license_on_startup()
                    
                    if not license_result[0]:
                        app_logger.error(f"授权验证失败: {license_result[1]}")
                        app_logger.error("软件无法启动，请获取有效授权码")
                        
                        # 在控制台显示授权输入提示
                        print("\n" + "="*60)
                        print("🔒 软件授权验证失败")
                        print("="*60)
                        print(f"错误信息: {license_result[1]}")
                        print("\n请按以下步骤操作：")
                        print("1. 联系软件提供商获取授权码")
                        print("2. 在下方输入授权码并按回车")
                        print("3. 如果验证成功，软件将自动启动")
                        print("4. 按 Ctrl+C 退出程序")
                        print("="*60)
                        
                        # 等待用户输入授权码
                        while True:
                            try:
                                license_key = input("\n请输入授权码 (按 Ctrl+C 退出): ").strip()
                                if license_key:
                                    try:
                                        result = license_manager.process_license(license_key)
                                        if result[0]:
                                            print(f"✅ {result[1]}")
                                            app_logger.info(f"授权成功: {result[1]}")
                                            break
                                        else:
                                            print(f"❌ {result[1]}")
                                            print("请重新输入授权码")
                                    except Exception as e:
                                        print(f"处理授权码时出错: {e}")
                                        print("请重新输入授权码")
                                else:
                                    print("授权码不能为空，请重新输入")
                            except KeyboardInterrupt:
                                print("\n\n" + "="*40)
                                print("🔄 用户选择退出程序")
                                print("="*40)
                                print("感谢使用本软件！")
                                print("如需帮助，请联系技术支持")
                                print("="*40)
                                app_logger.info("用户通过 Ctrl+C 退出授权验证")
                                sys.exit(0)  # 使用退出码0表示正常退出
                    else:
                        app_logger.info(f"授权验证成功: {license_result[1]}")
                        # 显示授权信息
                        license_info = license_manager.get_license_info()
                        if license_info:
                            app_logger.info(f"授权到期时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(license_info['expiry_time']))}")
                            app_logger.info(f"剩余时间: {license_info['remaining_days']}天{license_info['remaining_hours']}小时")
                        
                except Exception as e:
                    app_logger.error(f"授权验证过程出错: {e}")
                    print(f"\n❌ 授权验证过程出错: {e}")
                    print("软件无法启动，请联系技术支持")
                    sys.exit(1)
        except ImportError:
            # 如果配置文件不存在，默认为本地模式，执行原有逻辑
            app_logger.info("开始软件授权验证...")
            try:
                license_manager = LicenseManager()
                license_result = license_manager.verify_license_on_startup()
                
                if not license_result[0]:
                    app_logger.error(f"授权验证失败: {license_result[1]}")
                    app_logger.error("软件无法启动，请获取有效授权码")
                    
                    # 在控制台显示授权输入提示
                    print("\n" + "="*60)
                    print("🔒 软件授权验证失败")
                    print("="*60)
                    print(f"错误信息: {license_result[1]}")
                    print("\n请按以下步骤操作：")
                    print("1. 联系软件提供商获取授权码")
                    print("2. 在下方输入授权码并按回车")
                    print("3. 如果验证成功，软件将自动启动")
                    print("4. 按 Ctrl+C 退出程序")
                    print("="*60)
                    
                    # 等待用户输入授权码
                    while True:
                        try:
                            license_key = input("\n请输入授权码 (按 Ctrl+C 退出): ").strip()
                            if license_key:
                                try:
                                    result = license_manager.process_license(license_key)
                                    if result[0]:
                                        print(f"✅ {result[1]}")
                                        app_logger.info(f"授权成功: {result[1]}")
                                        break
                                    else:
                                        print(f"❌ {result[1]}")
                                        print("请重新输入授权码")
                                except Exception as e:
                                    print(f"处理授权码时出错: {e}")
                                    print("请重新输入授权码")
                            else:
                                print("授权码不能为空，请重新输入")
                        except KeyboardInterrupt:
                            print("\n\n" + "="*40)
                            print("🔄 用户选择退出程序")
                            print("="*40)
                            print("感谢使用本软件！")
                            print("如需帮助，请联系技术支持")
                            print("="*40)
                            app_logger.info("用户通过 Ctrl+C 退出授权验证")
                            sys.exit(0)  # 使用退出码0表示正常退出
                else:
                    app_logger.info(f"授权验证成功: {license_result[1]}")
                    # 显示授权信息
                    license_info = license_manager.get_license_info()
                    if license_info:
                        app_logger.info(f"授权到期时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(license_info['expiry_time']))}")
                        app_logger.info(f"剩余时间: {license_info['remaining_days']}天{license_info['remaining_hours']}小时")
                    
            except Exception as e:
                app_logger.error(f"授权验证过程出错: {e}")
                print(f"\n❌ 授权验证过程出错: {e}")
                print("软件无法启动，请联系技术支持")
                sys.exit(1)
    else:
        app_logger.warning("授权系统不可用，跳过授权验证")
    
    # 创建必要目录
    settings.create_upload_dir()
    settings.create_log_dir()
    
    # 初始化模型关系
    initialize_model_relationships()
    
    # 检查数据库初始化状态
    app_logger.info("检查数据库初始化状态...")
    if await is_database_initialized():
        app_logger.info("数据库已经初始化过，跳过初始化步骤")
    else:
        app_logger.info("数据库未初始化，开始初始化...")
        await init_database()
        await create_default_data()
        app_logger.info("数据库初始化完成")
    
    # 初始化LLM客户端
    app_logger.info("初始化LLM客户端...")
    db = SessionLocal()
    try:
        upsert_assistant_faq_seed_data(db=db)
        app_logger.info("assistant FAQ seed 同步完成")
        llm_initialized = initialize_llm_service(db)
        if llm_initialized:
            app_logger.info("LLM客户端初始化完成")
        else:
            app_logger.warning("LLM客户端初始化失败，系统将以无LLM模式继续运行")
    except Exception as e:
        app_logger.error(f"LLM客户端初始化失败: {e}")
    finally:
        db.close()
    
    # 初始化全局ToolExecutionService实例（必须在WeChatService之前初始化）
    db = SessionLocal()
    app_logger.info("初始化工具执行服务...")
    try:
        initialize_tool_execution_service(db)
        app_logger.info("工具执行服务初始化完成")
    except Exception as e:
        app_logger.error(f"工具执行服务初始化失败: {e}")

    # 启动时预加载 extensions（供 action 代码 import 使用，并允许扩展注册工具）
    try:
        app_logger.info("初始化扩展管理器并加载扩展...")
        ext_manager = initialize_extension_manager()
        load_summary = ext_manager.load_all()
        app_logger.info(f"扩展加载完成: {load_summary}")
    except Exception as e:
        app_logger.error(f"扩展加载失败（不影响主服务启动）: {e}", exc_info=True)
    
    # 创建全局WeChatService实例（依赖ToolExecutionService）
    initialize_wechat_service(db)

    # 注册智能体助手专用工具（独立于全局 tool_registry，仅助手使用）
    try:
        from tools.assistant import register_assistant_tools
        n = register_assistant_tools(db)
        app_logger.info(f"智能体助手工具已注册: {n} 个")
    except Exception as e:
        app_logger.error(f"智能体助手工具注册失败: {e}", exc_info=True)
    
    # 初始化队列处理服务（如果可用）
    if QUEUE_SERVICE_AVAILABLE:
        try:
            app_logger.info("初始化队列处理服务...")
            schedule_manage_service = ScheduleManageService(db)
            schedule_manage_service.initialize()
            set_schedule_manager(schedule_manage_service)
            app_logger.info("队列处理服务初始化完成")
        except Exception as e:
            app_logger.error(f"队列处理服务初始化失败: {e}")
            app_logger.warning("队列处理服务不可用，继续启动其他服务")
    
    # 初始化企业微信第三方API定时任务服务
    try:
        from services.wecom_third_party_scheduler import WeComThirdPartyScheduler
        from utils.config_manager import get_config_manager
        config_manager = get_config_manager(db)
        server_url = config_manager.get_config('wecom_third_party.server_url', '')
        if server_url:
            app_logger.info("初始化企业微信第三方API定时任务服务...")
            wecom_scheduler = WeComThirdPartyScheduler(db, server_url)
            wecom_scheduler.start()
            app_logger.info("企业微信第三方API定时任务服务初始化完成")
        else:
            app_logger.warning("企业微信第三方API服务器地址未配置，跳过定时任务初始化")
    except Exception as e:
        app_logger.error(f"企业微信第三方API定时任务服务初始化失败: {e}")
        app_logger.warning("企业微信第三方API定时任务服务不可用，继续启动其他服务")
    
    # 重置闲鱼配置连接状态
    try:
        from services.xianyu_service import XianyuService
        XianyuService.reset_all_connection_status()
        XianyuService.start_auto_restart_worker()
        app_logger.info("闲鱼配置连接状态已重置")
    except Exception as e:
        app_logger.warning(f"重置闲鱼配置连接状态失败: {e}")
    
    app_logger.info(f"服务启动成功，运行在 http://{settings.host}:{settings.port}")
    
    # 自动打开浏览器访问管理系统
    def open_browser():
        """延迟打开浏览器，确保服务完全启动"""
        time.sleep(2)  # 等待2秒确保服务完全启动
        try:
            # 如果host是0.0.0.0或空，则使用localhost
            host = settings.host
            if not host or host == "0.0.0.0":
                host = "localhost"
            url = f"http://{host}:{settings.port}"
            app_logger.info(f"正在打开浏览器访问: {url}")
            webbrowser.open(url)
        except Exception as e:
            app_logger.warning(f"自动打开浏览器失败: {e}")
    
    # 在后台线程中打开浏览器
    browser_thread = threading.Thread(target=open_browser, daemon=True)
    browser_thread.start()
    
    # 初始化服务器授权定时校验（如果是服务器授权模式）
    server_license_thread = None
    try:
        from config.license_mode import LICENSE_MODE
        if LICENSE_MODE == 'server':
            app_logger.info("检测到服务器授权模式，启动定时校验线程...")
            from core.server_license_manager import (
                ServerLicenseManager,
                is_heartbeat_401_session_invalid,
                extract_expires_from_activate_response,
            )
            from utils.config_manager import get_config_manager
            from core.license_status import set_server_license_valid, set_server_license_expiry
            
            def server_license_verification_worker():
                """服务器授权定时校验工作线程"""
                import time
                from database.base import SessionLocal
                
                def perform_verification():
                    """执行授权校验。返回 True=使用了新 SDK（下次 sleep 10 分钟），False=旧接口（下次 sleep 1 分钟），None=未执行（如无激活码）。"""
                    db = SessionLocal()
                    try:
                        license_manager = ServerLicenseManager()
                        config_manager = get_config_manager(db)
                        device_id = license_manager.get_machine_id()
                        activate_code = config_manager.get_config("server_license.activate_code")
                        if not activate_code:
                            app_logger.warning("[服务器授权] 未找到激活码，跳过校验")
                            set_server_license_valid(False, "未找到激活码")
                            return None
                        session_token = config_manager.get_config("server_license.session_token")
                        valid, status_code, message, used_new_sdk, srv_exp = license_manager.verify_license_status(
                            device_id=device_id,
                            activate_code=activate_code,
                            session_token=session_token,
                        )
                        if valid and status_code == "SC":
                            set_server_license_valid(True, "定时校验通过")
                            if srv_exp:
                                set_server_license_expiry(srv_exp)
                            app_logger.debug(f"[服务器授权] 定时校验成功: {message}")
                            return used_new_sdk
                        if status_code in ("E1", "E2", "E3", "E4"):
                            set_server_license_valid(False, f"定时校验失败: {message} (状态码: {status_code})")
                            app_logger.warning(f"[服务器授权] 定时校验失败: {message} (状态码: {status_code})")
                            print(f"\n⚠️  警告: 服务器授权校验失败 - {message}")
                            print(f"   状态码: {status_code}")
                            print(f"   请检查激活码是否有效\n")
                            return used_new_sdk
                        if is_heartbeat_401_session_invalid(message, used_new_sdk):
                            success, reactivate_msg, response_data = license_manager.activate_license(
                                device_id=device_id,
                                activate_code=activate_code,
                            )
                            if success and response_data and response_data.get("session_token"):
                                config_manager.set_config(
                                    key="server_license.session_token",
                                    value=response_data["session_token"],
                                    user_id=1,
                                    reason="Token 过期自动重新激活",
                                )
                                set_server_license_valid(True, "Token 过期已重新激活")
                                exp = extract_expires_from_activate_response(response_data)
                                if exp:
                                    set_server_license_expiry(exp)
                                app_logger.info("[服务器授权] Token 过期已自动重新激活")
                                return used_new_sdk
                        set_server_license_valid(False, f"定时校验失败: {message} (状态码: {status_code})")
                        app_logger.warning(f"[服务器授权] 定时校验失败: {message} (状态码: {status_code})")
                        print(f"\n⚠️  警告: 服务器授权校验失败 - {message}")
                        print(f"   状态码: {status_code}")
                        print(f"   请检查激活码是否有效\n")
                        return used_new_sdk
                    finally:
                        db.close()

                # 启动时立即执行一次校验
                try:
                    app_logger.info("[服务器授权] 启动时立即执行授权校验...")
                    perform_verification()
                except Exception as e:
                    app_logger.error(f"[服务器授权] 启动时授权校验出错: {e}", exc_info=True)

                # 定时循环：新码心跳成功后 10 分钟再校验，旧码 1 分钟
                while True:
                    try:
                        used_new = perform_verification()
                        interval = 600 if used_new else 60
                        time.sleep(interval)
                    except Exception as e:
                        app_logger.error(f"[服务器授权] 定时校验线程出错: {e}", exc_info=True)
                        time.sleep(60)
            
            server_license_thread = threading.Thread(target=server_license_verification_worker, daemon=True)
            server_license_thread.start()
            app_logger.info("服务器授权定时校验线程已启动（新码 10 分钟 / 旧码 1 分钟）")
    except ImportError:
        # 如果配置文件不存在，默认为本地模式，不启动定时校验
        pass
    except Exception as e:
        app_logger.error(f"启动服务器授权定时校验线程失败: {e}")
    
    yield
    
    # 关闭时执行
    app_logger.info("关闭智能微信客服系统后台服务...")
    
    # 关闭队列处理服务
    if QUEUE_SERVICE_AVAILABLE:
        schedule_manage_service = get_schedule_manager()
        if schedule_manage_service:
            try:
                app_logger.info("正在关闭队列处理服务...")
                schedule_manage_service.shutdown()
                app_logger.info("队列处理服务已关闭")
            except Exception as e:
                app_logger.error(f"关闭队列处理服务时出错: {e}")
    
    # 清理WeChatService资源
    cleanup_wechat_service()
    
    # 清理ToolExecutionService资源
    cleanup_tool_execution_service()
    
    # 清理LLMService资源
    cleanup_llm_service()

    # 停止闲鱼自动重启线程
    try:
        from services.xianyu_service import XianyuService
        XianyuService.stop_auto_restart_worker()
    except Exception as e:
        app_logger.warning(f"停止闲鱼自动重启线程失败: {e}")


def create_app() -> FastAPI:
    """创建FastAPI应用"""
    
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="智能微信客服机器人系统后台API",
        lifespan=lifespan,
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
    )
    
    # 添加中间件
    setup_middlewares(app)
    
    # 添加路由
    app.include_router(api_router, prefix="/api/v1")
    
    # 健康检查
    @app.get("/health")
    async def health_check():
        """健康检查端点"""
        wechat_status = "unknown"
        if is_wechat_service_initialized():
            try:
                from core.wechat_manager import get_wechat_service
                service = get_wechat_service()
                status = service.get_wechat_status()
                wechat_status = status.overall_status if status else "unknown"
            except:
                wechat_status = "error"
        
        # 添加队列处理服务状态
        queue_status = "unknown"
        if QUEUE_SERVICE_AVAILABLE:
            schedule_manage_service = get_schedule_manager()
            if schedule_manage_service:
                try:
                    queue_status = "running" if schedule_manage_service.is_healthy() else "stopped"
                except:
                    queue_status = "error"
        
        return {
            "status": "healthy",
            "service": settings.app_name,
            "version": settings.app_version,
            "wechat_status": wechat_status,
            "queue_status": queue_status,
            "timestamp": time.time()
        }
    
    # 根路径 - 只有在静态文件不存在时才返回API信息
    @app.get("/")
    async def root():
        """根路径"""
        static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
        if not os.path.exists(static_dir):
            return {
                "message": f"Welcome to {settings.app_name}",
                "version": settings.app_version,
                "docs": "/docs" if settings.debug else "disabled"
            }
        # 如果静态文件存在，让StaticFiles处理
        from fastapi.responses import FileResponse
        return FileResponse(os.path.join(static_dir, "index.html"))
    
    # 静态文件服务
    if os.path.exists(settings.upload_dir):
        app.mount(
            "/uploads", 
            StaticFiles(directory=settings.upload_dir), 
            name="uploads"
        )
    
    # 前端静态文件服务
    static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
    if os.path.exists(static_dir):
        from fastapi.responses import FileResponse, JSONResponse
        
        # Catch-all路由：处理所有前端路由和静态资源
        # 这个路由必须在API路由之后注册，用于处理前端路由刷新问题
        @app.get("/{path:path}")
        async def catch_all(request: Request, path: str):
            """
            捕获所有非API路径，处理静态资源和前端路由
            对于前端路由（如 /wecom-third-party-instances），返回index.html让Vue Router处理
            """
            # 排除API路径（应该已经被API路由处理，但以防万一）
            if path.startswith("api/v1/") or path.startswith("api/"):
                return JSONResponse(
                    status_code=404,
                    content={"detail": "API endpoint not found"}
                )
            
            # 排除系统路径
            excluded_paths = ["docs", "redoc", "openapi.json", "health"]
            if path in excluded_paths:
                return JSONResponse(
                    status_code=404,
                    content={"detail": "Not found"}
                )
            
            # 排除uploads路径（应该已经被uploads路由处理）
            if path.startswith("uploads/"):
                return JSONResponse(
                    status_code=404,
                    content={"detail": "File not found"}
                )
            
            # 检查是否是静态资源文件（如 assets/*, favicon.ico等）
            static_file_path = os.path.join(static_dir, path)
            if os.path.isfile(static_file_path):
                # 如果是实际存在的文件，返回该文件
                return FileResponse(static_file_path)
            
            # 对于所有其他路径（前端路由），返回index.html让Vue Router处理
            index_html_path = os.path.join(static_dir, "index.html")
            if os.path.exists(index_html_path):
                return FileResponse(index_html_path)
            else:
                return JSONResponse(
                    status_code=404,
                    content={"detail": "Frontend not found. Please build the frontend first."}
                )
    
    return app


def setup_middlewares(app: FastAPI) -> None:
    """设置中间件"""
    
    # CORS中间件
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # 服务器授权验证中间件（仅在服务器授权模式下生效）
    try:
        from config.license_mode import LICENSE_MODE
        if LICENSE_MODE == 'server':
            from core.middleware import ServerLicenseMiddleware
            app.add_middleware(ServerLicenseMiddleware)
            app_logger.info("已启用服务器授权验证中间件")
    except ImportError:
        # 如果配置文件不存在，默认为本地模式，不添加中间件
        pass
    except Exception as e:
        app_logger.warning(f"添加服务器授权验证中间件失败: {e}")
    
    # 受信任主机中间件
    # if not settings.debug:
        #app.add_middleware(
        #    TrustedHostMiddleware, 
        #    allowed_hosts=["localhost", "127.0.0.1", settings.host]
        #)
    
    # 请求日志中间件
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """记录请求日志"""
        start_time = time.time()
        
        # 记录请求信息
        app_logger.info(
            f"Request: {request.method} {request.url.path} "
            f"from {request.client.host if request.client else 'unknown'}"
        )
        
        # 处理请求
        response: Response = await call_next(request)
        
        # 计算处理时间
        process_time = time.time() - start_time
        
        # 记录响应信息
        app_logger.info(
            f"Response: {response.status_code} "
            f"({process_time:.3f}s)"
        )
        
        # 添加处理时间头
        response.headers["X-Process-Time"] = str(process_time)
        
        return response


# 创建应用实例
app = create_app()


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
        access_log=True,
    )