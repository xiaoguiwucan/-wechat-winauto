# 冰石微信闲鱼智能体 - 完整开发文档

> **版本**: 1.0.0 | **框架**: FastAPI + SQLAlchemy + Vue 3 | **Python**: 3.14  
> **数据库**: SQLite (可通过SQLAlchemy切换) | **前端**: Vue 3 + Vite + Ant Design Vue  
> **打包**: PyInstaller 2.1+ | **授权**: 服务器/本地双模式

---

## 目录

1. [项目概述](#1-项目概述)
2. [系统架构](#2-系统架构)
3. [目录结构](#3-目录结构)
4. [配置系统](#4-配置系统)
5. [数据库设计](#5-数据库设计)
6. [API接口文档](#6-api接口文档)
7. [授权系统详解](#7-授权系统详解)
8. [微信模块详解](#8-微信模块详解)
9. [企业微信模块详解](#9-企业微信模块详解)
10. [大模型(LLM)模块详解](#10-大模型llm模块详解)
11. [闲鱼模块详解](#11-闲鱼模块详解)
12. [智能回复系统](#12-智能回复系统)
13. [群发广播系统](#13-群发广播系统)
14. [工具调用系统](#14-工具调用系统)
15. [插件扩展系统](#15-插件扩展系统)
16. [前端架构](#16-前端架构)
17. [部署指南](#17-部署指南)
18. [开发指南](#18-开发指南)
19. [安全与授权绕过说明](#19-安全与授权绕过说明)

---

## 1. 项目概述

### 1.1 产品定位

**冰石微信闲鱼智能体**是一款基于FastAPI的智能微信客服机器人系统，集成企业微信(WeCom)和闲鱼(阿里巴巴二手交易平台)的管理功能。

### 1.2 核心功能

| 功能模块 | 说明 |
|----------|------|
| **微信管理** | 多账号管理、自动回复、好友管理、群管理、消息收发 |
| **企业微信** | 第三方应用接入、消息回调、联系人管理 |
| **闲鱼集成** | 浏览器自动化(CDP)、商品发布、消息回复、图片上传 |
| **大模型AI** | OpenAI兼容接口、多模型支持、工具调用(Function Calling) |
| **智能回复** | 关键词匹配、FAQ问答、AI语义理解、上下文管理 |
| **群发广播** | 统一群发、滴灌群发、定时推送 |
| **订单管理** | 客户订单CRUD、订单状态跟踪 |
| **商品管理** | 商品信息维护 |
| **统计分析** | 消息统计、用户分析、运营报表 |
| **系统管理** | 用户管理、权限控制、扩展插件、系统监控 |

### 1.3 技术栈

```
后端框架:     FastAPI 0.121+
ORM:          SQLAlchemy 2.0 (DeclarativeBase)
数据验证:     Pydantic v2
数据库:       SQLite (默认) / 可切换MySQL/PostgreSQL
迁移工具:     Alembic
大模型:       OpenAI / DeepSeek / 通义千问 (兼容接口)
消息队列:     Apache Kafka (aiokafka)
浏览器自动化: Chrome DevTools Protocol (CDP)
微信自动化:   wxauto / wxauto4 (UI自动化)
前端:         Vue 3 + Vite + Ant Design Vue
打包:         PyInstaller 6.x
```

---

## 2. 系统架构

### 2.1 分层架构

```
┌─────────────────────────────────────────────────┐
│                   前端 (SPA)                      │
│             Vue 3 + Ant Design Vue               │
│                 Port: 8000                       │
└───────────────────┬─────────────────────────────┘
                    │ HTTP/REST
┌───────────────────▼─────────────────────────────┐
│                  API 层 (api/)                    │
│  auth│user│wechat│llm│product│order│xianyu│...   │
│  路由注册、请求验证、响应序列化                    │
└───────────────────┬─────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────┐
│               服务层 (services/)                  │
│  业务逻辑、工作流编排、数据转换                    │
│  wechat_service│llm_service│xianyu_service│...    │
└───────────────────┬─────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────┐
│                核心层 (core/)                     │
│  授权管理│中间件│依赖注入│扩展管理│工具执行│...    │
└───────────────────┬─────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────┐
│               数据层 (models/ + database/)        │
│  SQLAlchemy ORM 模型│数据库初始化│种子数据         │
└───────────────────┬─────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────┐
│               SQLite 数据库                       │
│              (wxservice.db)                       │
└─────────────────────────────────────────────────┘
```

### 2.2 启动流程

```
1. PyInstaller 解压 → 运行 run.pyc
2. 创建 FastAPI 应用实例
3. 初始化日志系统
4. 授权验证 (LICENSE_MODE 检查)
5. 初始化数据库 (建表 + 种子数据)
6. 注册模型关系
7. 挂载 API 路由
8. 配置 CORS / 中间件
9. 挂载静态文件 (前端SPA)
10. 启动微信服务 (可选)
11. 启动 LLM 服务 (可选)
12. 启动扩展管理器
13. 打开浏览器 → http://localhost:8000
14. Uvicorn 启动 HTTP 服务
```

### 2.3 请求处理流程

```
HTTP 请求
  → TrustedHostMiddleware (主机验证)
  → CORSMiddleware (跨域)
  → LicenseGuardMiddleware (授权守卫, server模式)
  → 路由匹配 (api/router.py)
  → 依赖注入 (get_db, get_current_active_user等)
  → API 处理函数 (api/*.py)
  → 服务层调用 (services/*.py)
  → 数据库操作 (models + SQLAlchemy)
  → Pydantic Schema 序列化
  → JSON 响应
```

---

## 3. 目录结构

```
项目源码/
├── run.pyc                    # PyInstaller 入口
├── .env                       # 环境变量配置
├── alembic.ini                # 数据库迁移配置
│
├── app/                       # 应用入口
│   ├── __init__.py
│   └── main.py                # FastAPI 应用工厂 (658行)
│
├── config/                    # 配置模块
│   ├── __init__.py
│   ├── settings.py            # Pydantic Settings (108行)
│   ├── logging.py             # 日志配置
│   └── license_mode.py        # 授权模式开关
│
├── api/                       # API 路由层 (25个模块)
│   ├── __init__.py
│   ├── router.py              # 中央路由聚合 (68行)
│   ├── auth.py                # 认证/登录 (612行)
│   ├── user_management.py     # 用户管理
│   ├── wechat.py              # 微信管理 (最大75KB)
│   ├── wecom.py               # 企业微信
│   ├── wecom_third_party.py   # 企业微信第三方 (73KB)
│   ├── wecom_broadcast.py     # 企业微信群发
│   ├── unified_broadcast.py   # 统一群发
│   ├── drip_broadcast.py      # 滴灌群发
│   ├── scheduled_task.py      # 定时任务
│   ├── llm.py                 # 大模型管理
│   ├── intelligent_reply.py   # 智能回复
│   ├── message_processing.py  # 消息处理
│   ├── keyword.py             # 关键词管理
│   ├── faq.py                 # FAQ管理
│   ├── product.py             # 商品管理
│   ├── order.py               # 订单管理
│   ├── groups.py              # 群管理
│   ├── statistics.py          # 统计分析
│   ├── system_config.py       # 系统配置
│   ├── tool_calling.py        # 工具调用
│   ├── extensions.py          # 扩展管理
│   ├── external_api.py        # 外部API
│   ├── file_management.py     # 文件管理
│   ├── xianyu.py              # 闲鱼管理
│   └── assistant.py           # 智能体助手
│
├── core/                      # 核心模块 (24个文件)
│   ├── __init__.py
│   ├── dependencies.py        # FastAPI 依赖注入 (权限/用户)
│   ├── middleware.py           # 自定义中间件 (264行)
│   ├── security.py            # 安全工具 (密码哈希等)
│   ├── license_manager.py     # 本地授权管理 (804行)
│   ├── server_license_manager.py  # 服务器授权管理 (314行)
│   ├── license_codec.py       # 激活码编解码 (250行)
│   ├── license_guard.py       # 授权运行时守卫 (119行)
│   ├── license_status.py      # 授权状态管理 (146行)
│   ├── llm_manager.py         # LLM服务管理
│   ├── tool_execution_manager.py  # 工具执行编排
│   ├── extension_manager.py   # 扩展/插件管理
│   ├── assistant_tools.py     # 智能体工具注册
│   ├── schedule_manager.py    # 调度管理
│   ├── wechat_manager.py      # 微信服务管理
│   ├── card_recharge_manager.py
│   ├── checkin_manager.py
│   ├── echarge_manager.py
│   ├── customer_search_and_create_manager.py
│   ├── file_search_manager.py
│   ├── image_reply_manager.py
│   ├── vehicle_insurance_manager.py
│   ├── vehicle_insurance_policy_manager.py
│   └── vehicle_product_manager.py
│
├── database/                  # 数据库层 (7个文件)
│   ├── __init__.py
│   ├── base.py                # SQAlchemy 引擎/会话 (34行)
│   ├── init_db.py             # 数据库初始化 (701行)
│   ├── seed_data.py           # 种子数据 (139KB!)
│   ├── prompt_presets.py      # LLM提示词预设 (44KB)
│   ├── repository.py          # 通用Repository模式
│   └── drip_broadcast_repository.py
│
├── models/                    # ORM 模型 (22个文件)
│   ├── __init__.py            # 模型注册 (4343行)
│   ├── base.py                # 基础模型 (时间戳Mixin)
│   ├── user.py                # 用户模型
│   ├── group.py / groups.py   # 群组模型
│   ├── faq.py / assistant_faq.py
│   ├── keyword.py             # 关键词模型
│   ├── product.py             # 商品模型
│   ├── order.py               # 订单模型
│   ├── chat_record.py         # 聊天记录
│   ├── conversation.py        # 会话模型
│   ├── scheduled_task.py      # 定时任务模型
│   ├── llm_config.py          # LLM配置模型
│   ├── message_processing.py  # 消息处理配置
│   ├── system_config.py       # 系统配置模型
│   ├── statistics.py          # 统计模型
│   ├── user_management.py     # 用户管理模型
│   ├── wechat_group.py        # 微信分组模型
│   ├── wecom_third_party.py   # 企业微信第三方
│   ├── external_api_config.py # 外部API配置
│   └── drip_broadcast.py      # 滴灌群发模型
│
├── schemas/                   # Pydantic 数据模式 (23个文件)
│   ├── __init__.py            # Schema注册
│   ├── auth.py                # 登录/Token
│   ├── user_management.py
│   ├── wechat.py              # 微信相关Schema (66KB)
│   ├── wecom.py / wecom_third_party.py
│   ├── llm.py                 # LLM相关Schema
│   ├── order.py / product.py
│   ├── keyword.py / faq.py
│   ├── groups.py / drip_broadcast.py
│   ├── scheduled_task.py / statistics.py
│   ├── system_config.py / message_processing.py
│   ├── external_api.py / tool_calling.py
│   ├── xianyu.py / assistant.py
│   ├── broadcast_schedule.py
│   └── base_tool.py
│
├── services/                  # 业务服务层 (~59个文件)
│   ├── __init__.py            # 服务注册
│   ├── auth_service.py        # 认证服务
│   ├── user_service.py        # 用户服务
│   ├── user_management_service.py
│   ├── wechat_service.py      # 微信服务 (228KB!)
│   ├── wecom_service.py       # 企业微信服务
│   ├── wecom_third_party_service.py       # 178KB
│   ├── wecom_third_party_callback_service.py  # 229KB
│   ├── wecom_third_party_qrcode_poller.py
│   ├── wecom_third_party_scheduler.py
│   ├── unified_broadcast_service.py  # 统一群发
│   ├── drip_broadcast_runner.py / drip_channel.py
│   ├── llm_service.py         # 大模型服务 (54KB)
│   ├── intelligent_reply_service.py
│   ├── message_processing_service.py
│   ├── message_save_service.py
│   ├── message_forward_service.py
│   ├── friend_auto_reply_service.py
│   ├── keyword_service.py
│   ├── faq_service.py
│   ├── product_service.py
│   ├── order_service.py
│   ├── xianyu_service.py      # 闲鱼服务 (59KB)
│   ├── groups_service.py
│   ├── statistics_service.py
│   ├── scheduled_task_service.py
│   ├── scheduler_service.py
│   ├── schedule_manage_service.py
│   ├── system_config_service.py
│   ├── system_monitor_service.py
│   ├── system_task_service.py
│   ├── alert_service.py
│   ├── dashboard_service.py
│   ├── report_service.py
│   ├── assistant_service.py
│   ├── assistant_faq_service.py
│   ├── external_api_service.py
│   ├── external_api_config_service.py
│   ├── queue_processor_service.py
│   ├── kafka_client.py        # Kafka客户端
│   ├── tool_execution_service.py
│   ├── file_management_service.py
│   ├── backup_service.py
│   ├── log_management_service.py
│   ├── context_compressor.py  # 上下文压缩
│   ├── auto_add_friends_runner.py
│   ├── fts5_search_service.py / fts5_sync_service.py
│   └── plugins/               # 插件子包
│       ├── __init__.py
│       ├── vehicle_insurance_service.py
│       ├── vehicle_insurance_policy_service.py
│       ├── vehicle_product_service.py
│       ├── card_recharge_service.py
│       ├── echarge_service.py
│       ├── checkin_service.py
│       ├── image_reply_service.py
│       ├── file_search_service.py
│       └── customer_search_and_create_service.py
│
├── tools/                     # LLM工具定义 (42个文件)
│   ├── __init__.py            # 工具注册表
│   ├── send_media_tool.py     # 发送媒体
│   ├── send_notification_tool.py
│   ├── send_location_tool.py
│   ├── send_at_notification_tool.py
│   ├── send_personal_card_tool.py
│   ├── send_favorite_tool.py
│   ├── create_order_tool.py
│   ├── update_order_tool.py
│   ├── add_order_item_tool.py
│   ├── query_order_tool.py
│   ├── create_broadcast_config_tool.py
│   ├── set_friend_remark_tag_tool.py
│   ├── update_customer_note_tool.py
│   ├── switch_session_mode_tool.py
│   ├── clear_session_chat_history_tool.py
│   ├── cancel_no_reply_followup_tool.py
│   ├── python_code_executor_tool.py
│   ├── wecom_contact_personal_label_tool.py
│   ├── wecom_tool_helpers.py
│   └── assistant/             # 智能体子工具 (21个)
│       ├── __init__.py
│       ├── get_runtime_diagnostics.py
│       ├── extract_faq_from_chat.py
│       ├── extract_faq_from_text.py
│       ├── create_faq.py / update_faq.py / delete_faq.py
│       ├── create_keyword.py / update_keyword.py
│       ├── create_keyword_action.py
│       ├── create_group.py
│       ├── query_faqs.py / query_keywords.py / query_groups.py
│       ├── query_orders.py / get_order_detail.py
│       ├── query_messages.py
│       ├── update_group_auto_reply.py
│       ├── update_group_llm_prompt.py
│       ├── update_system_config.py / get_system_config.py
│       └── execute_python.py
│
├── utils/                     # 工具模块 (39个文件)
│   ├── __init__.py
│   ├── wxauto_wrapper.py      # 微信UI自动化包装 (162KB)
│   ├── llm_client.py          # LLM客户端 (81KB)
│   ├── config_manager.py      # 配置管理器
│   ├── backup_manager.py      # 备份管理
│   ├── group_manager.py       # 群组管理
│   ├── log_manager.py         # 日志管理
│   ├── product_search.py      # 商品搜索
│   ├── system_monitor.py      # 系统监控
│   ├── statistics_calculator.py
│   ├── keyword_matcher.py     # 关键词匹配引擎
│   ├── chat_session_catalog.py
│   ├── text_similarity.py     # 文本相似度
│   ├── WXBizMsgCrypt.py       # 微信消息加解密
│   ├── excel_handler.py / csv_handler.py
│   ├── llm_tool_parse.py      # LLM工具调用解析
│   ├── wecom_image_llm_recognition.py
│   ├── wecom_license_generator.py
│   ├── wecom_location_message.py
│   ├── CorpApi.py             # 企业微信API
│   ├── ServiceCorpApi.py
│   ├── ServiceProviderApi.py
│   ├── AbstractApi.py
│   ├── response.py            # 统一响应格式
│   ├── reply_content_normalize.py
│   ├── trigger_words.py
│   ├── auto_add_friends_config_manager.py
│   ├── auto_add_friends_excel.py
│   ├── auto_accept_friend_history_manager.py
│   ├── wechat_config_resolver.py
│   ├── drip_schedule.py
│   ├── drip_broadcast_excel.py
│   ├── broadcast_schedule_time.py
│   ├── broadcast_group_filter.py
│   ├── friend_remark_template.py
│   ├── datetime_utc.py / llm_timeout.py
│   └── ierror.py              # 企业微信错误码
│
├── xianyu/                    # 闲鱼模块 (11个文件)
│   ├── __init__.py            # 导出: XianyuSession, CookieExpiredError
│   ├── xianyu_session.py      # 会话管理 (cookie/登录)
│   ├── xianyu_apis.py         # 闲鱼API端点
│   ├── xianyu_browser_client.py  # 高级浏览器客户端
│   ├── xianyu_standalone_ws.py   # 独立WebSocket客户端 (31KB)
│   ├── browser_controller.py  # 浏览器控制 (CDP)
│   ├── cdp_client.py          # Chrome DevTools Protocol
│   ├── image_uploader.py      # 图片上传
│   ├── item_description.py    # 商品描述生成
│   └── utils/
│       ├── __init__.py
│       └── xianyu_utils.py
│
├── license_client_sdk/        # 授权客户端SDK (6个文件)
│   ├── __init__.py
│   ├── client.py              # 授权客户端 (160行)
│   ├── signing.py             # RSA签名验证 (56行)
│   ├── types.py               # 类型定义 (74行)
│   ├── default_public_key.pem # RSA公钥 (451字节)
│   └── README.md
│
├── migrations/                # 数据库迁移 (39个文件)
│   ├── env.py                 # Alembic环境
│   ├── script.py.mako         # 迁移模板
│   ├── README
│   └── versions/              # 36个迁移脚本
│       ├── 20250729_* 到 20260529_add_drip_broadcast_tables.py
│       └── ...
│
├── static/                    # 前端静态文件 (166个文件, 2.36MB)
│   ├── index.html             # SPA入口
│   ├── app-icon.ico
│   └── assets/                # Vue+Vite编译产物
│
├── patch_binary_v2.py         # 激活绕过补丁工具
├── setup_license.py           # 注册表授权预置工具
├── license_tool.py            # 激活码生成/解码工具
└── decode_license.py          # 激活码解码器
```

---

## 4. 配置系统

### 4.1 主配置 (config/settings.py)

基于 `pydantic-settings` 的配置类，支持 `.env` 文件和环境变量。

```python
class Settings(BaseSettings):
    # 应用基础配置
    app_name: str = "智能微信客服机器人系统"
    app_version: str = "1.0.0"
    debug: bool = False
    secret_key: str = "your-secret-key-change-this-in-production"
    
    # 服务器
    host: str = "0.0.0.0"
    port: int = 8000
    
    # 数据库 (默认SQLite)
    database_url: str = "sqlite:///./wxservice.db"
    
    # JWT
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 1440  # 24小时
    
    # 文件上传
    upload_dir: str = "./uploads"
    max_file_size: int = 10485760  # 10MB
    
    # LLM (支持三个厂商)
    # OpenAI
    openai_api_key: Optional[str] = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-3.5-turbo"
    
    # DeepSeek
    deepseek_api_key: Optional[str] = None
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-v4-flash"
    
    # 通义千问
    qwen_api_key: Optional[str] = None
    qwen_base_url: str
    qwen_model: str = "qwen-plus"
    
    # Kafka (可选消息队列)
    kafka_bootstrap_servers: Optional[str] = None
    kafka_topic: Optional[str] = None
    kafka_bot_id: Optional[str] = None
    
    # Redis (可选缓存)
    redis_url: str = "redis://localhost:6379/0"
    redis_enabled: bool = False
    
    # 监控
    enable_metrics: bool = True
    
    # CORS
    cors_origins: List[str] = ["http://localhost:3000"]
```

### 4.2 授权模式 (config/license_mode.py)

```python
# 授权模式: 'local' 或 'server'
# server: 启动跳过本地验证，登录时校验远程激活码
# local:  启动时检查注册表本地授权
LICENSE_MODE = 'server'
```

### 4.3 .env 环境变量示例

```env
APP_NAME=冰石微信闲鱼智能体
DEBUG=false
SECRET_KEY=your-production-secret-key
DATABASE_URL=sqlite:///./wxservice.db
JWT_SECRET_KEY=your-jwt-secret
HOST=0.0.0.0
PORT=8000
```

---

## 5. 数据库设计

### 5.1 数据库概述

- **引擎**: SQLite (开发/单机) / 可切换 MySQL/PostgreSQL
- **ORM**: SQLAlchemy 2.0 DeclarativeBase
- **迁移**: Alembic (36个迁移版本)
- **连接池**: pool_size=10, max_overflow=20, pool_pre_ping=True
- **默认数据库文件**: `wxservice.db`

### 5.2 核心数据模型

#### 用户模型 (models/user.py)
```
User
├── id: Integer (PK)
├── username: String (唯一)
├── password_hash: String
├── nickname: String
├── email: String
├── role: String (admin/user/operator)
├── status: Integer (0=禁用/1=正常)
├── permissions: JSON
├── avatar: String
├── last_login: DateTime
├── created_at: DateTime
└── updated_at: DateTime
```

#### 微信相关模型 (models/wechat_group.py)
```
WechatAccount        - 微信账号配置
WechatGroup          - 微信群组
WechatGroupMember    - 群成员
WechatGroupMessage   - 群消息记录
WechatGroupConfig    - 群配置(自动回复等)
WechatGroupListener  - 群消息监听器
WechatGroupBroadcast - 群发记录
WechatContact        - 微信联系人
WechatMessage        - 微信消息
```

#### LLM配置模型 (models/llm_config.py)
```
LLMConfig            - LLM供应商配置
LLMChatSession       - 聊天会话
LLMChatMessage       - 聊天消息
LLMPromptTemplate    - 提示词模板
LLMUsageLog          - API调用日志
LLMRateLimit         - 速率限制
```

#### 业务模型
```
Product              - 商品信息
Order                - 订单
Customer             - 客户
FAQ                  - 常见问题
KeywordRule          - 关键词规则
KeywordAction        - 关键词动作
ScheduledTask        - 定时任务
DripBroadcast        - 滴灌群发配置
DripBroadcastItem    - 滴灌群发明细
SystemConfig         - 系统配置项
SystemLog            - 系统日志
SystemMonitor        - 监控数据
StatisticsData       - 统计数据
ExternalAPIConfig    - 外部API配置
WecomThirdPartyInstance - 企业微信第三方实例
AssistantFAQ         - 智能体FAQ
```

### 5.3 数据库迁移历史

迁移从 **2025年7月** 到 **2026年5月**，共36个版本。主要里程碑：

| 时间 | 内容 |
|------|------|
| 2025-07 | 初始表结构 |
| 2025-08 | 添加订单管理表 |
| 2025-09 | 企业微信第三方集成 |
| 2025-11 | 添加消息处理、统计表 |
| 2026-01 | 会话管理、上下文压缩 |
| 2026-03 | 智能体FAQ + FTS5全文搜索 |
| 2026-05 | 滴灌群发表 (最新) |

---

## 6. API接口文档

### 6.1 API 路由结构

所有API挂载在 `/api/v1/` 路径下。

| 前缀 | 标签 | 功能 | 文件 |
|------|------|------|------|
| `/auth` | 认证 | 登录/登出/个人信息 | api/auth.py |
| `/faq` | FAQ管理 | 常见问题CRUD | api/faq.py |
| `/keywords` | 关键词管理 | 关键词规则CRUD | api/keyword.py |
| `/products` | 商品管理 | 商品信息CRUD | api/product.py |
| `/wechat` | 微信管理 | 微信账号/消息/联系人 | api/wechat.py |
| `/llm` | 大模型管理 | LLM配置/会话/对话 | api/llm.py |
| `/messages` | 消息处理 | 消息处理配置 | api/message_processing.py |
| `/scheduled-tasks` | 定时推送 | 定时任务管理 | api/scheduled_task.py |
| `/unified-broadcast` | 统一群发 | 群发广播 | api/unified_broadcast.py |
| `/drip-broadcast` | 滴灌群发 | 分时段群发 | api/drip_broadcast.py |
| `/statistics` | 统计分析 | 报表/统计 | api/statistics.py |
| `/system` | 系统配置 | 系统设置/监控 | api/system_config.py |
| `/groups` | 聊天配置 | 群/聊天配置管理 | api/groups.py |
| `/user-management` | 用户管理 | 用户CRUD (管理员) | api/user_management.py |
| `/intelligent-reply` | 智能回复 | 自动回复配置 | api/intelligent_reply.py |
| `/tools` | 工具调用 | LLM工具调用 | api/tool_calling.py |
| `/orders` | 订单管理 | 订单CRUD | api/order.py |
| `/wecom` | 企业微信 | 企业微信管理 | api/wecom.py |
| `/wecom_third_party` | 企业微信管理 | 第三方应用 | api/wecom_third_party.py |
| `/wecom_third_party/broadcast` | 企业微信群发 | 企业微信群发 | api/wecom_broadcast.py |
| `/external-api` | 外部API | 外部API配置 | api/external_api.py |
| `/file-management` | 文件管理 | 文件上传/下载 | api/file_management.py |
| `/xianyu` | 闲鱼管理 | 闲鱼商品/消息 | api/xianyu.py |
| `/extensions` | 扩展管理 | 插件管理 | api/extensions.py |
| `/assistant` | 智能体助手 | AI助手管理 | api/assistant.py |
| `/ping` | - | 健康检查 | api/router.py |

### 6.2 主要接口示例

#### 认证相关
```
POST /api/v1/auth/login
  Body: { "username": "admin", "password": "***", "activate_code": "..." }
  Response: { "code": 200, "data": { "token": "...", "user": {...} } }

POST /api/v1/auth/logout
  Header: Authorization: Bearer <token>

GET  /api/v1/auth/profile
  Header: Authorization: Bearer <token>

GET  /api/v1/auth/license-summary
  Response: { "mode": "server", "valid": true, "expires_at": "..." }
```

#### 统一响应格式 (utils/response.py)
```json
{
    "code": 200,
    "message": "成功",
    "data": { ... },
    "timestamp": "2024-01-01T00:00:00"
}
```

---

## 7. 授权系统详解

### 7.1 授权架构

```
┌──────────────────────────────────┐
│      config/license_mode.py      │
│      LICENSE_MODE = 'server'     │  ← 控制全局授权行为
└──────────┬───────────────────────┘
           │
    ┌──────▼──────┐
    │ server 模式  │              │ local 模式
    └──────┬──────┘              └──────┬──────┘
           │                            │
    ┌──────▼──────────┐         ┌──────▼──────────┐
    │ app/main.py     │         │ app/main.py     │
    │ 跳过本地验证     │         │ 注册表本地验证   │
    └──────┬──────────┘         └──────┬──────────┘
           │                            │
    ┌──────▼──────────┐         ┌──────▼──────────┐
    │ api/auth.py     │         │ api/auth.py     │
    │ 登录时要求激活码  │         │ 跳过激活码      │
    └──────┬──────────┘         └─────────────────┘
           │
    ┌──────▼─────────────────────────────┐
    │ core/server_license_manager.py     │
    │ ├─ 新格式: Crockford Base32 SDK    │
    │ └─ 旧格式: GET /rpc/activateUsage  │
    └────────────────────────────────────┘
```

### 7.2 激活码格式

#### V1格式 (Crockford Base32)

```
输入: 04BPG-X3ME0-X2YBS-H5RWK-8BHJ6-CTJWD-9R78W-30E1H-KCVG8-TG004-00000-00000-2RVVF-VBK3H-A56C

解码后Payload结构 (46字节):
┌──────────┬─────────┬──────────────────────┬──────────┬────────────┬───────┬───────────────┬────────────┬────────────┬─────────────┬───────┬──────┐
│ Version  │ URL_Len │ Server_URL           │ User_ID  │ Product_ID │ Type  │ Feature_Flags │ Issue_Date │ Expiry_Days│ Max_Devices │ Nonce │ HMAC │
│ 1B (01)  │ 1B (17) │ N bytes UTF-8        │ 4B BE    │ 1B         │ 1B    │ 2B BE         │ 2B BE      │ 2B BE      │ 1B          │ 4B BE │ 4B   │
└──────────┴─────────┴──────────────────────┴──────────┴────────────┴───────┴───────────────┴────────────┴────────────┴─────────────┴───────┴──────┘

字段说明:
  Version:      固定 0x01
  URL_Len:      服务器URL长度
  Server_URL:   授权服务器地址 (如 http://1.94.235.58:8081)
  User_ID:      用户ID (uint32)
  Product_ID:   产品ID (uint8)
  License_Type: 0=试用 1=标准 2=专业 3=企业 4=OEM
  Feature_Flags:功能标志位
  Issue_Date:   自2024-01-01起的天数
  Expiry_Days:  有效期天数 (0=永久)
  Max_Devices:  最大设备数 (0=不限)
  Nonce:        随机数
  HMAC:         4字节 HMAC 签名 (服务器验证)
```

#### 旧格式 (32位十六进制)

```
格式: XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX

8组4位 = 32个十六进制字符:
┌──────────┬────────────────┬─────────────┬──────────┬──────────────┬───────────────┐
│ random_8 │ timestamp_hash │ random_salt │ checksum │ duration_hex │ latest_use_hex│
│ 8位      │ 4位            │ 4位         │ 8位      │ 4位          │ 4位           │
└──────────┴────────────────┴─────────────┴──────────┴──────────────┴───────────────┘

checksum = HMAC-SHA256(random_salt, JSON(data))[:8]
duration = auth_type * 1000 + duration_days (十六进制)
latest_use = 自2020-01-01天数 (FFFF=不限)
```

### 7.3 授权客户端SDK (license_client_sdk/)

#### 功能
- `activate()`: POST /api/v1/license/activate - 激活授权
- `heartbeat()`: POST /api/v1/license/heartbeat - 心跳保活
- `deactivate()`: POST /api/v1/license/deactivate - 解绑设备
- `list_devices()`: GET /api/v1/license/devices - 设备列表

#### 签名机制
- 服务器返回 HTTP头 `X-Response-Signature`
- 客户端使用 RSA-2048 公钥验签 (PKCS1v15 + SHA256)
- 公钥位于 `default_public_key.pem`

### 7.4 授权守卫 (core/license_guard.py)

分散式运行时守卫，通过间接状态 (seed/mask) 校验：

```python
# 四种探针
probe_send_channel()      # 消息发送探针
probe_worker_tick()       # 定时Worker探针
probe_extension_gate()    # 扩展加载探针
probe_inbound_pipeline()  # 入站消息处理探针

# 仅在 server 模式下生效
if LICENSE_MODE == 'server':
    # 执行探针检查
else:
    return True  # 非server模式全部放行
```

### 7.5 本地授权存储 (core/license_manager.py)

在 `local` 模式下，授权信息存储在 Windows 注册表：
```
HKEY_CURRENT_USER\SOFTWARE\WXService\License\
├── LicenseData (REG_BINARY)  # Fernet加密的JSON
├── LastUpdate  (REG_SZ)      # 最后更新时间
└── MachineID   (REG_SZ)      # 机器码 (16位hex)
```

---

## 8. 微信模块详解

### 8.1 微信自动化 (utils/wxauto_wrapper.py - 162KB)

基于 `wxauto` / `wxauto4` 库实现的微信桌面客户端UI自动化：

```python
# 核心功能
- 登录微信 (扫码/自动)
- 发送消息 (文本/图片/文件/表情)
- 接收消息 (实时监听)
- 好友管理 (添加/删除/备注)
- 群管理 (创建/邀请/踢人)
- 朋友圈操作
- 小程序操作
```

**技术原理**: 使用 Windows UI Automation (UIA) 控制微信桌面客户端。

### 8.2 微信服务 (services/wechat_service.py - 228KB)

核心服务，管理所有微信操作：

```
WechatService
├── 账号管理 (多账号切换)
├── 消息收发 (文本/图片/视频/文件/表情/小程序)
├── 联系人管理 (好友/群聊)
├── 自动回复 (关键词/AI)
├── 消息转发
├── 群发功能
├── 会话管理
└── 数据统计
```

### 8.3 微信API (api/wechat.py - 75KB)

REST API 接口，将微信操作封装为HTTP端点：

| 端点 | 方法 | 功能 |
|------|------|------|
| `/wechat/accounts` | GET/POST | 账号管理 |
| `/wechat/login` | POST | 微信登录 |
| `/wechat/messages` | GET | 消息列表 |
| `/wechat/messages/send` | POST | 发送消息 |
| `/wechat/contacts` | GET | 联系人列表 |
| `/wechat/contacts/add` | POST | 添加好友 |
| `/wechat/groups` | GET/POST | 群组管理 |
| `/wechat/groups/{id}/members` | GET | 群成员列表 |

---

## 9. 企业微信模块详解

### 9.1 企业微信第三方应用 (services/wecom_third_party_service.py - 178KB)
### 9.2 企业微信回调处理 (services/wecom_third_party_callback_service.py - 229KB)
### 9.3 企业微信API (api/wecom_third_party.py - 73KB)

支持企业微信第三方应用全生命周期：
- 应用注册/授权
- 消息回调处理
- 通讯录同步
- 外部联系人管理
- 客户群管理
- 消息群发

**消息加解密**：使用 `WXBizMsgCrypt.py` 实现企业微信标准加解密。

### 9.4 企业微信群发 (api/wecom_broadcast.py / services/wecom_third_party_scheduler.py)

支持企业微信群发消息的创建、调度和管理。

---

## 10. 大模型(LLM)模块详解

### 10.1 LLM客户端 (utils/llm_client.py - 81KB)

支持 OpenAI 兼容接口的多厂商LLM客户端：

```python
class LLMClient:
    """统一的LLM调用接口"""
    
    # 支持的厂商
    PROVIDERS = {
        "openai":   "https://api.openai.com/v1",
        "deepseek": "https://api.deepseek.com/v1", 
        "qwen":     "https://dashscope.aliyuncs.com/api/v1",
        "custom":   "用户自定义"
    }
    
    # 核心功能
    async def chat_completion(messages, tools=None, stream=False)
    async def chat_completion_stream(messages, tools=None)
    def count_tokens(text)
    def estimate_cost(usage)
```

### 10.2 LLM服务 (services/llm_service.py - 54KB)

管理聊天会话、消息历史、上下文管理：

```python
class LLMService:
    # 会话管理
    create_session(user_id, config_id)
    get_history(session_id, max_tokens)
    
    # 消息处理
    add_message(session_id, role, content)
    compress_context(session_id)  # 上下文压缩
    
    # 工具调用
    execute_tool_call(tool_name, arguments)
    
    # 多轮对话
    chat(session_id, user_message)
```

### 10.3 上下文压缩 (services/context_compressor.py)

自动管理对话上下文，防止超过token限制：
- 滑动窗口截断
- 摘要压缩
- 重要消息保留

### 10.4 LLM配置 (api/llm.py - 29KB)

管理LLM配置：
- 供应商/模型选择
- API Key 配置
- 提示词模板管理
- 速率限制配置
- 调用日志/统计

---

## 11. 闲鱼模块详解

### 11.1 架构

```
前端页面 → api/xianyu.py → services/xianyu_service.py
                                → xianyu/xianyu_standalone_ws.py (WebSocket)
                                → xianyu/xianyu_browser_client.py (浏览器)
                                    → xianyu/browser_controller.py (CDP控制)
                                    → xianyu/cdp_client.py (CDP协议)
                                → xianyu/xianyu_session.py (会话管理)
                                → xianyu/xianyu_apis.py (API调用)
```

### 11.2 核心组件

| 组件 | 文件 | 功能 |
|------|------|------|
| **CDP客户端** | cdp_client.py | Chrome DevTools Protocol 协议实现 |
| **浏览器控制器** | browser_controller.py | 浏览器启动/控制/页面操作 |
| **会话管理** | xianyu_session.py | cookie/session/登录状态管理 |
| **API端点** | xianyu_apis.py | 闲鱼平台API (发布/消息/搜索) |
| **WebSocket** | xianyu_standalone_ws.py | 独立WS连接，实时消息 |
| **图片上传** | image_uploader.py | 商品图片上传 |
| **浏览器客户端** | xianyu_browser_client.py | 高级操作封装 |
| **工具** | xianyu_utils.py | 辅助函数 |

### 11.3 技术原理

使用 Chrome DevTools Protocol (CDP) 控制本地Chrome浏览器：
1. 启动Chrome (带 `--remote-debugging-port`)
2. 通过WebSocket连接CDP
3. 模拟用户操作 (登录/发布/回复)
4. 监听页面事件 (消息通知等)

---

## 12. 智能回复系统

### 12.1 回复策略层级

```
用户消息
  │
  ├── 1. 精确关键词匹配 (keyword_matcher.py)
  │    └── 匹配成功 → 关键词动作回复
  │
  ├── 2. FAQ语义匹配 (text_similarity.py)
  │    └── 相似度 > 阈值 → FAQ答案回复
  │
  ├── 3. AI大模型回复 (llm_service.py)
  │    └── 调用LLM生成回复
  │
  └── 4. 自动上下文回复 (friend_auto_reply_service.py)
       └── 基于会话历史的智能回复
```

### 12.2 关键词系统 (api/keyword.py + services/keyword_service.py)

- **关键词规则**: 匹配模式 (精确/模糊/正则)
- **动作类型**: 文本回复/图片/链接/小程序/转人工
- **作用域**: 全局/指定群/指定好友
- **优先级**: 数字越大优先级越高

### 12.3 FAQ系统 (api/faq.py + services/faq_service.py)

- 标准问答对管理
- 相似度匹配 (text_similarity.py)
- 分类/标签管理
- 命中率统计

### 12.4 FTS5全文搜索 (services/fts5_search_service.py)

基于SQLite FTS5引擎的全文搜索，用于FAQ快速匹配。

---

## 13. 群发广播系统

### 13.1 统一群发 (api/unified_broadcast.py)

一次性向多个群/好友发送相同消息：
- 选择目标 (群/好友/标签)
- 消息内容 (文本/图片/链接)
- 发送时间 (立即/定时)
- 发送进度跟踪

### 13.2 滴灌群发 (api/drip_broadcast.py)

分时段、分批次的渐进式群发：
- 滴灌策略配置
- 时间间隔控制
- 目标分批
- 发送频率限制
- 防封号策略

### 13.3 定时推送 (api/scheduled_task.py)

基于APScheduler的定时任务系统：
- Cron表达式
- 周期性任务
- 一次性任务
- 任务日志

---

## 14. 工具调用系统

### 14.1 架构

LLM的 Function Calling 工具系统，让AI能够执行实际操作：

```
用户: "帮我给张三发一条消息说你好"
  ↓
LLM: 需要调用 send_notification_tool
  ↓
Tool Execution Manager (core/tool_execution_manager.py)
  ↓
执行工具 → 返回结果 → LLM生成最终回复
```

### 14.2 工具分类

#### 直接动作工具 (tools/*.py)
| 工具 | 功能 |
|------|------|
| send_media_tool | 发送媒体文件 |
| send_notification_tool | 发送通知 |
| send_location_tool | 发送位置 |
| send_at_notification_tool | @提醒 |
| send_personal_card_tool | 发送名片 |
| send_favorite_tool | 发送收藏 |
| create_order_tool | 创建订单 |
| update_order_tool | 更新订单 |
| query_order_tool | 查询订单 |
| set_friend_remark_tag_tool | 设置好友备注 |
| switch_session_mode_tool | 切换会话模式 |
| clear_session_chat_history_tool | 清除聊天记录 |
| python_code_executor_tool | 执行Python代码 |

#### 智能体工具 (tools/assistant/*.py)
| 工具 | 功能 |
|------|------|
| create_faq / update_faq / delete_faq | FAQ管理 |
| create_keyword / update_keyword | 关键词管理 |
| create_keyword_action | 创建关键词动作 |
| create_group | 创建群组 |
| query_faqs / query_keywords / query_groups | 查询 |
| query_orders / get_order_detail | 订单查询 |
| query_messages | 消息查询 |
| get_runtime_diagnostics | 运行时诊断 |
| extract_faq_from_chat | 从聊天提取FAQ |
| update_group_auto_reply | 更新群自动回复 |
| update_group_llm_prompt | 更新群LLM提示词 |
| update_system_config | 更新系统配置 |
| execute_python | 执行Python代码 |

---

## 15. 插件扩展系统

### 15.1 架构 (core/extension_manager.py)

```
ExtensionManager
├── 插件注册/卸载
├── 插件启停控制
├── 插件依赖检查
└── 钩子(Hook)系统
```

### 15.2 内置插件 (services/plugins/)

| 插件 | 功能 | 文件大小 |
|------|------|----------|
| vehicle_insurance | 车辆保险管理 | 42KB |
| vehicle_insurance_policy | 车险保单管理 | 51KB |
| vehicle_product | 车辆产品管理 | 12KB |
| card_recharge | 卡券充值 | 38KB |
| echarge | 电子充值 | 35KB |
| checkin | 签到管理 | 32KB |
| image_reply | 图片自动回复 | 23KB |
| file_search | 文件搜索 | 18KB |
| customer_search_and_create | 客户搜索创建 | 9KB |

---

## 16. 前端架构

### 16.1 技术栈

- **框架**: Vue 3 (Composition API)
- **构建**: Vite 5+
- **UI库**: Ant Design Vue 4
- **路由**: Vue Router 4
- **状态**: Pinia / reactive
- **HTTP**: Axios / Fetch

### 16.2 主要页面

| 页面 | 组件文件 | 功能 |
|------|----------|------|
| 登录页 | Login-*.js | 用户名/密码/激活码 |
| 仪表盘 | Dashboard-*.js | 概览统计 |
| 订单管理 | OrderList/OrderForm/OrderDetail | 订单CRUD |
| 客户管理 | CustomerList/CustomerDetail/CustomerForm | 客户信息 |
| 系统配置 | system-config-*.js | 参数设置 |
| 统计报表 | statistics-*.js | 数据可视化 |
| 群发管理 | Broadcast-*/broadcast-* | 群发配置 |
| 群组管理 | groups-*.js | 群/聊天管理 |
| 微信配置 | wechat-* | 微信账号配置 |
| 企业微信 | wecomThirdParty-* | WeCom管理 |
| 闲鱼 | XianyuItemPicker-* | 闲鱼商品选择 |

### 16.3 构建产物 (static/assets/)

Vite 编译产物使用内容哈希命名，如：
- `index-s_A5r9kM.js` (552KB - 主应用包)
- `DataTable-DtW8c6pd.js` (106KB)
- `DatePicker-CpW3i1N4.js` (80KB)

---

## 17. 部署指南

### 17.1 运行环境要求

```
操作系统: Windows 10/11 (微信自动化需要Windows)
Python: 3.14
Chrome: 最新版 (闲鱼自动化需要)
微信客户端: 最新版
内存: >= 4GB
磁盘: >= 2GB
```

### 17.2 从源码运行

```bash
# 1. 安装Python依赖
pip install fastapi uvicorn sqlalchemy pydantic-settings
pip install wxauto openai cryptography
pip install apscheduler alembic python-jose
pip install httpx aiohttp websockets

# 2. 配置环境
cp .env.example .env
# 编辑 .env 配置数据库、JWT密钥等

# 3. 初始化数据库
python -c "from database.init_db import init_database; init_database()"

# 4. 运行服务
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 5. 访问
# http://localhost:8000 - 前端页面
# http://localhost:8000/api/v1/ping - API健康检查
# http://localhost:8000/docs - Swagger API文档
```

### 17.3 打包为EXE

```bash
pip install pyinstaller

pyinstaller --onefile \
    --add-data "static;static" \
    --add-data "migrations;migrations" \
    --hidden-import=wxauto \
    --hidden-import=cryptography \
    run.py
```

### 17.4 使用打包好的EXE

直接运行 `冰石微信闲鱼智能体.exe`：
- 自动解压到临时目录
- 启动FastAPI服务
- 自动打开浏览器到 `http://localhost:8000`

---

## 18. 开发指南

### 18.1 添加新的API端点

1. 在 `api/` 下创建新的路由文件
```python
# api/new_feature.py
from fastapi import APIRouter, Depends
router = APIRouter()

@router.get("/items")
async def get_items():
    return {"items": []}
```

2. 在 `api/router.py` 注册路由
```python
from .new_feature import router as new_feature_router
api_router.include_router(new_feature_router, prefix="/new-feature", tags=["新功能"])
```

### 18.2 添加新的数据模型

1. 在 `models/` 创建模型文件
```python
# models/new_model.py
from sqlalchemy import Column, Integer, String
from database.base import Base

class NewModel(Base):
    __tablename__ = "new_table"
    id = Column(Integer, primary_key=True)
    name = Column(String)
```

2. 在 `models/__init__.py` 导入模型

3. 创建迁移
```bash
alembic revision --autogenerate -m "add new model"
alembic upgrade head
```

### 18.3 添加新的LLM工具

1. 在 `tools/` 创建工具文件
```python
# tools/my_new_tool.py
def get_tool_definition():
    return {
        "type": "function",
        "function": {
            "name": "my_new_tool",
            "description": "工具描述",
            "parameters": { ... }
        }
    }

async def execute_my_new_tool(arguments, db_session):
    # 实现工具逻辑
    return {"result": "success"}
```

2. 在 `tools/__init__.py` 注册工具

### 18.4 添加新的扩展插件

1. 在 `services/plugins/` 创建插件服务
2. 在 `core/` 创建插件管理器
3. 通过 `core/extension_manager.py` 注册

### 18.5 常见任务

```bash
# 数据库操作
alembic upgrade head          # 升级到最新
alembic downgrade -1          # 回滚一个版本
alembic revision --autogenerate -m "描述"   # 自动生成迁移

# 调试
set DEBUG=true
python -m uvicorn app.main:app --reload

# API文档
# 运行后访问 http://localhost:8000/docs
```

---

## 19. 安全与授权绕过说明

### 19.1 授权机制概述

本系统包含完整的软件授权保护机制：
- 支持服务器远程授权 (server模式)
- 支持本地注册表授权 (local模式)
- 激活码支持Crockford Base32和32位Hex两种格式
- RSA-2048签名验证服务器响应
- 分散式运行时守卫 (seed/mask间接校验)
- 机器指纹绑定 (CPU/主板/BIOS)

### 19.2 授权绕过分析

授权模式由 `config/license_mode.py` 控制：
- `LICENSE_MODE = 'server'`: 需要远程服务器激活
- `LICENSE_MODE = 'local'` 或其他值: 所有守卫放行

修改此值为非'server'即可永久绕过所有授权检查。配合 `setup_license.py` 创建注册表本地授权可避免启动时的本地验证。

### 19.3 工具说明

| 工具 | 用途 |
|------|------|
| `patch_binary_v2.py` | 修改打包后EXE的授权模式 |
| `setup_license.py` | 预置注册表本地授权 |
| `license_tool.py` | 激活码生成/解码工具 |
| `decode_license.py` | 激活码解析器 |

### 19.4 攻击面分析 (红队视角)

```
攻击面1: config/license_mode.py
  - 控制全局授权行为
  - 修改 'server' → 任意值即可绕过

攻击面2: core/license_status.py
  - _server_license_valid 默认 True
  - set_server_license_valid() 可被hook

攻击面3: core/license_guard.py
  - 四个探针在非server模式返回True
  - _is_server_mode() 可被patch

攻击面4: api/auth.py
  - LICENSE_MODE == 'server' 的分支包含激活码验证
  - 修改LICENSE_MODE可跳过

攻击面5: 注册表 HKCU\SOFTWARE\WXService\License
  - 本地授权存储
  - 可通过 setup_license.py 写入永久授权

攻击面6: RSA签名验证
  - default_public_key.pem 可被替换
  - 替换后可运行伪造的授权服务器
```

---

## 附录

### A. 关键文件索引

| 文件 | 大小 | 重要性 | 说明 |
|------|------|--------|------|
| app/main.py | 30KB | ★★★★★ | 应用入口 |
| config/settings.py | 5KB | ★★★★★ | 全局配置 |
| config/license_mode.py | 175B | ★★★★★ | 授权开关 |
| api/auth.py | 22KB | ★★★★★ | 认证+授权 |
| api/router.py | 4KB | ★★★★ | 路由聚合 |
| core/license_manager.py | 30KB | ★★★★ | 本地授权 |
| core/server_license_manager.py | 15KB | ★★★★ | 远程授权 |
| core/license_codec.py | 7KB | ★★★ | 激活码编解码 |
| core/middleware.py | 9KB | ★★★★ | 中间件 |
| core/dependencies.py | 12KB | ★★★ | 依赖注入 |
| database/base.py | 770B | ★★★★ | 数据库配置 |
| database/init_db.py | 32KB | ★★★ | 数据库初始化 |
| database/seed_data.py | 139KB | ★★ | 种子数据 |
| services/wechat_service.py | 228KB | ★★★★★ | 微信核心服务 |
| services/llm_service.py | 54KB | ★★★★ | LLM服务 |
| services/xianyu_service.py | 59KB | ★★★ | 闲鱼服务 |
| utils/wxauto_wrapper.py | 162KB | ★★★★★ | 微信自动化 |
| utils/llm_client.py | 81KB | ★★★★ | LLM客户端 |
| xianyu/xianyu_standalone_ws.py | 31KB | ★★★ | 闲鱼WS |
| xianyu/cdp_client.py | 11KB | ★★★ | CDP协议 |
| license_client_sdk/client.py | 7KB | ★★★ | 授权SDK |
| license_client_sdk/signing.py | 2KB | ★★★ | RSA验签 |

### B. 第三方依赖清单

```
核心框架:
  fastapi>=0.121        uvicorn>=0.38
  sqlalchemy>=2.0       alembic>=1.17
  pydantic>=2.12        pydantic-settings>=2.12

AI/LLM:
  openai>=2.8           httpx>=0.28

认证:
  python-jose>=3.5      passlib>=1.7
  bcrypt                python-multipart

微信:
  wxauto                wxauto4

数据处理:
  pandas>=2.3           openpyxl>=3.1
  numpy>=2.3

消息队列:
  aiokafka>=0.12

浏览器自动化:
  websockets>=15.0      (Chrome CDP)

安全:
  cryptography>=46.0    pycryptodome

工具:
  jieba>=0.42           apscheduler>=3.11
  python-dotenv>=1.2    psutil>=7.1
  tenacity>=9.1         pyperclip
  pillow>=12.0          tzdata
  colorama              aiofiles
  watchfiles
```

---

**文档版本**: 1.0  
**最后更新**: 2026年7月1日  
**适用版本**: 冰石微信闲鱼智能体 1.0.0
