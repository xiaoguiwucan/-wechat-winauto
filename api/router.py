"""
API路由汇总
"""
from fastapi import APIRouter
from .auth import router as auth_router
from .faq import router as faq_router
from .keyword import router as keyword_router
from .product import router as product_router
from .wechat import router as wechat_router
from .llm import router as llm_router
from .message_processing import router as message_processing_router
from .unified_broadcast import router as unified_broadcast_router
from .drip_broadcast import router as drip_broadcast_router
from .scheduled_task import router as scheduled_task_router
from .statistics import router as statistics_router
from .system_config import router as system_config_router
from .groups import router as groups_router
from .user_management import router as user_management_router
from .intelligent_reply import router as intelligent_reply_router
from .tool_calling import router as tool_calling_router
from .order import router as order_router
from .wecom import router as wecom_router
from .wecom_third_party import router as wecom_third_party_router, callback_router as wecom_third_party_callback_router
from .wecom_broadcast import router as wecom_broadcast_router
from .external_api import router as external_api_router
from .file_management import router as file_management_router
from .xianyu import router as xianyu_router
from .extensions import router as extensions_router
from .assistant import router as assistant_router

# 创建主路由
api_router = APIRouter()

# 导入路由
api_router.include_router(auth_router, prefix="/auth", tags=["认证"])
api_router.include_router(faq_router, prefix="/faq", tags=["FAQ管理"])
api_router.include_router(keyword_router, prefix="/keywords", tags=["关键词管理"])
api_router.include_router(product_router, prefix="/products", tags=["商品管理"])
api_router.include_router(wechat_router, prefix="/wechat", tags=["微信管理"])
api_router.include_router(llm_router, prefix="/llm", tags=["大模型管理"])
api_router.include_router(message_processing_router, prefix="/messages", tags=["消息处理"])
api_router.include_router(scheduled_task_router, prefix="/scheduled-tasks", tags=["定时推送"])
api_router.include_router(unified_broadcast_router, prefix="/unified-broadcast", tags=["统一群发"])
api_router.include_router(drip_broadcast_router, prefix="/drip-broadcast", tags=["滴灌群发"])
api_router.include_router(statistics_router, prefix="/statistics", tags=["统计分析"])
api_router.include_router(system_config_router, prefix="/system", tags=["系统配置"])
api_router.include_router(groups_router, prefix="/groups", tags=["聊天配置管理"])
api_router.include_router(user_management_router, prefix="/user-management", tags=["用户管理"])
api_router.include_router(intelligent_reply_router, prefix="/intelligent-reply", tags=["智能回复"])
api_router.include_router(tool_calling_router, prefix="/tools", tags=["工具调用"])
api_router.include_router(order_router, prefix="/orders", tags=["订单管理"])
api_router.include_router(wecom_router, prefix="/wecom", tags=["企业微信"])
api_router.include_router(wecom_third_party_router, prefix="/wecom_third_party", tags=["企业微信管理"])
api_router.include_router(wecom_broadcast_router, prefix="/wecom_third_party/broadcast", tags=["企业微信群发"])
# 回调路由单独注册，不使用前缀，直接通过 /api/v1/wecom_third_party_callback 访问
api_router.include_router(wecom_third_party_callback_router, tags=["企业微信回调"])
api_router.include_router(external_api_router, prefix="/external-api", tags=["外部API配置"])
api_router.include_router(file_management_router, prefix="/file-management", tags=["文件管理"])
api_router.include_router(xianyu_router, prefix="/xianyu", tags=["闲鱼管理"])
api_router.include_router(extensions_router, prefix="/extensions", tags=["扩展管理"])
api_router.include_router(assistant_router, prefix="/assistant", tags=["智能体助手"])

# 其他模块路由将在后续添加
# 临时健康检查路由
@api_router.get("/ping")
async def ping():
    """API健康检查"""
    return {"message": "pong"}