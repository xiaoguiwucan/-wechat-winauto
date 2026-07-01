"""
种子数据初始化
"""
from database.base import SessionLocal
from models.faq import FAQ
from models.assistant_faq import AssistantFAQ
from models.keyword import Keyword
from models.product import Product
from models.system_config import SystemConfig, LogConfig
from config.logging import db_logger
from services.assistant_faq_service import AssistantFAQService


ASSISTANT_FAQ_DOC_VERSION = "2026-03-22b"
ASSISTANT_FAQ_SEED_ITEMS = [
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "安装登录",
        "question": "系统首次安装后怎么登录后台？",
        "answer": "先安装并登录微信客户端，打开任意一个聊天窗口，再运行冰石微信智能客服系统.exe。启动完成后浏览器会自动打开后台页面，使用默认账号 admin/admin123 登录。",
        "keywords": ["安装", "登录", "admin", "后台"],
        "priority": True,
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "快速上手",
        "question": "3步开始用分别是什么？",
        "answer": "第1步登录后台；第2步确认微信已连接；第3步按需配置大模型或自定义规则与群。完成后用另一个微信号发送“你好”等关键词验证自动回复。",
        "keywords": ["3步", "快速上手", "自动回复"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信连接",
        "question": "为什么要先在微信里点开一个聊天窗口？",
        "answer": "因为系统基于 UI 自动化与微信客户端配合运行，不先打开聊天窗口时机器人可能找不到微信窗口，导致连接或发送失败。",
        "keywords": ["微信窗口", "找不到窗口", "连接失败"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "大模型",
        "question": "怎么开启大模型智能回复？",
        "answer": "进入“大模型设置 -> 大模型配置管理”，填写已申请的 API Key，并将目标模型设为默认/活跃。未命中关键词和 FAQ 时系统才会调用大模型。",
        "keywords": ["大模型设置", "API Key", "默认模型"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "大模型",
        "question": "使用大模型的简要步骤是什么？",
        "answer": "在左侧菜单进入“大模型设置 -> 大模型配置管理”。\n1）选择要使用的模型（如 DeepSeek 或通义千问）。\n2）配置该模型的 API Key，并将该模型设为“默认”。\n3）DeepSeek 申请地址：https://platform.deepseek.com/；登录后在左上角的 API Key 菜单创建 API Key。模型需要充值后才可以使用。\n4）通义千问等其它模型可参考官方渠道申请与配置。",
        "keywords": ["大模型配置管理", "API Key", "默认模型", "DeepSeek"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "回复流程",
        "question": "机器人回复顺序是什么？",
        "answer": "先关键词匹配，再常见问题匹配，最后才调用大模型。大模型阶段会结合群提示词、群知识、FAQ、商品信息及最近聊天记录。",
        "keywords": ["回复顺序", "关键词", "FAQ", "大模型"],
        "priority": True,
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "聊天配置管理",
        "question": "添加了群组后为什么不能关闭聊天窗口？",
        "answer": "系统依赖微信客户端中已打开的群窗口收发消息。关闭窗口后机器人可能无法获取新消息，发送消息也可能失败。",
        "keywords": ["聊天配置管理", "关闭窗口", "发送失败"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "系统配置",
        "question": "如何让机器人监听所有好友和群？",
        "answer": "在“微信管理 -> 系统配置管理”中开启“监听所有群组”，并按需配置监听间隔。该模式下回复参数对应“__回复所有人消息配置__”群组。",
        "keywords": ["监听所有群组", "系统配置管理"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "排查",
        "question": "自动回复没反应时先检查什么？",
        "answer": "先检查关键词或 FAQ 是否已启用、目标群是否已添加且窗口未关闭、若依赖大模型则确认模型配置已设为活跃。",
        "keywords": ["自动回复没反应", "排查", "FAQ启用"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "测试",
        "question": "为什么我用当前登录微信号发消息不会触发回复？",
        "answer": "系统默认不处理当前登录微信号自己发出的消息。请使用另一个微信号在群聊或私聊中发送测试消息。",
        "keywords": ["测试", "当前账号", "不回复"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "运维",
        "question": "数据库升级、备份和重启在哪里操作？",
        "answer": "在“账号与系统管理 -> 系统管理”中执行升级数据库、备份数据库和重启系统。建议管理员在维护窗口操作。",
        "keywords": ["升级数据库", "备份数据库", "重启系统"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼上手",
        "question": "闲鱼机器人如何3步启用？",
        "answer": "第1步登录后台；第2步到“闲鱼客服管理 -> 账号配置”新建账号并启动完成浏览器登录；第3步在“宝贝聊天配置”开启自动回复及关键词/常用问答/大模型等开关。",
        "keywords": ["闲鱼", "3步", "账号配置", "宝贝聊天配置"],
        "priority": True,
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼连接",
        "question": "闲鱼账号启动后为什么要保持浏览器窗口不关闭？",
        "answer": "启动闲鱼会话后浏览器窗口用于维持登录与会话连接，关闭后会断线，自动回复会失效。",
        "keywords": ["闲鱼启动", "浏览器窗口", "断线"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "数据来源",
        "question": "闲鱼的关键词和常见问答在哪里维护？",
        "answer": "闲鱼与微信共用同一套“智能客服配置”中的关键词和常见问题数据，不在闲鱼菜单里单独维护内容。",
        "keywords": ["共用", "关键词", "常见问题", "智能客服配置"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "回复流程",
        "question": "闲鱼消息的回复顺序是什么？",
        "answer": "先关键词匹配，再常见问题匹配，最后在开启了大模型智能回复时才调用大模型。",
        "keywords": ["闲鱼回复顺序", "关键词", "FAQ", "大模型"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "宝贝配置",
        "question": "宝贝聊天配置里必须打开哪些开关才会自动回复？",
        "answer": "至少要开启“自动回复”；再按需要开启“关键词检测”“常用问答回复”和“大模型智能回复”。若设置了触发词，消息还必须包含触发词。",
        "keywords": ["自动回复", "关键词检测", "常用问答回复", "触发词"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "过滤规则",
        "question": "账号配置中的宝贝白名单和黑名单有什么区别？",
        "answer": "白名单模式只回复被选中的宝贝；黑名单模式不回复被选中的宝贝。被排除的宝贝通常只保存消息不自动回复。",
        "keywords": ["白名单", "黑名单", "宝贝过滤"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "人工接管",
        "question": "闲鱼人工接管命令如何生效？",
        "answer": "在“闲鱼客服管理 -> 系统配置管理”配置人工接管命令后，在会话中发送该命令可切换自动回复开关；若配置了提示信息会同时通知买家。",
        "keywords": ["人工接管", "命令", "系统配置管理"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "发送策略",
        "question": "闲鱼回复发送间隔怎么控制？",
        "answer": "在“系统配置管理”中配置最低发送间隔和延时范围。系统会按该规则延迟发送，避免回复过于密集。",
        "keywords": ["发送间隔", "延时范围", "系统配置"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "排查",
        "question": "闲鱼自动回复没反应该怎么排查？",
        "answer": "检查宝贝聊天配置是否已开启自动回复及相关开关、账号配置是否因白/黑名单过滤掉该宝贝，以及是否触发了人工接管导致自动回复关闭。",
        "keywords": ["闲鱼没反应", "排查", "人工接管", "白名单"],
        "priority": True,
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "大模型",
        "question": "闲鱼想用大模型但没有回复怎么办？",
        "answer": "先在“大模型设置 -> 大模型配置管理”中配置 API Key 并设默认模型，再在对应宝贝聊天配置中开启“大模型智能回复”，必要时补充 AI 提示词。",
        "keywords": ["闲鱼大模型", "API Key", "提示词"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "访问方式",
        "question": "系统启动后如何再次访问管理后台？",
        "answer": "可直接在浏览器输入后台地址（如 http://localhost:8000）或管理员提供的地址访问，无需每次都从程序自动打开页面进入。",
        "keywords": ["后台地址", "再次访问", "localhost"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "想配置关键词和常见问题，应该进哪个菜单？",
        "answer": "进入“智能客服配置”，在其中使用“关键词触发回复”和“常见问题与回答”两个子菜单进行配置。",
        "keywords": ["智能客服配置", "关键词触发回复", "常见问题与回答"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "想管理要服务的微信群，入口在哪？",
        "answer": "进入“微信管理 -> 聊天配置管理”。添加群后系统会在微信客户端打开对应聊天窗口，请不要关闭窗口。",
        "keywords": ["聊天配置管理", "微信管理", "添加群"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "想看收发消息记录，在哪里查看？",
        "answer": "进入“微信管理 -> 消息管理”查看和管理机器人接收与发送的消息记录。",
        "keywords": ["消息管理", "收发记录", "日志"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "想做定时群发消息，入口在哪？",
        "answer": "进入“微信管理 -> 消息群发”，可配置一次性、每日、每周、每月等定时发送任务，支持文本或图片。",
        "keywords": ["消息群发", "定时发送", "每周"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "想管理微信连接状态和多账号配置，在哪里？",
        "answer": "进入“微信管理 -> 微信账号配置”查看连接状态并配置多账号对应的系统参数。",
        "keywords": ["微信账号配置", "多账号", "连接状态"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "菜单导航",
        "question": "文件上传管理在哪里？",
        "answer": "进入“微信管理 -> 文件上传管理”，上传后的图片或文件可用于欢迎词、群发消息等场景。",
        "keywords": ["文件上传管理", "图片", "附件"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "微信群里的触发词是做什么的？",
        "answer": "触发词用于控制机器人是否响应群消息。通常只有消息包含触发词（如 @机器人）时才触发自动回复，避免回复所有群消息。",
        "keywords": ["触发词", "@机器人", "群消息"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "欢迎词支持哪些内容格式？",
        "answer": "欢迎词支持文本、图片或文件。可使用 {_member_} 变量代表新成员昵称；图片/文件需要填写可访问的绝对路径。",
        "keywords": ["欢迎词", "{_member_}", "图片", "文件"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "消息保存有什么作用，什么时候要开？",
        "answer": "开启消息保存后可将聊天内容存入数据库或 CSV，便于追溯与检索。若希望大模型结合历史聊天做更好回复，建议开启保存到数据库。",
        "keywords": ["消息保存", "CSV", "数据库", "历史消息"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "消息转发功能能做什么？",
        "answer": "可将指定消息自动转发给指定人或群，并支持关键词条件或指定发送人条件，还可同时转发到多个目标群。",
        "keywords": ["消息转发", "关键词条件", "多个群"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "如何配置消息转发？",
        "answer": "进入“微信管理 -> 聊天配置管理 -> 编辑群 -> 消息转发”。\n\n配置步骤建议如下：\n1）在目标群的“群组配置”里找到“消息转发”模块。\n2）选择转发条件：\n- 关键词条件：仅当消息中包含指定关键词时才触发转发。\n- 指定发送人：仅转发指定人的消息。\n3）选择转发目标：可以把消息转发到指定的人或群，并支持同时转发到多个目标群（按需要勾选/添加）。\n4）完成后确认目标群已在“聊天配置管理”中添加，并保持对应聊天窗口已打开，避免发送失败。\n\n（该功能用于将满足条件的群消息自动转发到你配置的目标。）",
        "keywords": ["消息转发", "聊天配置管理", "编辑群", "关键词条件", "指定发送人"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信群配置",
        "question": "黑名单功能有什么风险？",
        "answer": "黑名单按昵称判断并自动移出成员，可能出现同名误判；且当前微信账号必须具备移人权限，建议谨慎使用。",
        "keywords": ["黑名单", "误判", "权限"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "版本权限",
        "question": "为什么我看不到某些菜单？",
        "answer": "常见原因有两种：当前发行版是精简版（隐藏部分模块），或当前账号权限不足。请联系管理员确认版本与权限。",
        "keywords": ["看不到菜单", "精简版", "权限"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "企业微信",
        "question": "企业微信相关功能入口在哪里？",
        "answer": "企业微信功能集中在“企业微信管理”菜单下，包含 iPad设备管理、系统配置管理、账号配置、消息管理、企业微信群发、聊天配置管理和文件上传管理。",
        "keywords": ["企业微信管理", "iPad设备管理", "企业微信群发"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "客户订单",
        "question": "客户管理和订单管理在哪里？",
        "answer": "在“客户订单管理”模块下的“客户管理/订单管理”。若侧边栏没有该模块，通常是当前版本或账号权限未开放。",
        "keywords": ["客户订单管理", "客户管理", "订单管理"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "系统管理",
        "question": "用户管理可以做哪些操作？",
        "answer": "用户管理用于添加/删除用户并分配权限，确保系统使用安全可控；忘记密码等问题通常由管理员在此重置。",
        "keywords": ["用户管理", "分配权限", "重置密码"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "注意事项",
        "question": "系统建议在什么环境运行？",
        "answer": "建议在本地电脑运行，并每隔几天重新登录一次微信客户端，避免长时间登录导致会话受限。",
        "keywords": ["运行环境", "本地电脑", "重新登录微信"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "注意事项",
        "question": "程序目录放哪里比较合适？",
        "answer": "建议将程序放在单独目录运行，系统会在当前目录生成数据库与相关运行文件，便于备份和运维管理。",
        "keywords": ["程序目录", "数据库文件", "备份"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "排查",
        "question": "配置修改后不生效怎么办？",
        "answer": "文档建议先重启程序再验证；部分场景还可先检查目标群是否正确绑定、聊天窗口是否保持打开。",
        "keywords": ["配置不生效", "重启程序", "群窗口"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼配置",
        "question": "闲鱼系统配置管理是全局生效还是按账号生效？",
        "answer": "“闲鱼客服管理 -> 系统配置管理”属于全局层，配置项对所有闲鱼账号生效。",
        "keywords": ["系统配置管理", "全局生效", "闲鱼账号"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼账号",
        "question": "闲鱼账号配置里的启动和停止分别做什么？",
        "answer": "启动会拉起浏览器完成闲鱼登录并建立会话；停止会断开该账号会话。运行期请保持登录窗口可用。",
        "keywords": ["启动", "停止", "账号配置", "会话"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼消息",
        "question": "闲鱼消息管理页面能按哪些条件筛选？",
        "answer": "支持按配置、关键词、消息类型、收发方向、发送者ID、会话以及日期范围等维度筛选。",
        "keywords": ["消息管理", "筛选", "方向", "日期范围"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "宝贝聊天配置",
        "question": "宝贝聊天配置里的历史消息数量和合并等待秒数有什么作用？",
        "answer": "历史消息数量控制大模型回答时带入的上下文条数；合并等待秒数用于把买家短时间连续消息合并后再一次发送给模型。",
        "keywords": ["历史消息数量", "合并等待秒数", "上下文"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "宝贝聊天配置",
        "question": "没有单独配置的宝贝会怎么回复？",
        "answer": "未单独配置的宝贝会走账号下的闲鱼默认配置，默认开启自动回复、关键词、常用问答和大模型。",
        "keywords": ["默认配置", "未配置宝贝", "兜底"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "人工接管",
        "question": "人工接管关闭自动回复后，买家会收到提示吗？",
        "answer": "若在系统配置中填写了“自动回复关闭/开启提示信息”，切换状态时系统会自动向买家发送对应提示；留空则不发送。",
        "keywords": ["人工接管", "提示信息", "开启关闭"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "注意事项",
        "question": "修改闲鱼配置后没立即生效怎么办？",
        "answer": "可先刷新页面，再尝试重新启动该闲鱼账号会话后复测；同时确认宝贝过滤和人工接管状态是否影响回复。",
        "keywords": ["没生效", "刷新", "重启会话"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "安装登录",
        "question": "安装前需要准备什么环境？",
        "answer": "需先安装并登录受支持版本的微信客户端，再准备系统程序（冰石微信智能客服系统.exe）。系统依赖微信客户端窗口进行自动化交互。",
        "keywords": ["准备工作", "微信客户端", "支持版本"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "安装登录",
        "question": "系统里提到的初始样例数据有什么用？",
        "answer": "首次初始化会生成示例配置和数据，建议在样例基础上修改，能更快完成业务落地。",
        "keywords": ["初始数据", "样例数据", "快速配置"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信管理",
        "question": "微信系统配置管理通常配置哪些参数？",
        "answer": "常见参数包括是否保存图片/文件、是否监听所有群组、轮询间隔等系统级微信参数。",
        "keywords": ["系统配置管理", "保存图片", "轮询间隔"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信管理",
        "question": "自动添加群好友功能在哪里配置？",
        "answer": "在“微信管理 -> 自动添加群好友”配置自动通过好友申请、自动拉群等规则。",
        "keywords": ["自动添加群好友", "自动通过", "自动拉群"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "微信管理",
        "question": "微信统计分析能看到什么？",
        "answer": "可查看消息量、群活跃度等统计指标，用于评估运营效果和机器人表现。",
        "keywords": ["统计分析", "消息量", "活跃度"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "大模型",
        "question": "fallback 阈值与开关有什么作用？",
        "answer": "当系统判断当前回答不够可靠时，可按 fallback 策略进行兜底。阈值与开关用于控制 fallback 触发灵敏度与是否启用。",
        "keywords": ["fallback", "阈值", "开关", "兜底"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "排查",
        "question": "登录失败或忘记密码怎么办？",
        "answer": "请联系管理员在“用户管理”中重置密码或重新分配账号权限。",
        "keywords": ["登录失败", "忘记密码", "重置密码"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "排查",
        "question": "微信或企业微信连不上怎么排查？",
        "answer": "先确认对应客户端已启动并登录，再检查系统配置中的连接参数与支持版本说明。",
        "keywords": ["连不上", "企业微信", "连接参数"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "排查",
        "question": "群发没执行或失败怎么排查？",
        "answer": "检查定时或立即发送配置、目标群/联系人是否选择正确，以及微信连接状态是否正常。",
        "keywords": ["群发失败", "定时任务", "目标群"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "名词解释",
        "question": "什么是 FAQ？",
        "answer": "FAQ 是预先录入的标准问答对（常见问题与回答），用于模糊匹配用户提问并返回固定答案。",
        "keywords": ["FAQ", "常见问题", "标准问答"],
    },
    {
        "source": "docs_user_guide",
        "source_doc": "docs/用户使用说明.md",
        "category": "名词解释",
        "question": "什么是关键词触发？",
        "answer": "关键词触发是指用户消息命中预设关键词后，系统按规则直接回复对应内容，可设置精确匹配或包含匹配等方式。",
        "keywords": ["关键词触发", "精确匹配", "包含匹配"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼上手",
        "question": "闲鱼账号第一次创建后为什么可能需要启动多次？",
        "answer": "文档说明首次创建账号时可能需要启动约 3 次才能稳定连通，属于首次会话建立过程中的正常现象。",
        "keywords": ["首次创建", "启动3次", "连通"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里的“启用工具调用功能”是什么？",
        "answer": "该开关用于控制 AI 是否允许在回复过程中调用工具能力，开启后可执行更复杂的上下文查询与动作。",
        "keywords": ["启用工具调用", "AI工具", "系统配置"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼系统配置",
        "question": "闲鱼的图片/文件保存路径在哪里配置？",
        "answer": "在“闲鱼客服管理 -> 系统配置管理”中的文件保存配置里设置“保存图片/保存文件”开关及对应本地路径。",
        "keywords": ["保存图片", "保存文件", "路径配置"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "闲鱼账号",
        "question": "账号配置里可以手动添加宝贝 ID 吗？",
        "answer": "可以。除从缓存宝贝列表选择外，还可以手动输入宝贝 ID 参与白名单或黑名单过滤策略。",
        "keywords": ["手动添加宝贝ID", "白名单", "黑名单"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "宝贝聊天配置",
        "question": "宝贝聊天配置里的触发词是必填吗？",
        "answer": "不是必填。填写后仅命中触发词的消息才自动回复；留空表示不做触发词限制。",
        "keywords": ["触发词", "必填", "留空"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "宝贝聊天配置",
        "question": "宝贝聊天配置里如何指定模型和提示词？",
        "answer": "在“AI 大模型配置”中选择模型（不选则用系统默认），并在“AI 大模型提示词”填写或选择模板，定义角色和回复风格。",
        "keywords": ["指定模型", "提示词模板", "默认模型"],
    },
    {
        "source": "docs_xianyu_guide",
        "source_doc": "docs/闲鱼机器人使用说明.md",
        "category": "名词解释",
        "question": "什么是闲鱼默认配置？",
        "answer": "当某宝贝没有单独配置时，系统会应用闲鱼默认配置作为兜底策略，通常默认启用自动回复、关键词、FAQ 和大模型。",
        "keywords": ["闲鱼默认配置", "兜底策略", "未配置宝贝"],
    },
    # --- 管理后台：微信群编辑（admin-ui/src/views/wechat/groups.vue，路由 微信管理→聊天配置管理）---
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "个人微信的「群组编辑」页面从哪里进入？基础字段有哪些？",
        "answer": "左侧菜单进入「微信管理」→「聊天配置管理」，在列表中操作「编辑」打开「编辑聊天配置」弹窗。\n基础信息区包括：选择「微信配置」、填写「聊天配置ID」「群组/私聊名称」、选择「状态」。保存后请保持该群在微信客户端的聊天窗口处于打开状态，否则收发可能失败。",
        "keywords": ["微信聊天配置管理", "编辑聊天配置", "微信配置", "聊天配置ID"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "微信群编辑里的「功能配置」包含哪些开关和字段？",
        "answer": "在「编辑聊天配置」弹窗的「功能配置」分区可设置：\n- 自动回复、关键词检测、常用问答回复、大模型智能回复\n- 自动抢红包、自动接收转账（context_config）\n- 触发词：若填写，则只有消息中包含触发词时才会走自动回复逻辑\n- 真人客服列表：每行一个微信名或微信ID，列表内人员发送的消息不触发自动回复\n- 真人客服等待秒数：机器人回复前等待的秒数；若等待期内真人或当前账号已发言则取消机器人回复；0 表示不等待",
        "keywords": ["功能配置", "触发词", "真人客服", "大模型智能回复"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "微信群编辑里的「欢迎消息配置」怎么填？",
        "answer": "「欢迎消息配置」支持最多三条欢迎内容，每条可独立选择类型（文本或图片/文件）。\n- 文本：可直接填写内容，可用占位符 {_member_} 表示新成员昵称。\n- 图片/文件：通过文件选择器选择已上传资源。\n第二、第三条欢迎消息为可选项，按同样方式配置。",
        "keywords": ["欢迎消息", "欢迎词", "{_member_}", "欢迎消息类型"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "微信群编辑里的「AI大模型配置」有哪些项？",
        "answer": "「AI大模型配置」分区包括：\n- 大模型配置：下拉选择已创建的大模型配置；不选则使用系统默认大模型。\n- AI大模型提示词：定义机器人在该群的角色与回答风格，可点击「编辑/选择提示词模板」使用模板。\n- 历史消息数量：大模型回复时参考的最近聊天记录条数（默认约15条，上限以页面为准）。\n- LLM多条消息合并等待秒数：同一人连续多条需大模型处理的消息，在该等待窗口内会合并后一次发给大模型；0 表示不合并。（界面说明中亦用于企业微信场景）",
        "keywords": ["AI大模型配置", "大模型配置", "历史消息数量", "合并等待"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "微信群编辑里的「消息保存配置」各项含义是什么？",
        "answer": "在「消息保存配置」中：\n- 启用消息保存：总开关。\n- 保存类型：可选择保存到数据库或 CSV 文件等（以下拉选项为准）。\n- 保存范围：控制保存哪些消息（以下拉选项为准）。\n- 文件名：当保存类型为文件时可用，留空则通常按群组/私聊名称生成文件名。\n- 缓存大小 / 缓存超时(秒)：在文件保存模式下用于控制内存缓存条数与落盘超时（仅在启用且类型为文件时生效）。",
        "keywords": ["消息保存", "保存类型", "保存范围", "CSV", "缓存"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "微信群编辑",
        "question": "微信群编辑里的「消息转发配置」如何设置？",
        "answer": "「消息转发配置」用于把本群符合条件的消息转发到其他会话：\n- 启用消息转发：总开关。\n- 转发范围：以下拉选项限制转发来源范围。\n- 只转发指定发送人：多行文本，每行一个微信昵称；留空表示不限制发送人。\n- 不转发黑名单发送人：每行一个昵称；可填 self 表示不转发机器人自己发送的消息。\n- 转发目标群组配置：表格中为每个目标群配置关键词（逗号分隔）；关键词留空表示该目标接收全部命中条件的消息。可用「添加群组」增加目标。\n- 消息转发格式：可自定义模板，占位符包括 {_from_group_}、{_sender_}、{_content_}、{_keyword_}；留空则按原文转发。",
        "keywords": ["消息转发", "转发目标", "关键词", "转发格式", "黑名单"],
    },
    # --- 管理后台：企业微信群编辑（同文件，路由 企业微信管理→聊天配置管理）---
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信的「群组编辑」页面从哪里进入？和个人微信有什么不同？",
        "answer": "左侧菜单进入「企业微信管理」→「聊天配置管理」，在列表中「编辑」打开与微信端相同的「编辑聊天配置」弹窗（同一前端页面，按路由区分模式）。\n主要差异：\n- 基础信息里选择的是「企业微信配置」而非「微信配置」。\n- 新建群组时会出现「选择目标」，可通过 TargetPicker 选择外部联系人、内部联系人或已有群，用于快速绑定目标；编辑已有群时通常不再显示该块。\n其余「功能配置 / 欢迎消息 / AI大模型 / 消息保存 / 消息转发」分区与个人微信群组编辑一致。",
        "keywords": ["企业微信聊天配置管理", "企业微信配置", "选择目标", "编辑聊天配置"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信群编辑里的「功能配置」包含哪些项？",
        "answer": "与个人微信群相同，在「功能配置」中可开关：自动回复、关键词检测、常用问答回复、大模型智能回复、自动抢红包、自动接收转账；并配置触发词、真人客服列表与真人客服等待秒数。若填写触发词，仅当消息包含触发词时才触发自动回复。",
        "keywords": ["企业微信", "功能配置", "触发词", "真人客服"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信群编辑里的「欢迎消息配置」怎么填？",
        "answer": "与个人微信一致：最多三条欢迎内容，每条可选文本或图片/文件类型；文本可用 {_member_} 表示新成员昵称，图片/文件通过选择器引用已上传资源。",
        "keywords": ["企业微信", "欢迎消息", "欢迎词"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信群编辑里的「AI大模型配置」有哪些项？",
        "answer": "与个人微信界面相同：可选择绑定的大模型配置、编辑 AI 大模型提示词（含模板）、设置历史消息数量，以及「LLM多条消息合并等待秒数」。其中合并等待用于同一人短时间连续多条需大模型回复的消息合并后一次发送，默认约 3 秒（以页面说明为准）。",
        "keywords": ["企业微信", "大模型", "合并等待", "历史消息"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信群编辑里的「消息保存配置」各项含义是什么？",
        "answer": "与个人微信相同：启用消息保存后，选择保存类型与保存范围；文件模式下可设文件名、缓存大小与缓存超时。具体选项以下拉框为准。",
        "keywords": ["企业微信", "消息保存", "保存类型"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/groups.vue",
        "category": "企业微信群编辑",
        "question": "企业微信群编辑里的「消息转发配置」如何设置？",
        "answer": "与个人微信相同：启用后配置转发范围、发送人白名单/黑名单（self 可排除自己）、在表格中为各目标群设置关键词（留空表示全量转发命中消息）、以及自定义转发格式模板或留空原文转发。",
        "keywords": ["企业微信", "消息转发", "转发目标"],
    },
    # --- 微信系统配置（admin-ui/src/views/wechat/system-config.vue）---
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "「微信管理 → 系统配置管理」页面是做什么的？",
        "answer": "用于配置与个人微信机器人相关的全局参数，包括：自动发送延时、好友/群邀请自动处理、智能回复工具调用、人工接管命令与提示、接收图片/文件的保存与 OCR、监听哪些聊天、以及将消息回调到外部的 URL。修改后部分项需重启程序或按页面提示在聊天配置管理中配套调整。",
        "keywords": ["微信系统配置管理", "监听所有群组", "消息回调"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「自动发送消息时延时最低/最高秒数」是什么？",
        "answer": "在「自动处理配置」中设置。机器人自动发送消息前会在「最低」与「最高」秒数之间随机等待，用于模拟人工发送节奏。最低不能大于最高。",
        "keywords": ["自动发送", "延时", "最低秒数", "最高秒数"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「自动接受好友请求」有什么用？",
        "answer": "开关打开后，系统会自动同意其他用户发来的好友请求（具体以运行中的微信自动化能力为准）。",
        "keywords": ["自动接受好友", "好友请求"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「自动同意群邀请」有什么用？",
        "answer": "开关打开后，会自动同意加入群聊的邀请，减少人工点选操作。",
        "keywords": ["自动同意群邀请", "群邀请"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「启用工具调用功能」是什么？",
        "answer": "控制智能回复流程中是否允许 AI 调用各类工具（如查询数据、执行配置等）。关闭后模型通常只能基于已有上下文直接文本回答。",
        "keywords": ["启用工具调用", "工具调用", "智能回复"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「人工接管命令」怎么用？",
        "answer": "在群聊或私聊中发送此处配置的命令文本，可在「自动回复开启/关闭」之间切换：发一次关闭，再发一次开启。需与下方两条提示文案配合使用。",
        "keywords": ["人工接管命令", "自动回复开关"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「自动回复关闭的提示信息」是什么？",
        "answer": "当人工接管命令触发关闭自动回复时，若此处非空，系统会在对应会话发送该提示；留空则不发送提示消息。",
        "keywords": ["自动回复关闭", "提示信息", "人工接管"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「自动回复开启的提示信息」是什么？",
        "answer": "当人工接管命令再次开启自动回复时，若此处非空，系统会发送该提示；留空则不发送。",
        "keywords": ["自动回复开启", "提示信息"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「保存图片」开关做什么？",
        "answer": "开启后自动保存接收到的图片到本地；需配置「图片保存路径」。",
        "keywords": ["保存图片", "附件", "微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「保存文件」开关做什么？",
        "answer": "开启后自动保存接收到的非图片类文件到本地；需配置「文件保存路径」。",
        "keywords": ["保存文件", "附件", "微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「图片文字提取」是什么？",
        "answer": "开启后会对收到的图片尝试 OCR 提取文字，供后续检索或模型理解使用（具体效果依赖运行环境）。",
        "keywords": ["图片文字提取", "OCR"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「图片保存路径」怎么填？",
        "answer": "在「文件保存配置」中填写本机目录，用于存放下载的图片；关闭「保存图片」时输入框可能不可用。",
        "keywords": ["图片保存路径", "目录", "微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「文件保存路径」怎么填？",
        "answer": "在「文件保存配置」中填写本机目录，用于存放下载的其他文件；关闭「保存文件」时输入框可能不可用。",
        "keywords": ["文件保存路径", "目录", "微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「监听所有群组和聊天」启用后要注意什么？",
        "answer": "开启后会监听所有微信群与私聊。系统可能自动维护默认群「__回复所有人消息配置__」作为统一策略载体；页面会提示你到「聊天配置管理」检查该群配置，并建议重启程序使设置生效。",
        "keywords": ["监听所有群组", "回复所有人消息配置"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「监听所有免打扰群组和聊天」有什么风险？",
        "answer": "页面警告：开启后机器人会频繁轮询点击微信客户端，可能严重影响电脑正常操作，请仅在确有需要时打开。",
        "keywords": ["免打扰", "监听", "轮询"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「只监听如下群组或聊天」怎么填？",
        "answer": "多行文本，每行一个群名或私聊显示名称；留空表示不按名单限制（与「监听所有」等组合逻辑以页面说明为准）。支持「从微信导入聊天配置」按钮快速填充。",
        "keywords": ["只监听", "群组/私聊名称", "导入聊天配置"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「轮询间隔(秒)」何时出现、做什么？",
        "answer": "当启用「监听所有群组和聊天」时显示。用于设置拉取新消息的轮询周期，页面建议约 30–120 秒，可减轻性能压力。",
        "keywords": ["轮询间隔", "新消息", "监听所有群组"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「排除监听的群组」是什么？",
        "answer": "在「监听所有群组」模式下，可列出不需要监听的群或私聊（每行一个名称），这些会话将被排除。支持从微信导入。",
        "keywords": ["排除监听", "黑名单群", "监听所有"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wechat/system-config.vue",
        "category": "微信系统配置",
        "question": "微信系统配置里「消息回调 URL」做什么？",
        "answer": "若填写有效 URL，系统会把收到的个人微信消息批量以 POST JSON 方式推送到该地址，用于对接外部业务；留空则不转发。处理应尽量异步，避免阻塞机器人主流程。",
        "keywords": ["消息回调", "Webhook", "POST"],
    },
    # --- 企业微信第三方 API 系统配置（admin-ui/src/views/wecom-third-party/SystemConfig.vue）---
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "「企业微信管理 → 系统配置管理」页面配置哪些内容？",
        "answer": "该页对应企业微信第三方 API 场景的全局参数：是否启用智能回复工具调用、人工接管命令与开/关提示文案、消息发送的最小间隔与随机延时范围、以及是否保存图片/文件及其本地路径。保存后立即重新加载服务器端配置。",
        "keywords": ["企业微信系统配置管理", "第三方API", "发送间隔"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「启用工具调用功能」是什么？",
        "answer": "控制企业微信智能回复是否允许 AI 在对话中调用工具扩展能力。",
        "keywords": ["启用工具调用", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「人工接管命令」怎么用？",
        "answer": "在群聊或私聊发送该命令可在自动回复开/关之间切换一次。",
        "keywords": ["人工接管命令", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「自动回复关闭的提示信息」是什么？",
        "answer": "当人工接管命令触发关闭自动回复时，若此处非空，系统会在会话中发送该提示；留空则不发送。",
        "keywords": ["自动回复关闭", "提示信息", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「自动回复开启的提示信息」是什么？",
        "answer": "当人工接管命令再次开启自动回复时，若此处非空，系统会发送该提示；留空则不发送。",
        "keywords": ["自动回复开启", "提示信息", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「最低调用间隔（秒）」是什么？",
        "answer": "两条企业微信消息发送之间的最小时间间隔；若调用过于频繁，系统会自动延迟以满足该间隔。",
        "keywords": ["最低调用间隔", "发送间隔", "限流"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「延时范围最小值（秒）」是什么？",
        "answer": "当两次发送间隔不足最低调用间隔时，会额外随机延时，该值为随机延时的下限（秒）。",
        "keywords": ["延时范围最小值", "随机延时", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「延时范围最大值（秒）」是什么？",
        "answer": "当两次发送间隔不足最低调用间隔时，会额外随机延时，该值为随机延时的上限（秒），与最小值共同决定随机范围。",
        "keywords": ["延时范围最大值", "随机延时", "企业微信"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「保存图片」开关做什么？",
        "answer": "开启后会把收到的图片保存到本地；通常需同时填写「图片保存路径」。",
        "keywords": ["保存图片", "企业微信", "附件"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「保存文件」开关做什么？",
        "answer": "开启后会把收到的非图片类文件保存到本地；通常需同时填写「文件保存路径」。",
        "keywords": ["保存文件", "企业微信", "附件"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「图片保存路径」怎么填？",
        "answer": "填写本机目录路径，用于存放下载的图片；仅在开启「保存图片」时需要有效路径。",
        "keywords": ["图片保存路径", "企业微信", "目录"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/wecom-third-party/SystemConfig.vue",
        "category": "企业微信系统配置",
        "question": "企业微信系统配置里「文件保存路径」怎么填？",
        "answer": "填写本机目录路径，用于存放下载的其他文件；仅在开启「保存文件」时需要有效路径。",
        "keywords": ["文件保存路径", "企业微信", "目录"],
    },
    # --- 闲鱼系统配置（admin-ui/src/views/xianyu/system-config.vue）---
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "「闲鱼客服管理 → 系统配置管理」页面配置哪些内容？",
        "answer": "用于闲鱼账号全局层：工具调用开关、人工接管命令与提示、同一账号下自动回复的最小发送间隔与随机延时、以及是否保存图片/文件及保存路径。与「宝贝聊天配置」不同，此处不区分单个宝贝。",
        "keywords": ["闲鱼系统配置管理", "全局配置", "发送间隔"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「启用工具调用功能」是什么？",
        "answer": "控制闲鱼智能回复是否允许 AI 调用工具完成查询或动作。",
        "keywords": ["闲鱼", "工具调用"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「人工接管命令」怎么用？",
        "answer": "在买家会话中发送该命令可切换自动回复开关；配合下方开/关提示文案可自动通知买家。",
        "keywords": ["人工接管", "闲鱼", "命令"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「自动回复关闭的提示信息」是什么？",
        "answer": "人工接管关闭自动回复时，若此处非空，系统会向买家发送该提示；留空则不发送。",
        "keywords": ["自动回复关闭", "提示信息", "闲鱼"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「自动回复开启的提示信息」是什么？",
        "answer": "人工接管重新开启自动回复时，若此处非空，系统会向买家发送该提示；留空则不发送。",
        "keywords": ["自动回复开启", "提示信息", "闲鱼"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「最低发送间隔（秒）」是什么？",
        "answer": "同一闲鱼账号下两次自动回复之间的最小间隔；若过短会自动推迟发送。",
        "keywords": ["最低发送间隔", "闲鱼", "限流"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「延时范围最小值（秒）」是什么？",
        "answer": "当两次自动回复间隔不足「最低发送间隔」时，会追加随机延时，该值为随机延时的下限（秒）。",
        "keywords": ["延时范围最小值", "闲鱼", "随机延时"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「延时范围最大值（秒）」是什么？",
        "answer": "与「延时范围最小值」配合，在两者之间随机选取额外等待时间，避免连续秒回。",
        "keywords": ["延时范围最大值", "闲鱼", "随机延时"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「保存图片」开关做什么？",
        "answer": "开启后保存会话中的图片到本地，并需填写「图片保存路径」。",
        "keywords": ["闲鱼", "保存图片"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「保存文件」开关做什么？",
        "answer": "开启后保存会话中的其他文件到本地，并需填写「文件保存路径」。",
        "keywords": ["闲鱼", "保存文件"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「图片保存路径」怎么填？",
        "answer": "填写本机目录，用于存放下载的图片；建议与「保存图片」开关同时启用。",
        "keywords": ["闲鱼", "图片保存路径"],
    },
    {
        "source": "admin_ui",
        "source_doc": "admin-ui/src/views/xianyu/system-config.vue",
        "category": "闲鱼系统配置",
        "question": "闲鱼系统配置里「文件保存路径」怎么填？",
        "answer": "填写本机目录，用于存放下载的文件；建议与「保存文件」开关同时启用。",
        "keywords": ["闲鱼", "文件保存路径"],
    },
]


def upsert_assistant_faq_seed_data(db=None, skip_fts: bool = False):
    """Create or update assistant FAQ seed records.

    skip_fts: set True when running inside Alembic on the migration connection so we do not
    open a second SQLite connection (avoids database lock / hang). FTS is filled by the
    20260319_add_assistant_faq_fts5 migration or on normal app startup.
    """
    own_session = db is None
    session = db or SessionLocal()
    try:
        service = AssistantFAQService(session, skip_fts=skip_fts)
        result = service.upsert_seed_records(ASSISTANT_FAQ_SEED_ITEMS)
        db_logger.info(
            "assistant FAQ seed写入完成(version=%s): inserted=%s updated=%s total=%s",
            ASSISTANT_FAQ_DOC_VERSION,
            result.get("inserted", 0),
            result.get("updated", 0),
            len(ASSISTANT_FAQ_SEED_ITEMS),
        )
        if own_session:
            session.commit()
    except Exception as e:
        if own_session:
            session.rollback()
        db_logger.error(f"assistant FAQ seed写入失败: {e}")
        raise
    finally:
        if own_session:
            session.close()


def create_sample_faqs():
    """创建示例FAQ数据"""
    sample_faqs = [
        {
            "question": "包邮吗？",
            "answer": "满99元包邮，不满99元需要支付10元运费。",
            "category": "物流配送",
            "keywords": ["包邮", "运费", "邮费"],
            "priority": True
        },
        {
            "question": "多久发货？",
            "answer": "一般情况下，工作日下午3点前的订单当天发货，其他时间次日发货。",
            "category": "物流配送",
            "keywords": ["发货", "发货时间", "什么时候发"]
        },
        {
            "question": "可以退货吗？",
            "answer": "支持7天无理由退货，商品需保持原包装和完好状态。",
            "category": "售后服务",
            "keywords": ["退货", "退款", "可以退吗"]
        },
        {
            "question": "怎么联系客服？",
            "answer": "您可以在工作时间(9:00-18:00)通过微信群@客服联系我们，我们会及时为您处理。",
            "category": "售后服务",
            "keywords": ["客服", "联系客服", "人工客服"]
        },
        {
            "question": "支持哪些支付方式？",
            "answer": "我们支持微信支付、支付宝、银行卡等多种支付方式。",
            "category": "支付相关",
            "keywords": ["支付", "付款", "支付方式"]
        },
        {
            "question": "有优惠券吗？",
            "answer": "新用户可领取10元优惠券，关注我们还可获得更多优惠信息。",
            "category": "支付相关",
            "keywords": ["优惠券", "优惠", "折扣", "满减"]
        },
        {
            "question": "商品是正品吗？",
            "answer": "我们所有商品都是正品，支持专柜验货，假一赔十。",
            "category": "商品质量",
            "keywords": ["正品", "真货", "假货", "质量", "真假"]
        },
        {
            "question": "尺码怎么选择？",
            "answer": "建议您参考商品详情页的尺码表，如有疑问可以联系客服为您推荐合适尺码。",
            "category": "商品咨询",
            "keywords": ["尺码", "大小", "尺寸", "怎么选", "合适"]
        },
        {
            "question": "有发票吗？",
            "answer": "可以开具发票，请在下单时备注发票信息，我们会随商品一起寄出。",
            "category": "发票相关",
            "keywords": ["发票", "开票", "收据", "报销"]
        },
        {
            "question": "可以货到付款吗？",
            "answer": "目前不支持货到付款，请使用在线支付方式。",
            "category": "支付相关",
            "keywords": ["货到付款", "到付", "现金支付"]
        },
        {
            "question": "商品有保修吗？",
            "answer": "电子产品提供1年保修，其他商品按国家三包政策执行。",
            "category": "售后服务",
            "keywords": ["保修", "质保", "维修", "三包"]
        },
        {
            "question": "可以换货吗？",
            "answer": "支持7天无理由换货，商品需保持原包装和完好状态。",
            "category": "售后服务",
            "keywords": ["换货", "换尺码", "换颜色", "调换"]
        },
        {
            "question": "什么时候有活动？",
            "answer": "我们会在双11、618、年货节等大促期间推出优惠活动，关注店铺可及时获得活动信息。",
            "category": "活动促销",
            "keywords": ["活动", "促销", "双11", "618", "年货节"]
        },
        {
            "question": "可以指定快递吗？",
            "answer": "默认使用顺丰快递，如需指定其他快递请在下单时备注。",
            "category": "物流配送",
            "keywords": ["快递", "顺丰", "圆通", "申通", "指定快递"]
        },
        {
            "question": "商品有现货吗？",
            "answer": "商品页面显示有货的都有现货，下单后我们会尽快为您发货。",
            "category": "库存相关",
            "keywords": ["现货", "有货", "库存", "缺货", "预售"]
        },
        {
            "question": "可以开发票吗？",
            "answer": "可以开具增值税普通发票，请在订单备注中填写发票抬头和税号。",
            "category": "发票相关",
            "keywords": ["开发票", "增值税", "发票抬头", "税号"]
        },
        {
            "question": "商品有赠品吗？",
            "answer": "部分商品有赠品，具体以商品详情页说明为准。",
            "category": "商品咨询",
            "keywords": ["赠品", "礼品", "送什么", "有送"]
        },
        {
            "question": "可以加急发货吗？",
            "answer": "可以加急发货，需要额外支付10元加急费。",
            "category": "物流配送",
            "keywords": ["加急", "急件", "快速发货", "当天发"]
        },
        {
            "question": "商品有防伪码吗？",
            "answer": "正品商品都有防伪码，可以扫码验证真伪。",
            "category": "商品质量",
            "keywords": ["防伪", "防伪码", "验证", "扫码"]
        }
    ]
    
    db = SessionLocal()
    try:
        for faq_data in sample_faqs:
            existing = db.query(FAQ).filter(FAQ.question == faq_data["question"]).first()
            if not existing:
                faq = FAQ(**faq_data)
                db.add(faq)
        
        db.commit()
        db_logger.info("示例FAQ数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例FAQ数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_keywords():
    """创建示例关键词数据"""
    sample_keywords = [
        {
            "keyword": "你好",
            "match_type": "exact",
            "reply_type": "text",
            "reply_content": "您好！欢迎咨询，我是智能客服助手，有什么可以帮助您的吗？",
            "priority": 10,
            "is_case_sensitive": False,
            "enabled": True,
            "groups": [],
            "tags": ["问候", "欢迎"]
        },
        {
            "keyword": "在吗",
            "match_type": "exact",
            "reply_type": "text",
            "reply_content": "在的在的！请问有什么需要帮助的吗？",
            "priority": 9,
            "is_case_sensitive": False,
            "enabled": True,
            "groups": [],
            "tags": ["问候", "在线"]
        },
        {
            "keyword": "谢谢",
            "match_type": "exact",
            "reply_type": "text",
            "reply_content": "不客气！如果还有其他问题，随时可以咨询我哦～",
            "priority": 5,
            "is_case_sensitive": False,
            "enabled": True,
            "groups": [],
            "tags": ["感谢", "礼貌"]
        }
    ]
    
    db = SessionLocal()
    try:
        for keyword_data in sample_keywords:
            existing = db.query(Keyword).filter(Keyword.keyword == keyword_data["keyword"]).first()
            if not existing:
                # Map seed data fields to model fields
                keyword = Keyword(
                    keyword=keyword_data["keyword"],
                    reply_content=keyword_data["reply_content"],
                    reply_type=keyword_data.get("reply_type", "text"),
                    groups=keyword_data.get("groups", []),
                    tags=keyword_data.get("tags", []),
                    priority=keyword_data.get("priority", 1),
                    is_case_sensitive=keyword_data.get("is_case_sensitive", False),
                    enabled=keyword_data.get("enabled", True),
                    status="active" if keyword_data.get("enabled", True) else "inactive",
                    match_type=keyword_data["match_type"]
                )
                db.add(keyword)
        
        db.commit()
        db_logger.info("示例关键词数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例关键词数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_products():
    """创建示例商品数据"""
    sample_products = [
        {
            "name": "iPhone 15 Pro Max",
            "description": "苹果最新旗舰手机，搭载A17 Pro芯片，拍照性能卓越。",
            "price": 9999.00,
            "category": "智能手机",
            "brand": "Apple",
            "model": "iPhone 15 Pro Max",
            "tags": ["手机", "苹果", "旗舰", "5G"],
            "specifications": {
                "颜色": ["深空黑", "银色", "金色", "深紫色"],
                "存储": ["256GB", "512GB", "1TB"],
                "屏幕": "6.7英寸 Super Retina XDR显示屏"
            },
            "stock_quantity": 50,
            "unit": "台",
            "weight": 0.221,
            "sku": "IPHONE15PM256"
        },
        {
            "name": "小米14 Ultra",
            "description": "小米影像旗舰，徕卡专业摄影，性能强劲。",
            "price": 5999.00,
            "category": "智能手机",
            "brand": "小米",
            "model": "14 Ultra",
            "tags": ["手机", "小米", "拍照", "性价比"],
            "specifications": {
                "颜色": ["黑色", "白色", "蓝色"],
                "存储": ["256GB", "512GB"],
                "屏幕": "6.73英寸 C8发光材料屏幕"
            },
            "stock_quantity": 30,
            "unit": "台",
            "weight": 0.224,
            "sku": "MI14ULTRA256"
        },
        {
            "name": "MacBook Air M2",
            "description": "搭载M2芯片的轻薄笔记本，性能与便携性完美结合。",
            "price": 8999.00,
            "category": "笔记本电脑",
            "brand": "Apple",
            "model": "MacBook Air M2",
            "tags": ["笔记本", "苹果", "轻薄", "办公"],
            "specifications": {
                "颜色": ["深空灰", "银色", "星光色", "午夜色"],
                "内存": ["8GB", "16GB", "24GB"],
                "存储": ["256GB", "512GB", "1TB", "2TB"]
            },
            "stock_quantity": 20,
            "unit": "台",
            "weight": 1.24,
            "sku": "MACAIR13M2"
        },
        {
            "name": "华为 MateBook X Pro",
            "description": "华为旗舰商务笔记本，3K全面屏，高端商务首选。",
            "price": 7999.00,
            "category": "笔记本电脑",
            "brand": "华为",
            "model": "MateBook X Pro",
            "tags": ["笔记本", "华为", "商务", "轻薄"],
            "specifications": {
                "颜色": ["深空灰", "皓月银"],
                "内存": ["16GB", "32GB"],
                "存储": ["512GB", "1TB"]
            },
            "stock_quantity": 25,
            "unit": "台",
            "weight": 1.33,
            "sku": "HWMBXPRO16"
        },
        {
            "name": "AirPods Pro 第三代",
            "description": "苹果无线降噪耳机，空间音频，自适应透明模式。",
            "price": 1899.00,
            "category": "音频设备",
            "brand": "Apple", 
            "model": "AirPods Pro 3",
            "tags": ["耳机", "无线", "降噪", "苹果"],
            "specifications": {
                "颜色": ["白色"],
                "电池续航": "最长6小时",
                "充电盒": "最长30小时"
            },
            "stock_quantity": 100,
            "unit": "副",
            "weight": 0.056,
            "sku": "AIRPODSPRO3"
        }
    ]
    
    db = SessionLocal()
    try:
        for product_data in sample_products:
            existing = db.query(Product).filter(Product.name == product_data["name"]).first()
            if not existing:
                # Map seed data fields to model fields
                product = Product(
                    name=product_data["name"],
                    description=product_data["description"],
                    price=product_data["price"],
                    category=product_data["category"],
                    tags=product_data.get("tags", []),
                    specifications=product_data.get("specifications", {}),
                    status="active",
                    stock_quantity=product_data.get("stock_quantity", 0)
                )
                db.add(product)
        
        db.commit()
        db_logger.info("示例商品数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例商品数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_wechat_groups():
    """创建示例微信群组数据"""
    from models.wechat_group import WeChatGroup, WeChatConfig
    
    sample_groups = [
        {
            "group_id": "wx_group_001",
            "group_name": "产品交流群",
            "group_owner": "群主Alice",
            "member_count": 85,
            "max_member_count": 500,
            "notice": "讨论产品相关问题，分享使用经验",
            "status": "active",
            "message_count": 0,
            "tags": ["产品", "交流"],
            # 自动回复配置
            "auto_reply_enabled": True,
            "keyword_detection_enabled": True,
            "faq_enabled": True,
            "llm_enabled": True,
            "llm_prompt": "你是产品专家助手，请根据用户问题提供专业的产品建议和解答。",
            "knowledge_base": "产品功能说明、使用教程、常见问题解答",
            "trigger_word": "@产品助手",
            "context_config": {
                "include_group_info": True,
                "include_user_info": True,
                "include_message_history": True,
                "include_faq_info": True,
                "include_product_info": True,
                "max_history_messages": 5,
                "max_faq_items": 3,
                "max_product_items": 2,
                "max_context_tokens": 2000,
                "max_response_tokens": 1000,
                "context_compression": True
            }
        },
        {
            "group_id": "wx_group_002", 
            "group_name": "技术支持群",
            "group_owner": "群主Bob",
            "member_count": 120,
            "max_member_count": 500,
            "notice": "技术问题解答，故障排查指导",
            "status": "inactive",
            "message_count": 0,
            "tags": ["技术", "支持"],
            # 自动回复配置
            "auto_reply_enabled": True,
            "keyword_detection_enabled": True,
            "faq_enabled": True,
            "llm_enabled": False,
            "llm_prompt": None,
            "knowledge_base": "技术文档、故障排除指南、系统配置说明",
            "trigger_word": "@技术支持",
            "context_config": {
                "include_group_info": True,
                "include_user_info": True,
                "include_message_history": True,
                "include_faq_info": True,
                "include_product_info": False,
                "max_history_messages": 3,
                "max_faq_items": 5,
                "max_product_items": 0,
                "max_context_tokens": 1500,
                "max_response_tokens": 1000,
                "context_compression": True
            }
        },
        {
            "group_id": "wx_group_003",
            "group_name": "新用户指导群",
            "group_owner": "群主Carol",
            "member_count": 200,
            "max_member_count": 500,
            "notice": "新用户入门指导，基础知识普及",
            "status": "inactive",
            "message_count": 0,
            "tags": ["新手", "指导"],
            # 自动回复配置
            "auto_reply_enabled": True,
            "keyword_detection_enabled": False,
            "faq_enabled": True,
            "llm_enabled": True,
            "llm_prompt": "你是新手指导助手，请用简单易懂的语言帮助新用户了解产品功能。",
            "knowledge_base": "新手入门指南、基础功能介绍、常见问题解答",
            "trigger_word": "@新手助手",
            "context_config": {
                "include_group_info": True,
                "include_user_info": True,
                "include_message_history": True,
                "include_faq_info": True,
                "include_product_info": True,
                "max_history_messages": 10,
                "max_faq_items": 5,
                "max_product_items": 3,
                "max_context_tokens": 2500,
                "max_response_tokens": 1000,
                "context_compression": False
            }
        },
        {
            "group_id": "wx_group_004",
            "group_name": "VIP客户群",
            "group_owner": "群主David",
            "member_count": 45,
            "max_member_count": 200,
            "notice": "VIP客户专属服务群",
            "status": "inactive",
            "message_count": 0,
            "tags": ["VIP", "专属"],
            # 自动回复配置
            "auto_reply_enabled": False,
            "keyword_detection_enabled": False,
            "faq_enabled": False,
            "llm_enabled": False,
            "llm_prompt": None,
            "knowledge_base": None,
            "trigger_word": "@VIP助手",
            "context_config": {
                "include_group_info": True,
                "include_user_info": True,
                "include_message_history": False,
                "include_faq_info": False,
                "include_product_info": False,
                "max_history_messages": 0,
                "max_faq_items": 0,
                "max_product_items": 0,
                "max_context_tokens": 500,
                "max_response_tokens": 1000,
                "context_compression": True
            }
        },
        {
            "group_id": "wx_group_005",
            "group_name": "智能客服群",
            "group_owner": "群主Emma",
            "member_count": 150,
            "max_member_count": 300,
            "notice": "智能客服自动回复，7x24小时在线服务",
            "status": "active",
            "message_count": 0,
            "tags": ["智能", "客服", "自动"],
            # 自动回复配置
            "auto_reply_enabled": True,
            "keyword_detection_enabled": True,
            "faq_enabled": True,
            "llm_enabled": True,
            "llm_prompt": "你是专业的智能客服助手，请提供准确、友好的客户服务。",
            "knowledge_base": "客服手册、产品知识库、服务流程、常见问题",
            "trigger_word": "@智能客服",
            "context_config": {
                "include_group_info": True,
                "include_user_info": True,
                "include_message_history": True,
                "include_faq_info": True,
                "include_product_info": True,
                "max_history_messages": 8,
                "max_faq_items": 4,
                "max_product_items": 2,
                "max_context_tokens": 3000,
                "max_response_tokens": 1000,
                "context_compression": True
            }
        }
    ]
    
    db = SessionLocal()
    try:
        # 获取默认微信配置，如果不存在则创建
        default_config = db.query(WeChatConfig).first()
        if not default_config:
            db_logger.info("创建默认微信配置...")
            default_config = WeChatConfig(
                name="主微信账号",
                description="主要客服微信账号",
                account_type="personal",
                wxid="wxid_123456",
                nickname="客服小助手",
                avatar="https://example.com/avatar.jpg",
                auto_reply_enabled=True,
                keyword_detection_enabled=True,
                faq_enabled=True,
                llm_enabled=True,
                work_time_start="09:00",
                work_time_end="18:00",
                status="active",
                connection_status="disconnected",
                stats={
                    "total_messages": 0,
                    "today_messages": 0,
                    "total_groups": 0,
                    "online_time": 0
                }
            )
            db.add(default_config)
            db.commit()
            db.refresh(default_config)
            db_logger.info("默认微信配置创建完成")
        
        for group_data in sample_groups:
            existing = db.query(WeChatGroup).filter(WeChatGroup.group_id == group_data["group_id"]).first()
            if not existing:
                # 添加config_id
                group_data["config_id"] = default_config.id
                group = WeChatGroup(**group_data)
                db.add(group)
        
        # 创建默认微信配置
        existing_config = db.query(WeChatConfig).first()
        if not existing_config:
            default_config = WeChatConfig(
                name="主微信账号",
                description="主要客服微信账号",
                account_type="personal",
                wxid="wxid_123456",
                nickname="客服小助手",
                avatar="https://example.com/avatar.jpg",
                auto_reply_enabled=True,
                keyword_detection_enabled=True,
                faq_enabled=True,
                llm_enabled=True,
                work_time_start="09:00",
                work_time_end="18:00",
                status="active",
                connection_status="disconnected",
                stats={
                    "total_messages": 0,
                    "today_messages": 0,
                    "total_groups": 0,
                    "online_time": 0
                }
            )
            db.add(default_config)
        
        db.commit()
        db_logger.info("示例微信群组数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例微信群组数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_llm_configs():
    """创建示例LLM配置数据"""
    from models.llm_config import LLMConfig, PromptTemplate
    
    sample_configs = [
        {
            "name": "OpenAI GPT-4",
            "provider": "openai",
            "model": "gpt-4",
            "api_key": "sk-your-openai-api-key-here",
            "api_base": "https://api.openai.com/v1",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,  # 默认不启用，需要用户配置真实API Key
            "priority": 10,
            "description": "OpenAI GPT-4 模型，适合复杂推理和代码生成",
            "tags": ["推荐", "智能", "多功能"]
        },
        {
            "name": "OpenAI GPT-3.5 Turbo",
            "provider": "openai", 
            "model": "gpt-3.5-turbo",
            "api_key": "sk-your-openai-api-key-here",
            "api_base": "https://api.openai.com/v1",
            "temperature": 0.8,
            "max_tokens": 1024,
            "enabled": False,
            "priority": 8,
            "description": "OpenAI GPT-3.5 Turbo，性价比高，响应快速",
            "tags": ["经济", "快速", "对话"]
        },
        {
            "name": "DeepSeek V4 Flash",
            "provider": "deepseek",
            "model": "deepseek-v4-flash",
            "api_key": "sk-test-deepseek-key-for-development",
            "api_base": "https://api.deepseek.com/v1",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": True,
            "priority": 8,
            "description": "DeepSeek V4 Flash，快捷高效，默认示例配置",
            "tags": ["中文", "对话", "经济", "默认"]
        },
        {
            "name": "DeepSeek V4 Pro",
            "provider": "deepseek",
            "model": "deepseek-v4-pro",
            "api_key": "sk-test-deepseek-key-for-development",
            "api_base": "https://api.deepseek.com/v1",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,
            "priority": 7,
            "description": "DeepSeek V4 Pro，性能更强",
            "tags": ["中文", "对话", "编程", "高性能"]
        },
        {
            "name": "Kimi (月之暗面)",
            "provider": "kimi",
            "model": "kimi-k2.5",
            "api_key": "your-kimi-api-key-here",
            "api_base": "https://api.moonshot.cn/v1",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,
            "priority": 9,
            "description": "月之暗面 Kimi，长上下文与多模型支持",
            "tags": ["月之暗面", "Kimi", "长上下文"]
        },
        {
            "name": "通义千问",
            "provider": "qwen",
            "model": "qwen-plus",
            "api_key": "your-qwen-api-key-here",
            "api_base": "https://dashscope.aliyuncs.com/api/v1",
            "temperature": 0.6,
            "max_tokens": 1500,
            "enabled": False,
            "priority": 6,
            "description": "阿里云通义千问，中文理解能力强",
            "tags": ["中文", "阿里云", "理解"]
        },
        {
            "name": "智谱GLM-4",
            "provider": "zhipu",
            "model": "glm-4",
            "api_key": "your-zhipu-api-key-here",
            "api_base": "https://open.bigmodel.cn/api/paas/v4",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,
            "priority": 5,
            "description": "智谱AI GLM-4模型，多模态能力",
            "tags": ["智谱", "多模态", "创新"]
        },
        {
            "name": "阿里云百炼",
            "provider": "bailian",
            "model": "bailian-app",
            "api_key": "your-dashscope-api-key-here",
            "api_base": "https://dashscope.aliyuncs.com/api/v2/apps/agent/YOUR_APP_ID/compatible-mode/v1/responses",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,
            "priority": 4,
            "description": "阿里云百炼应用，支持OpenAI兼容模式，需要配置应用ID和API Key",
            "tags": ["阿里云", "百炼", "OpenAI兼容"]
        },
        {
            "name": "扣子 Coze",
            "provider": "coze",
            "model": "coze-bot",
            "api_key": "your-coze-access-token-here",
            "api_base": "YOUR_BOT_ID",
            "temperature": 0.7,
            "max_tokens": 2048,
            "enabled": False,
            "priority": 3,
            "description": "扣子（Coze）智能体，支持流式响应和上下文对话，需要配置访问令牌和智能体ID（Bot ID）。智能体ID可从扣子平台bot开发页面URL中获取",
            "tags": ["扣子", "Coze", "智能体"]
        }
    ]
    
    from database.prompt_presets import LEGACY_SAMPLE_TEMPLATE_NAMES, PRESETS, preset_to_db_row

    db = SessionLocal()
    try:
        # 创建示例LLM配置
        for config_data in sample_configs:
            existing = db.query(LLMConfig).filter(LLMConfig.name == config_data["name"]).first()
            if not existing:
                config = LLMConfig(**config_data)
                db.add(config)
        
        # 移除旧版示例提示词模板
        for legacy_name in LEGACY_SAMPLE_TEMPLATE_NAMES:
            db.query(PromptTemplate).filter(PromptTemplate.name == legacy_name).delete()

        # 行业预设提示词模板（upsert，便于升级后刷新正文）
        preset_fields = (
            "description",
            "system_prompt",
            "user_prompt_template",
            "variables",
            "category",
            "tags",
            "recommended_models",
            "default_params",
            "is_active",
            "is_public",
            "created_by",
        )
        for key in PRESETS:
            row = preset_to_db_row(key)
            existing = db.query(PromptTemplate).filter(PromptTemplate.name == row["name"]).first()
            if existing:
                for field in preset_fields:
                    setattr(existing, field, row[field])
            else:
                db.add(PromptTemplate(**row))
        
        db.commit()
        db_logger.info("示例LLM配置和模板数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例LLM数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_scheduled_tasks():
    """创建示例定时推送任务数据"""
    from models.scheduled_task import ScheduledTask
    from datetime import datetime, timedelta
    import json
    
    sample_tasks = [
        {
            "name": "每日问候推送",
            "description": "每天早上9点向所有群组发送问候消息",
            "task_type": "message_push",
            "trigger_type": "cron",
            "trigger_config": json.dumps({
                "hour": 9,
                "minute": 0,
                "second": 0
            }),
            "message_template": "大家早上好！今天是{current_date}，祝大家工作愉快！😊",
            "target_groups": ["产品交流群", "技术支持群", "新用户指导群"],
            "is_active": False,  # 默认不激活
            "status": "pending",
            "created_by": 1
        },
        {
            "name": "午休时间提醒",
            "description": "每天中午12点提醒大家注意休息",
            "task_type": "group_notification",
            "trigger_type": "cron", 
            "trigger_config": json.dumps({
                "hour": 12,
                "minute": 0,
                "second": 0
            }),
            "message_template": "现在是{current_time}，午休时间到啦！记得适当休息，保持健康哦～🌞",
            "target_groups": ["产品交流群", "技术支持群"],
            "is_active": False,
            "status": "pending",
            "created_by": 1
        },
        {
            "name": "周末祝福推送",
            "description": "每周五下午6点发送周末祝福",
            "task_type": "message_push",
            "trigger_type": "cron",
            "trigger_config": json.dumps({
                "day_of_week": 4,  # 0=Monday, 4=Friday
                "hour": 18,
                "minute": 0,
                "second": 0
            }),
            "message_template": "周末愉快！感谢大家一周的辛勤工作，祝大家周末休息愉快！🎉",
            "target_groups": [],  # 空数组表示所有群组
            "is_active": False,
            "status": "pending", 
            "created_by": 1
        },
        {
            "name": "系统维护通知",
            "description": "系统维护前的提醒通知",
            "task_type": "system_maintenance",
            "trigger_type": "date",
            "trigger_config": json.dumps({
                "run_date": (datetime.now() + timedelta(days=7)).isoformat()
            }),
            "message_template": "【系统通知】系统将于今晚23:00-24:00进行维护升级，期间可能影响服务，请大家提前做好准备。",
            "target_groups": ["产品交流群", "技术支持群", "VIP客户群"],
            "is_active": False,
            "status": "pending",
            "created_by": 1
        },
        {
            "name": "每小时数据备份",
            "description": "每小时自动备份重要数据",
            "task_type": "data_backup",
            "trigger_type": "interval",
            "trigger_config": json.dumps({
                "hours": 1
            }),
            "message_template": "",  # 备份任务不需要消息
            "target_groups": [],
            "is_active": False,
            "status": "pending",
            "created_by": 1
        },
        {
            "name": "新品推荐",
            "description": "每周三发送新品推荐信息",
            "task_type": "message_push",
            "trigger_type": "cron",
            "trigger_config": json.dumps({
                "day_of_week": 2,  # Wednesday
                "hour": 14,
                "minute": 30,
                "second": 0
            }),
            "message_template": "🔥新品推荐🔥\n本周为大家推荐几款热门新品，欢迎了解咨询！有任何问题可以随时联系客服～",
            "target_groups": ["产品交流群", "VIP客户群"],
            "is_active": False,
            "status": "pending",
            "created_by": 1
        },
        {
            "name": "客服在线提醒",
            "description": "工作日提醒客服在线时间",
            "task_type": "group_notification",
            "trigger_type": "cron",
            "trigger_config": json.dumps({
                "day_of_week": "0-4",  # Monday to Friday
                "hour": 9,
                "minute": 0,
                "second": 0
            }),
            "message_template": "📞客服在线啦！\n工作时间：9:00-18:00\n有任何问题都可以随时咨询，我们会及时回复～",
            "target_groups": ["新用户指导群"],
            "is_active": False,
            "status": "pending",
            "created_by": 1
        }
    ]
    
    db = SessionLocal()
    try:
        for task_data in sample_tasks:
            existing = db.query(ScheduledTask).filter(ScheduledTask.name == task_data["name"]).first()
            if not existing:
                # Map seed data fields to model fields
                # Note: ScheduledTask requires a template_id, so we'll skip creating these for now
                # as they would need a MessageTemplate to be created first
                continue
                # task = ScheduledTask(
                #     name=task_data["name"],
                #     description=task_data["description"],
                #     template_id=1,  # Would need to create template first
                #     push_targets={"groups": task_data.get("target_groups", [])},
                #     schedule_config={"trigger_type": task_data["trigger_type"], "config": task_data["trigger_config"]},
                #     status=task_data.get("status", "pending"),
                #     enabled=task_data.get("is_active", False),
                #     created_by=str(task_data.get("created_by", 1))
                # )
                # db.add(task)
        
        db.commit()
        db_logger.info("示例定时推送任务数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例定时推送任务数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_statistics_config():
    """创建示例统计配置数据"""
    from models.statistics import StatisticsConfig, StatisticsDashboard, StatisticsAlert
    import json
    
    # 统计配置数据
    sample_configs = [
        {
            "config_key": "statistics.cache_ttl",
            "config_value": 3600,
            "config_type": "integer",
            "title": "统计缓存存活时间",
            "description": "统计数据缓存的存活时间（秒）",
            "category": "cache"
        },
        {
            "config_key": "statistics.realtime_interval",
            "config_value": 60,
            "config_type": "integer", 
            "title": "实时统计更新间隔",
            "description": "实时统计数据的更新间隔（秒）",
            "category": "realtime"
        },
        {
            "config_key": "statistics.export_formats",
            "config_value": ["excel", "csv", "json", "pdf"],
            "config_type": "array",
            "title": "支持的导出格式",
            "description": "统计报表支持的导出格式",
            "category": "export"
        },
        {
            "config_key": "statistics.retention_days",
            "config_value": 90,
            "config_type": "integer",
            "title": "历史数据保留天数",
            "description": "统计历史数据的保留天数",
            "category": "retention"
        }
    ]
    
    # 默认仪表板
    default_dashboard = {
        "name": "系统默认仪表板",
        "description": "系统提供的默认运营仪表板",
        "layout": {
            "grid": {"cols": 12, "rows": 8},
            "breakpoints": {"lg": 1200, "md": 996, "sm": 768, "xs": 480}
        },
        "widgets": [
            {
                "id": "overview_metrics",
                "type": "overview",
                "title": "核心指标总览",
                "position": {"x": 0, "y": 0},
                "size": {"w": 6, "h": 2},
                "config": {"period": "day"}
            },
            {
                "id": "message_trend",
                "type": "chart",
                "title": "消息量趋势",
                "position": {"x": 6, "y": 0},
                "size": {"w": 6, "h": 3},
                "config": {"chart_type": "messages", "period": "hour"}
            },
            {
                "id": "user_activity",
                "type": "chart",
                "title": "用户活跃度",
                "position": {"x": 0, "y": 2},
                "size": {"w": 6, "h": 3},
                "config": {"chart_type": "users", "period": "day"}
            },
            {
                "id": "realtime_monitor",
                "type": "realtime",
                "title": "实时监控",
                "position": {"x": 6, "y": 3},
                "size": {"w": 6, "h": 2},
                "config": {}
            }
        ],
        "refresh_interval": 300,
        "is_public": True,
        "is_system": True,
        "created_by": 1
    }
    
    # 默认预警规则
    default_alerts = [
        {
            "name": "消息处理成功率预警",
            "description": "监控消息处理成功率，低于90%时预警",
            "metric": "message_success_rate",
            "threshold": 90,
            "operator": "<",
            "level": "warning",
            "check_interval": 300,
            "notification_channels": ["email", "wechat"],
            "is_enabled": True,
            "created_by": 1
        },
        {
            "name": "FAQ命中率预警",
            "description": "监控FAQ命中率，低于60%时预警",
            "metric": "faq_hit_rate",
            "threshold": 60,
            "operator": "<",
            "level": "warning",
            "check_interval": 1800,
            "notification_channels": ["email"],
            "is_enabled": True,
            "created_by": 1
        },
        {
            "name": "系统响应时间预警",
            "description": "监控平均响应时间，超过2秒时预警",
            "metric": "avg_response_time",
            "threshold": 2000,
            "operator": ">",
            "level": "error",
            "check_interval": 600,
            "notification_channels": ["email", "wechat"],
            "is_enabled": True,
            "created_by": 1
        },
        {
            "name": "在线用户数预警",
            "description": "监控在线用户数，少于10人时预警",
            "metric": "online_users",
            "threshold": 10,
            "operator": "<",
            "level": "info",
            "check_interval": 900,
            "notification_channels": ["email"],
            "is_enabled": False,
            "created_by": 1
        }
    ]
    
    db = SessionLocal()
    try:
        # 创建统计配置
        for config_data in sample_configs:
            existing = db.query(StatisticsConfig).filter(
                StatisticsConfig.config_key == config_data["config_key"]
            ).first()
            if not existing:
                config = StatisticsConfig(**config_data, created_by=1)
                db.add(config)
        
        # 创建默认仪表板
        existing_dashboard = db.query(StatisticsDashboard).filter(
            StatisticsDashboard.name == default_dashboard["name"]
        ).first()
        if not existing_dashboard:
            dashboard = StatisticsDashboard(**default_dashboard)
            db.add(dashboard)
        
        # 创建默认预警规则
        for alert_data in default_alerts:
            existing_alert = db.query(StatisticsAlert).filter(
                StatisticsAlert.name == alert_data["name"]
            ).first()
            if not existing_alert:
                alert = StatisticsAlert(**alert_data)
                db.add(alert)
        
        db.commit()
        db_logger.info("示例统计配置数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建示例统计配置数据失败: {e}")
        db.rollback()
    finally:
        db.close()


def create_sample_system_configs():
    """创建示例系统配置数据"""
    db = SessionLocal()
    
    try:
        # 检查是否已存在示例数据
        existing_configs = db.query(SystemConfig).first()
        if existing_configs:
            db_logger.info("系统配置示例数据已存在，跳过创建")
            return
        
        # 系统配置示例数据
        sample_configs = [
            {
                "key": "system.name",
                "value": "智能微信客服机器人系统",
                "type": "string",
                "category": "system",
                "title": "系统名称",
                "description": "系统的显示名称",
                "is_required": True
            },
            {
                "key": "system.version",
                "value": "1.0.0",
                "type": "string",
                "category": "system",
                "title": "系统版本",
                "description": "当前系统版本号",
                "is_required": True
            },
            {
                "key": "system.environment",
                "value": "development",
                "type": "string",
                "category": "system",
                "title": "运行环境",
                "description": "系统运行环境",
                "validation_rules": {"enum": ["development", "production", "test"]},
                "is_required": True
            },
            {
                "key": "database.pool_size",
                "value": 20,
                "type": "integer",
                "category": "database",
                "title": "数据库连接池大小",
                "description": "数据库连接池的最大连接数",
                "default_value": 20,
                "validation_rules": {"min_value": 1, "max_value": 100}
            },
            {
                "key": "logging.level",
                "value": "INFO",
                "type": "string",
                "category": "logging",
                "title": "日志级别",
                "description": "系统日志记录级别",
                "default_value": "INFO",
                "validation_rules": {"enum": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]}
            },
            {
                "key": "logging.max_file_size",
                "value": 100,
                "type": "integer",
                "category": "logging",
                "title": "日志文件最大大小(MB)",
                "description": "单个日志文件的最大大小",
                "default_value": 100,
                "validation_rules": {"min_value": 1, "max_value": 1000}
            },
            {
                "key": "cache.ttl",
                "value": 300,
                "type": "integer",
                "category": "cache",
                "title": "缓存生存时间(秒)",
                "description": "缓存项的默认生存时间",
                "default_value": 300,
                "validation_rules": {"min_value": 60, "max_value": 3600}
            },
            {
                "key": "security.session_timeout",
                "value": 86400,
                "type": "integer",
                "category": "security",
                "title": "会话超时时间(秒)",
                "description": "用户会话的超时时间",
                "default_value": 86400,
                "validation_rules": {"min_value": 3600, "max_value": 604800}
            }
        ]
        
        for config_data in sample_configs:
            config = SystemConfig(
                key=config_data["key"],
                value=config_data["value"],
                type=config_data["type"],
                category=config_data["category"],
                title=config_data["title"],
                description=config_data.get("description"),
                default_value=config_data.get("default_value"),
                validation_rules=config_data.get("validation_rules"),
                is_required=config_data.get("is_required", False),
                is_sensitive=config_data.get("is_sensitive", False),
                created_by=1  # admin用户
            )
            db.add(config)
        
        # 日志配置示例数据
        sample_log_configs = [
            {
                "logger_name": "api",
                "level": "INFO",
                "file_path": "./logs/api.log",
                "max_file_size": 10485760,  # 10MB
                "backup_count": 5,
                "format_string": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                "is_enabled": True
            },
            {
                "logger_name": "database", 
                "level": "WARNING",
                "file_path": "./logs/database.log",
                "max_file_size": 10485760,
                "backup_count": 3,
                "format_string": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                "is_enabled": True
            },
            {
                "logger_name": "wechat",
                "level": "INFO",
                "file_path": "./logs/wechat.log", 
                "max_file_size": 20971520,  # 20MB
                "backup_count": 7,
                "format_string": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                "is_enabled": True
            }
        ]
        
        for log_config_data in sample_log_configs:
            log_config = LogConfig(
                logger_name=log_config_data["logger_name"],
                level=log_config_data["level"],
                file_path=log_config_data["file_path"],
                max_file_size=log_config_data["max_file_size"],
                backup_count=log_config_data["backup_count"],
                format_string=log_config_data["format_string"],
                is_enabled=log_config_data["is_enabled"]
            )
            db.add(log_config)
        
        db.commit()
        db_logger.info("系统配置示例数据创建完成")
        
    except Exception as e:
        db.rollback()
        db_logger.error(f"创建系统配置示例数据失败: {e}")
    finally:
        db.close()


def create_sample_groups():
    """创建聊天配置管理示例数据"""
    from models.group import Group
    from models.groups import (
        GroupRule, GroupMember, GroupStrategy, GroupStatistics
    )
    from database.base import SessionLocal
    from datetime import datetime, timedelta
    
    db = SessionLocal()
    
    try:
        db_logger.info("开始创建聊天配置管理示例数据...")
        
        # 示例群组数据
        sample_groups = [
            {
                "name": "产品咨询群",
                "description": "专门处理产品相关咨询的客服群",
                "group_type": "wechat",
                "platform_group_id": "group_001_product",
                "category": "客服",
                "tags": ["产品", "咨询", "客服"],
                "max_members": 500,
                "is_public": True,
                "owner_id": "admin",
                "status": "active",
                "config": {
                    "welcome_message": "欢迎加入产品咨询群！我们将为您提供专业的产品介绍和购买建议。",
                    "auto_reply_enabled": True,
                    "keyword_detection_enabled": True,
                    "faq_enabled": True,
                    "llm_enabled": True,
                    "work_time_start": "09:00",
                    "work_time_end": "18:00",
                    "timezone": "Asia/Shanghai"
                }
            },
            {
                "name": "售后服务群",
                "description": "处理售后服务、退换货等问题的群组",
                "group_type": "wechat",
                "platform_group_id": "group_002_service",
                "category": "售后",
                "tags": ["售后", "退换货", "维修"],
                "max_members": 300,
                "is_public": True,
                "owner_id": "admin",
                "status": "active",
                "config": {
                    "welcome_message": "欢迎来到售后服务群！我们将竭诚为您解决所有售后问题。",
                    "auto_reply_enabled": True,
                    "keyword_detection_enabled": True,
                    "faq_enabled": True,
                    "llm_enabled": True,
                    "work_time_start": "08:00",
                    "work_time_end": "20:00",
                    "timezone": "Asia/Shanghai"
                }
            },
            {
                "name": "VIP客户群",
                "description": "VIP客户专属服务群，提供优质客服体验",
                "group_type": "wechat",
                "platform_group_id": "group_003_vip",
                "category": "VIP",
                "tags": ["VIP", "高端", "专属"],
                "max_members": 100,
                "is_public": False,
                "owner_id": "admin",
                "status": "active",
                "config": {
                    "welcome_message": "尊敬的VIP客户，欢迎您！我们为您提供专属的一对一服务。",
                    "auto_reply_enabled": True,
                    "keyword_detection_enabled": True,
                    "faq_enabled": True,
                    "llm_enabled": True,
                    "work_time_start": "00:00",
                    "work_time_end": "23:59",
                    "timezone": "Asia/Shanghai"
                }
            }
        ]
        
        created_groups = []
        for group_data in sample_groups:
            # Check if group already exists
            existing_group = db.query(Group).filter(
                Group.wx_group_id == group_data.get("platform_group_id")
            ).first()
            
            if existing_group:
                db_logger.info(f"群组 {group_data['name']} 已存在，跳过创建")
                created_groups.append(existing_group)
                continue
            
            # Map seed data fields to model fields
            group = Group(
                name=group_data["name"],
                description=group_data["description"],
                wx_group_id=group_data.get("platform_group_id"),
                member_count=0,  # Will be updated by member data
                status=group_data.get("status", "active"),
                config=group_data.get("config", {})
            )
            db.add(group)
            db.flush()  # 获取ID
            created_groups.append(group)
        
        # 示例群组规则
        sample_rules = [
            {
                "group_id": created_groups[0].id,
                "name": "自动问候规则",
                "rule_type": "welcome",
                "description": "新成员加入时自动发送问候消息",
                "trigger_type": "join",
                "trigger_config": {},
                "action": "reply",
                "action_config": {
                    "message": "欢迎 {member_name} 加入群聊！如有任何问题请随时咨询。",
                    "delay": 2
                },
                "priority": 10,
                "is_enabled": True,
                "created_by": "admin"
            },
            {
                "group_id": created_groups[0].id,
                "name": "关键词自动回复",
                "rule_type": "auto_reply",
                "description": "检测价格相关关键词并自动回复",
                "trigger_type": "keyword",
                "trigger_config": {
                    "keywords": ["价格", "多少钱", "费用", "成本"],
                    "match_type": "any"
                },
                "action": "reply",
                "action_config": {
                    "message": "您好！关于价格问题，请稍等，我为您查询最新的价格信息。"
                },
                "priority": 5,
                "is_enabled": True,
                "created_by": "admin"
            },
            {
                "group_id": created_groups[1].id,
                "name": "工作时间限制",
                "rule_type": "time_restriction",
                "description": "非工作时间自动回复",
                "trigger_type": "time",
                "trigger_config": {
                    "work_hours": {"start": 8, "end": 20},
                    "work_days": [1, 2, 3, 4, 5, 6, 7]
                },
                "action": "reply",
                "action_config": {
                    "message": "当前非工作时间，您的消息已收到，我们将在工作时间内回复您。工作时间：8:00-20:00"
                },
                "priority": 1,
                "is_enabled": True,
                "created_by": "admin"
            }
        ]
        
        for rule_data in sample_rules:
            # Check if rule already exists
            existing_rule = db.query(GroupRule).filter(
                GroupRule.group_id == rule_data["group_id"],
                GroupRule.name == rule_data["name"]
            ).first()
            
            if existing_rule:
                db_logger.info(f"群组规则 {rule_data['name']} 已存在，跳过创建")
                continue
            
            rule = GroupRule(**rule_data)
            db.add(rule)
        
        # 示例群组成员
        sample_members = [
            {
                "group_id": created_groups[0].id,
                "member_id": "user_001",
                "member_name": "张三",
                "nickname": "小张",
                "role": "member",
                "join_time": datetime.now() - timedelta(days=30),
                "message_count": 156,
                "last_active_time": datetime.now() - timedelta(hours=2),
                "is_active": True
            },
            {
                "group_id": created_groups[0].id,
                "member_id": "user_002",
                "member_name": "李四",
                "nickname": "小李",
                "role": "member",
                "join_time": datetime.now() - timedelta(days=15),
                "message_count": 89,
                "last_active_time": datetime.now() - timedelta(hours=5),
                "is_active": True
            },
            {
                "group_id": created_groups[1].id,
                "member_id": "user_003",
                "member_name": "王五",
                "nickname": "小王",
                "role": "admin",
                "join_time": datetime.now() - timedelta(days=60),
                "message_count": 234,
                "last_active_time": datetime.now() - timedelta(minutes=30),
                "is_active": True
            }
        ]
        
        for member_data in sample_members:
            # Check if member already exists
            existing_member = db.query(GroupMember).filter(
                GroupMember.group_id == member_data["group_id"],
                GroupMember.member_id == member_data["member_id"]
            ).first()
            
            if existing_member:
                db_logger.info(f"群组成员 {member_data['member_name']} 已存在，跳过创建")
                continue
            
            member = GroupMember(**member_data)
            db.add(member)
        
        # 示例群组策略
        sample_strategies = [
            {
                "group_id": created_groups[0].id,
                "name": "每日活跃度提升",
                "strategy_type": "engagement",
                "description": "每日发布话题讨论，提升群活跃度",
                "config": {
                    "type": "daily_question",
                    "questions": [
                        "今天大家对哪款产品最感兴趣？",
                        "有什么产品使用心得可以分享吗？",
                        "最近有什么新的需求或建议吗？"
                    ]
                },
                "schedule_config": {
                    "type": "daily",
                    "time": "10:00"
                },
                "is_enabled": True,
                "created_by": "admin"
            },
            {
                "group_id": created_groups[0].id,
                "name": "产品推荐策略",
                "strategy_type": "content_promotion",
                "description": "定期推荐热门产品",
                "config": {
                    "type": "product_showcase",
                    "products": [
                        {"name": "智能手机", "description": "最新款智能手机", "price": "2999元"},
                        {"name": "无线耳机", "description": "高音质无线耳机", "price": "399元"}
                    ]
                },
                "schedule_config": {
                    "type": "weekly",
                    "day": "monday",
                    "time": "14:00"
                },
                "is_enabled": True,
                "created_by": "admin"
            }
        ]
        
        for strategy_data in sample_strategies:
            # Check if strategy already exists
            existing_strategy = db.query(GroupStrategy).filter(
                GroupStrategy.group_id == strategy_data["group_id"],
                GroupStrategy.name == strategy_data["name"]
            ).first()
            
            if existing_strategy:
                db_logger.info(f"群组策略 {strategy_data['name']} 已存在，跳过创建")
                continue
            
            strategy = GroupStrategy(**strategy_data)
            db.add(strategy)
        
        # 更新群组成员数量
        for group in created_groups:
            member_count = db.query(GroupMember).filter(
                GroupMember.group_id == group.id,
                GroupMember.is_active == True
            ).count()
            group.member_count = member_count
        
        db.commit()
        db_logger.info("聊天配置管理示例数据创建完成")
        
    except Exception as e:
        db.rollback()
        db_logger.error(f"创建聊天配置管理示例数据失败: {e}")
    finally:
        db.close()


def create_sample_user_management():
    """创建用户管理示例数据"""
    try:
        from database.base import SessionLocal
        from models.user_management import (
            UserTemplate, UserProfile, UserActivity, UserLoginHistory,
            UserSession, UserNotification, UserSecurityLog
        )
        from models.user import User
        from datetime import datetime, timedelta
        import random
        
        db = SessionLocal()
        
        # 创建用户模板
        templates_data = [
            {
                "name": "客服专员模板",
                "description": "客服人员的默认配置模板",
                "role": "operator",
                "permissions": [
                    "faq:read", "faq:write", "keyword:read", "keyword:write",
                    "product:read", "wechat:read", "wechat:write", "message:read", "message:write"
                ],
                "default_department": "customer_service",
                "default_position": "客服专员",
                "default_settings": {
                    "language": "zh-CN",
                    "timezone": "Asia/Shanghai",
                    "theme": "light",
                    "auto_logout_minutes": 60,
                    "notification_preferences": {
                        "email": True,
                        "in_app": True,
                        "sms": False,
                        "wechat": False
                    }
                },
                "is_active": True,
                "usage_count": 15
            },
            {
                "name": "运营专员模板",
                "description": "运营人员的默认配置模板",
                "role": "operator",
                "permissions": [
                    "statistics:read", "statistics:write", "group:read", "group:write",
                    "scheduled_task:read", "scheduled_task:write", "user_management:read"
                ],
                "default_department": "operations",
                "default_position": "运营专员",
                "default_settings": {
                    "language": "zh-CN",
                    "timezone": "Asia/Shanghai",
                    "theme": "dark",
                    "auto_logout_minutes": 120,
                    "notification_preferences": {
                        "email": True,
                        "in_app": True,
                        "sms": True,
                        "wechat": True
                    }
                },
                "is_active": True,
                "usage_count": 8
            },
            {
                "name": "技术支持模板",
                "description": "技术支持人员的默认配置模板",
                "role": "operator",
                "permissions": [
                    "system:read", "llm:read", "llm:write", "message_processing:read",
                    "message_processing:write", "user_management:read"
                ],
                "default_department": "technical",
                "default_position": "技术支持",
                "default_settings": {
                    "language": "zh-CN",
                    "timezone": "Asia/Shanghai",
                    "theme": "dark",
                    "auto_logout_minutes": 240,
                    "notification_preferences": {
                        "email": True,
                        "in_app": True,
                        "sms": False,
                        "wechat": True
                    }
                },
                "is_active": True,
                "usage_count": 5
            }
        ]
        
        for template_data in templates_data:
            existing = db.query(UserTemplate).filter(UserTemplate.name == template_data["name"]).first()
            if not existing:
                template = UserTemplate(**template_data)
                db.add(template)
        
        # 为现有用户创建详细资料
        users = db.query(User).all()
        profiles_data = [
            {
                "user_id": None,  # 将在循环中设置
                "phone": "13800138000",
                "mobile": "13800138000",
                "department": "admin",
                "position": "系统管理员",
                "employee_id": "ADM001",
                "language": "zh-CN",
                "timezone": "Asia/Shanghai",
                "theme": "light",
                "auto_logout_minutes": 60,
                "notification_preferences": {
                    "email": True,
                    "in_app": True,
                    "sms": True,
                    "wechat": True
                },
                "login_count": 156,
                "failed_login_count": 2,
                "last_login_at": datetime.now() - timedelta(hours=2),
                "last_login_ip": "192.168.1.100",
                "last_activity_at": datetime.now() - timedelta(minutes=30)
            },
            {
                "user_id": None,
                "phone": "13800138001",
                "mobile": "13800138001",
                "department": "operations",
                "position": "运营专员",
                "employee_id": "OPE001",
                "language": "zh-CN",
                "timezone": "Asia/Shanghai",
                "theme": "dark",
                "auto_logout_minutes": 120,
                "notification_preferences": {
                    "email": True,
                    "in_app": True,
                    "sms": False,
                    "wechat": True
                },
                "login_count": 89,
                "failed_login_count": 1,
                "last_login_at": datetime.now() - timedelta(hours=1),
                "last_login_ip": "192.168.1.101",
                "last_activity_at": datetime.now() - timedelta(minutes=15)
            },
            {
                "user_id": None,
                "phone": "13800138002",
                "mobile": "13800138002",
                "department": "customer_service",
                "position": "客服查看员",
                "employee_id": "VIE001",
                "language": "zh-CN",
                "timezone": "Asia/Shanghai",
                "theme": "light",
                "auto_logout_minutes": 60,
                "notification_preferences": {
                    "email": False,
                    "in_app": True,
                    "sms": False,
                    "wechat": False
                },
                "login_count": 45,
                "failed_login_count": 0,
                "last_login_at": datetime.now() - timedelta(hours=4),
                "last_login_ip": "192.168.1.102",
                "last_activity_at": datetime.now() - timedelta(hours=1)
            }
        ]
        
        for i, user in enumerate(users[:3]):  # 只为前3个用户创建资料
            if i < len(profiles_data):
                profile_data = profiles_data[i]
                profile_data["user_id"] = user.id
                
                existing_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
                if not existing_profile:
                    profile = UserProfile(**profile_data)
                    db.add(profile)
        
        # 创建示例用户活动记录
        activity_types = ["login", "logout", "create", "update", "delete", "password_change"]
        for user in users[:3]:
            for _ in range(random.randint(10, 30)):
                activity_data = {
                    "user_id": user.id,
                    "operation_type": random.choice(activity_types),
                    "operation_detail": f"用户{user.username}执行了{random.choice(activity_types)}操作",
                    "result": random.choice(["success", "failed"]),
                    "ip_address": f"192.168.1.{random.randint(100, 200)}",
                    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "created_at": datetime.now() - timedelta(days=random.randint(1, 30))
                }
                activity = UserActivity(**activity_data)
                db.add(activity)
        
        # 创建示例登录历史
        for user in users[:3]:
            for _ in range(random.randint(20, 50)):
                login_time = datetime.now() - timedelta(days=random.randint(1, 30))
                session_duration = random.randint(300, 7200)  # 5分钟到2小时
                
                history_data = {
                    "user_id": user.id,
                    "session_id": f"sess_{user.id}_{random.randint(1000, 9999)}",
                    "status": random.choice(["success", "failed"]),
                    "ip_address": f"192.168.1.{random.randint(100, 200)}",
                    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "login_time": login_time,
                    "logout_time": login_time + timedelta(seconds=session_duration),
                    "session_duration": session_duration,
                    "failure_reason": "密码错误" if random.random() < 0.1 else None,
                    "is_suspicious": random.random() < 0.05
                }
                history = UserLoginHistory(**history_data)
                db.add(history)
        
        # 创建示例通知
        notification_types = ["email", "in_app", "sms"]
        notification_categories = ["welcome", "security", "account", "system"]
        
        for user in users[:3]:
            for _ in range(random.randint(5, 15)):
                notification_data = {
                    "user_id": user.id,
                    "type": random.choice(notification_types),
                    "title": f"系统通知 - {random.choice(['密码过期提醒', '登录异常', '账户更新', '系统维护'])}",
                    "content": f"这是给{user.nickname}的一条示例通知消息。请及时处理相关事项。",
                    "is_read": random.random() < 0.7,
                    "read_at": datetime.now() - timedelta(hours=random.randint(1, 48)) if random.random() < 0.7 else None,
                    "is_sent": True,
                    "sent_at": datetime.now() - timedelta(hours=random.randint(1, 72)),
                    "priority": random.choice(["low", "normal", "high"]),
                    "category": random.choice(notification_categories),
                    "created_at": datetime.now() - timedelta(hours=random.randint(1, 72))
                }
                notification = UserNotification(**notification_data)
                db.add(notification)
        
        # 创建示例安全日志
        security_events = ["suspicious_login", "password_attempt", "unusual_activity"]
        severities = ["info", "warning", "error"]
        
        for user in users[:3]:
            for _ in range(random.randint(2, 8)):
                security_data = {
                    "user_id": user.id,
                    "event_type": random.choice(security_events),
                    "severity": random.choice(severities),
                    "description": f"检测到用户{user.username}的{random.choice(security_events)}事件",
                    "ip_address": f"192.168.1.{random.randint(100, 200)}",
                    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "risk_score": random.randint(1, 10),
                    "is_resolved": random.random() < 0.8,
                    "resolved_at": datetime.now() - timedelta(hours=random.randint(1, 24)) if random.random() < 0.8 else None,
                    "auto_action_taken": random.choice(["none", "logout_user", "lock_account"]) if random.random() < 0.3 else None,
                    "event_data": {
                        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                        "location": "北京市",
                        "device": "Windows PC"
                    },
                    "created_at": datetime.now() - timedelta(hours=random.randint(1, 72))
                }
                security_log = UserSecurityLog(**security_data)
                db.add(security_log)
        
        db.commit()
        db.close()
        
        db_logger.info("用户管理示例数据创建完成")
        
    except Exception as e:
        db_logger.error(f"创建用户管理示例数据失败: {e}")
        if 'db' in locals():
            db.rollback()
            db.close()


def create_default_monitor_group():
    """创建默认监听群组"""
    from models.wechat_group import WeChatGroup, WeChatConfig
    
    DEFAULT_MONITOR_GROUP_ID = "SYS00000000"
    default_group_name = "__回复所有人消息配置__"
    
    db = SessionLocal()
    try:
        # 检查是否已存在默认监听群组
        existing_group = db.query(WeChatGroup).filter(
            WeChatGroup.group_id == DEFAULT_MONITOR_GROUP_ID
        ).first()
        
        if existing_group:
            db_logger.info(f"默认监听群组已存在: {existing_group.group_name}")
            return
        
        # 获取默认微信配置，如果不存在则创建
        default_config = db.query(WeChatConfig).first()
        if not default_config:
            db_logger.info("创建默认微信配置...")
            default_config = WeChatConfig(
                name="主微信账号",
                description="主要客服微信账号",
                account_type="personal",
                wxid="wxid_123456",
                nickname="客服小助手",
                avatar="https://example.com/avatar.jpg",
                auto_reply_enabled=True,
                keyword_detection_enabled=True,
                faq_enabled=True,
                llm_enabled=True,
                work_time_start="09:00",
                work_time_end="18:00",
                status="active",
                connection_status="disconnected",
                stats={
                    "total_messages": 0,
                    "today_messages": 0,
                    "total_groups": 0,
                    "online_time": 0
                }
            )
            db.add(default_config)
            db.commit()
            db.refresh(default_config)
            db_logger.info("默认微信配置创建完成")
        
        # 创建默认监听群组（context_config 与 GroupCreate / 管理端新建表单对齐，便于缺省行为一致）
        default_monitor_context_config = {
            "include_group_info": True,
            "include_user_info": True,
            "include_message_history": True,
            "include_faq_info": True,
            "include_product_info": True,
            "max_history_messages": 15,
            "max_faq_items": 3,
            "max_product_items": 2,
            "max_context_tokens": 2000,
            "max_response_tokens": 1000,
            "context_compression": True,
            "llm_message_merge_delay_seconds": 3,
            "auto_grab_red_packet": True,
            "auto_accept_transfer": True,
        }
        group_data = {
            "group_id": DEFAULT_MONITOR_GROUP_ID,
            "group_name": default_group_name,
            "group_owner": DEFAULT_MONITOR_GROUP_ID,
            "config_id": default_config.id,
            "max_member_count": 500,
            "status": "active",
            "auto_reply_enabled": True,
            "keyword_detection_enabled": True,
            "faq_enabled": True,
            "llm_enabled": True,  # 缺省打开llm_enabled
            "message_save_enabled": True,  # 缺省打开消息保存
            "notice": "系统自动创建的默认监听群组，用于全局监听配置",  # 使用notice字段存储描述信息
            "context_config": default_monitor_context_config,
        }
        
        group = WeChatGroup(**group_data)
        db.add(group)
        db.commit()
        db.refresh(group)
        db_logger.info(f"已创建默认监听群组: {group.group_name} (ID: {group.group_id})")
        
    except Exception as e:
        db_logger.error(f"创建默认监听群组时发生错误: {e}", exc_info=True)
        db.rollback()
    finally:
        db.close()


def create_all_sample_data():
    """创建所有示例数据"""
    db_logger.info("开始创建示例数据...")
    
    # create_sample_faqs()  # 注释掉常用问答数据
    create_sample_keywords()
    # create_sample_products()  # 注释掉产品信息数据
    # create_sample_wechat_groups()
    create_sample_llm_configs()
    create_sample_scheduled_tasks()
    create_sample_statistics_config()
    create_sample_system_configs()
    create_sample_groups()
    create_sample_user_management()
    create_default_monitor_group()  # 创建默认监听群组
    upsert_assistant_faq_seed_data()
    
    db_logger.info("所有示例数据创建完成")


if __name__ == "__main__":
    create_all_sample_data()