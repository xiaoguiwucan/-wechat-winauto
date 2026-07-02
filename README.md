# 🧊 冰石微信闲鱼智能体

<div align="center">

**基于 FastAPI + Vue 3 的智能微信客服机器人系统**

集成 ChatGPT/DeepSeek/通义千问 大模型 | 支持闲鱼自动化 | 企业微信管理

[![Python](https://img.shields.io/badge/Python-3.14-blue)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.121-009688)](https://fastapi.tiangolo.com)
[![Vue](https://img.shields.io/badge/Vue-3.x-4FC08D)](https://vuejs.org)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

</div>

---

## 📖 目录

- [功能概览](#-功能概览)
- [系统架构](#-系统架构)
- [技术栈](#-技术栈)
- [快速开始](#-快速开始)
- [项目结构](#-项目结构)
- [核心模块详解](#-核心模块详解)
  - [微信自动化](#微信自动化)
  - [企业微信集成](#企业微信集成)
  - [大模型AI](#大模型ai)
  - [闲鱼平台集成](#闲鱼平台集成)
  - [智能回复引擎](#智能回复引擎)
  - [群发广播系统](#群发广播系统)
  - [LLM工具调用](#llm工具调用)
  - [插件扩展系统](#插件扩展系统)
- [API接口一览](#-api接口一览)
- [数据库设计](#-数据库设计)
- [前端界面](#-前端界面)
- [部署说明](#-部署说明)
- [开发文档](#-开发文档)
- [免责声明](#-免责声明)

---

## 🎯 功能概览

| 模块 | 功能 | 状态 |
|------|------|:----:|
| 🤖 **微信机器人** | 多账号管理、自动回复、好友/群管理、消息收发 | ✅ |
| 🏢 **企业微信** | 第三方应用、消息回调、通讯录、客户群 | ✅ |
| 🐟 **闲鱼自动化** | CDP浏览器控制、商品发布、消息回复、图片上传 | ✅ |
| 🧠 **大模型AI** | OpenAI/DeepSeek/通义千问、工具调用、上下文压缩 | ✅ |
| 💬 **智能回复** | 关键词匹配、FAQ问答、AI语义理解、多轮对话 | ✅ |
| 📢 **群发广播** | 统一群发、滴灌群发、定时推送、AB测试 | ✅ |
| 📊 **数据统计** | 消息统计、用户分析、运营报表、仪表盘 | ✅ |
| 📦 **订单管理** | 客户订单CRUD、状态跟踪、商品管理 | ✅ |
| 🔌 **插件扩展** | 车险、充值、签到、图片回复等9个插件 | ✅ |
| 🔐 **授权系统** | 远程服务器验证、RSA签名、机器指纹绑定 | ✅ |

---

## 🏗 系统架构

```
┌──────────────────────────────────────────────────┐
│               Vue 3 + Ant Design Vue              │
│                  前端 SPA (:8000)                  │
└────────────────────┬─────────────────────────────┘
                     │  HTTP REST API
┌────────────────────▼─────────────────────────────┐
│              FastAPI 路由层 (api/)                 │
│    26个路由模块 | Pydantic验证 | JWT认证          │
└────────────────────┬─────────────────────────────┘
                     │
┌────────────────────▼─────────────────────────────┐
│              业务服务层 (services/)                │
│    59个服务 | 工作流编排 | Kafka消息队列           │
└────────────────────┬─────────────────────────────┘
                     │
┌────────────────────▼─────────────────────────────┐
│              核心层 (core/)                        │
│    授权管理 | 中间件 | 依赖注入 | 扩展管理         │
└────────────────────┬─────────────────────────────┘
                     │
┌────────────────────▼─────────────────────────────┐
│        数据层 (models/ + database/)               │
│    SQLAlchemy ORM | Alembic迁移 | SQLite          │
└──────────────────────────────────────────────────┘

外部集成:
  ├── 微信客户端 (wxauto/wxauto4 UI自动化)
  ├── 企业微信API (WXBizMsgCrypt加解密)
  ├── Chrome DevTools Protocol (闲鱼CDP控制)
  ├── OpenAI/DeepSeek/通义千问 (LLM)
  └── Apache Kafka (消息队列)
```

---

## 🛠 技术栈

### 后端
| 技术 | 版本 | 用途 |
|------|------|------|
| **Python** | 3.14 | 主语言 |
| **FastAPI** | 0.121 | Web框架 |
| **Uvicorn** | 0.38 | ASGI服务器 |
| **SQLAlchemy** | 2.0 | ORM |
| **Alembic** | 1.17 | 数据库迁移 |
| **Pydantic** | 2.12 | 数据验证 |
| **APScheduler** | 3.11 | 定时任务 |
| **aiokafka** | 0.12 | 消息队列 |

### 前端
| 技术 | 用途 |
|------|------|
| **Vue 3** | 前端框架 |
| **Vite** | 构建工具 |
| **Ant Design Vue 4** | UI组件库 |
| **Vue Router 4** | 路由 |
| **Axios** | HTTP客户端 |

### AI/自动化
| 技术 | 用途 |
|------|------|
| **OpenAI SDK** | LLM调用 |
| **wxauto/wxauto4** | 微信UI自动化 |
| **CDP** | Chrome浏览器控制 |
| **jieba** | 中文分词 |
| **FTS5** | 全文搜索 |

---

## 🚀 快速开始

### 方式一：下载Release（推荐）

👉 **[下载 v1.0.0 免激活版](https://github.com/xiaoguiwucan/-wechat-winauto/releases/latest)**

下载 `release/` 目录，右键 `启动.ps1` → 使用PowerShell运行，自动完成授权并启动。

> 💡 `启动.ps1` 只需运行一次，之后直接双击exe即可。

### 方式二：源码运行

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 初始化数据库
python -c "from database.init_db import init_database; init_database()"

# 3. 启动服务
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

访问 `http://localhost:8000` 打开管理界面，`/docs` 查看API文档。

### Release 文件说明

| 文件 | 说明 |
|------|------|
| `release/license_tool.exe` | 激活码生成器（免Python环境） |

> ⚠️ 主程序exe超过GitHub 100MB限制，请使用源码运行或自行打包。

---

## 📁 项目结构

```
项目源码/
├── app/                       # FastAPI应用入口
│   └── main.py                # 应用工厂、生命周期管理 (658行)
│
├── api/                       # API路由层 (26个模块)
│   ├── router.py              # 中央路由聚合
│   ├── auth.py                # 认证/登录 (612行)
│   ├── wechat.py              # 微信管理 (75KB)
│   ├── wecom_third_party.py   # 企业微信第三方 (73KB)
│   ├── llm.py                 # 大模型管理 (29KB)
│   ├── order.py               # 订单管理 (31KB)
│   ├── product.py             # 商品管理 (45KB)
│   └── ...                    # 共26个模块
│
├── services/                  # 业务服务层 (59个模块)
│   ├── wechat_service.py      # 微信服务 (228KB)
│   ├── llm_service.py         # LLM服务 (54KB)
│   ├── xianyu_service.py      # 闲鱼服务 (59KB)
│   ├── kafka_client.py        # Kafka客户端
│   └── plugins/               # 插件子包 (9个插件)
│
├── core/                      # 核心模块 (24个文件)
│   ├── license_manager.py     # 本地授权管理 (804行)
│   ├── server_license_manager.py  # 远程授权验证
│   ├── license_codec.py       # 激活码编解码
│   ├── middleware.py           # 自定义中间件
│   ├── dependencies.py        # FastAPI依赖注入
│   └── extension_manager.py   # 扩展/插件管理
│
├── models/                    # ORM模型 (22个)
├── schemas/                   # Pydantic Schema (23个)
├── database/                  # 数据库层
│   ├── base.py                # SQLAlchemy引擎
│   ├── init_db.py             # 数据库初始化 (701行)
│   └── seed_data.py           # 种子数据 (139KB)
│
├── tools/                     # LLM工具定义 (42个)
│   ├── send_media_tool.py     # 发送媒体
│   ├── create_order_tool.py   # 创建订单
│   ├── python_code_executor_tool.py  # Python代码执行
│   └── assistant/             # 智能体子工具 (21个)
│
├── utils/                     # 工具模块 (39个)
│   ├── wxauto_wrapper.py      # 微信UI自动化包装 (162KB)
│   ├── llm_client.py          # LLM客户端 (81KB)
│   └── WXBizMsgCrypt.py       # 微信消息加解密
│
├── xianyu/                    # 闲鱼模块 (11个)
│   ├── cdp_client.py          # Chrome DevTools Protocol
│   ├── browser_controller.py  # 浏览器自动化
│   ├── xianyu_standalone_ws.py  # WebSocket实时消息
│   └── image_uploader.py      # 图片上传
│
├── static/                    # 前端 (166个文件, 2.4MB)
│   └── assets/                # Vue+Vite编译产物
│
├── migrations/                # 数据库迁移 (36个版本)
├── license_client_sdk/        # 授权客户端SDK
├── release/                   # 打包发布文件
│
├── DEVELOPMENT.md             # 完整开发文档 (51KB)
├── patch_binary_v2.py         # 二进制补丁工具
├── setup_license.py           # 注册表授权预置
├── license_tool.py            # 激活码生成/解码
└── decode_license.py          # 激活码解码器
```

---

## 🔍 核心模块详解

### 微信自动化

基于 `wxauto` / `wxauto4` 的 Windows UI Automation 技术，控制微信桌面客户端：

| 能力 | 说明 |
|------|------|
| 消息收发 | 文本/图片/视频/文件/表情/小程序 |
| 好友管理 | 添加/删除/备注/标签 |
| 群管理 | 创建/邀请/踢人/群公告 |
| 自动回复 | 关键词/AI/上下文 |
| 消息转发 | 群间转发/多账号 |

> 核心文件: `utils/wxauto_wrapper.py` (162KB), `services/wechat_service.py` (228KB)

### 企业微信集成

支持企业微信第三方应用全生命周期管理：

- 📱 应用注册与授权
- 📨 消息回调处理（加解密）
- 📇 通讯录同步
- 👥 外部联系人管理
- 📢 客户群消息群发

> 核心文件: `services/wecom_third_party_callback_service.py` (229KB), `utils/WXBizMsgCrypt.py`

### 大模型AI

统一的LLM调用接口，支持多厂商：

```python
# 支持的模型提供商
- OpenAI (GPT-4o, GPT-3.5)
- DeepSeek (V4-Flash, V3)
- 通义千问 (Qwen-Plus, Qwen-Max)
- 自定义兼容接口
```

**核心能力**:
- 💬 多轮对话 + 上下文压缩
- 🔧 Function Calling 工具调用
- 📊 Token计数 + 费用估算
- 🔄 流式输出 + 重试机制
- 📝 提示词模板管理

> 核心文件: `utils/llm_client.py` (81KB), `services/llm_service.py` (54KB), `services/context_compressor.py`

### 闲鱼平台集成

使用 Chrome DevTools Protocol (CDP) 控制浏览器，实现闲鱼自动化：

```
Chrome浏览器 ←→ CDP WebSocket ←→ cdp_client.py
                                    ↓
                            browser_controller.py
                                    ↓
                    ┌───────────────┼───────────────┐
                    ↓               ↓               ↓
              发布商品          消息回复          图片上传
```

> 核心文件: `xianyu/cdp_client.py`, `xianyu/browser_controller.py`, `xianyu/xianyu_standalone_ws.py` (31KB)

### 智能回复引擎

四级回复策略，逐级匹配：

```
用户消息
  ├── ① 精确关键词匹配 → 触发预设动作
  ├── ② FAQ语义匹配 → 返回标准答案
  ├── ③ AI大模型回复 → 智能生成
  └── ④ 上下文回复 → 基于历史对话
```

| 组件 | 技术 | 文件 |
|------|------|------|
| 关键词匹配 | 精确/模糊/正则 | `utils/keyword_matcher.py` |
| FAQ匹配 | 文本相似度 | `utils/text_similarity.py` |
| 全文搜索 | SQLite FTS5 | `services/fts5_search_service.py` |
| AI回复 | LLM + 上下文 | `services/intelligent_reply_service.py` |

### 群发广播系统

| 类型 | 说明 |
|------|------|
| **统一群发** | 一次性向多群/多好友发送 |
| **滴灌群发** | 分批分时段渐进式发送 |
| **定时推送** | Cron/周期/一次性任务 |

### LLM工具调用

AI可调用的实际操作工具（Function Calling）：

**直接动作**:
`send_media` · `send_notification` · `send_location` · `create_order` · `update_order` · `set_friend_remark` · `switch_session_mode` · `python_code_executor`

**智能体工具**:
`create_faq` · `create_keyword` · `create_group` · `query_messages` · `extract_faq_from_chat` · `get_runtime_diagnostics` · `update_system_config`

### 插件扩展系统

9个内置插件，可插拔架构：

| 插件 | 功能 |
|------|------|
| 🚗 vehicle_insurance | 车辆保险管理 |
| 📋 vehicle_insurance_policy | 车险保单 |
| 🚙 vehicle_product | 车辆产品 |
| 💳 card_recharge | 卡券充值 |
| ⚡ echarge | 电子充值 |
| ✅ checkin | 签到管理 |
| 🖼 image_reply | 图片自动回复 |
| 📁 file_search | 文件搜索 |
| 👤 customer_search_and_create | 客户搜索创建 |

---

## 📡 API接口一览

| 前缀 | 标签 | 功能 |
|------|------|------|
| `/auth` | 认证 | 登录/登出/Token/个人信息 |
| `/faq` | FAQ | 常见问题CRUD |
| `/keywords` | 关键词 | 关键词规则管理 |
| `/products` | 商品 | 商品信息CRUD |
| `/wechat` | 微信 | 账号/消息/联系人/群管理 |
| `/llm` | AI | LLM配置/会话/对话 |
| `/wecom` | 企业微信 | 企业微信管理 |
| `/wecom_third_party` | WeCom第三方 | 第三方应用管理 |
| `/orders` | 订单 | 客户订单CRUD |
| `/statistics` | 统计 | 数据报表分析 |
| `/system` | 系统 | 系统配置/监控 |
| `/unified-broadcast` | 群发 | 统一群发管理 |
| `/drip-broadcast` | 滴灌 | 滴灌群发管理 |
| `/scheduled-tasks` | 定时 | 定时任务管理 |
| `/xianyu` | 闲鱼 | 闲鱼商品/消息 |
| `/extensions` | 扩展 | 插件管理 |
| `/assistant` | 助手 | AI智能体管理 |
| `/ping` | 健康 | API健康检查 |

完整API文档启动后访问 `http://localhost:8000/docs`

---

## 🗄 数据库设计

- **引擎**: SQLite (可切换MySQL/PostgreSQL)
- **迁移**: 36个Alembic版本 (2025.07 → 2026.05)
- **核心表**: User, WechatAccount, WechatGroup, Product, Order, Customer, FAQ, KeywordRule, LLMConfig, ScheduledTask, DripBroadcast, SystemConfig 等40+张表

---

## 🖥 前端界面

| 页面 | 说明 |
|------|------|
| 仪表盘 | 数据概览/实时统计 |
| 订单管理 | 订单列表/详情/编辑 |
| 客户管理 | 客户信息/跟进记录 |
| 微信管理 | 账号/群/联系人配置 |
| 群发管理 | 统一群发/滴灌群发 |
| 智能回复 | 关键词/FAQ/AI配置 |
| 统计分析 | 图表/报表/导出 |
| 系统配置 | 参数/日志/监控 |
| 闲鱼管理 | 商品选择/发布 |
| 企业微信 | 第三方应用管理 |

---

## 📦 部署说明

### 环境要求
- Windows 10/11 x64
- 微信桌面客户端
- Chrome浏览器 (闲鱼功能)

### 配置文件 (.env)
```env
HOST=0.0.0.0
PORT=8000
DATABASE_URL=sqlite:///./wxservice.db
JWT_SECRET_KEY=你的密钥
```

### 打包为EXE
```bash
pyinstaller --onefile --add-data "static;static" run.py
```

---

## 📚 开发文档

完整开发文档见 [DEVELOPMENT.md](DEVELOPMENT.md)，涵盖：
- 系统架构详解
- 配置系统
- 数据库设计
- API完整文档
- 授权系统分析
- 各模块详解（微信/企业微信/LLM/闲鱼/群发/工具/插件）
- 部署指南
- 开发指南
- 安全分析

---

## ⚠️ 免责声明

本项目仅供学习研究使用。使用者应遵守相关法律法规及平台服务条款，不得用于违法违规用途。

---

<div align="center">
  <sub>Made with ❤️ by icebot</sub>
</div>
