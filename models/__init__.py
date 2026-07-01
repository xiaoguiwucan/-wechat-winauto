"""
数据模型模块

导入所有模型以确保它们被SQLAlchemy识别
"""
from .base import BaseModel
from .user import User
from .group import Group
from .faq import FAQ, FAQCategory
from .assistant_faq import AssistantFAQ
from .keyword import Keyword
from .product import Product, ProductCategory
from .chat_record import ChatRecord
from .scheduled_task import ScheduledTask
from .conversation import ConversationConfig, ConversationSession
from .system_config import (
    SystemConfig, ConfigHistory, LogConfig, SystemMonitor, 
    SystemAlert, SystemTask, BackupRecord, MaintenanceRecord,
    add_system_config_relationships
)
from .statistics import (
    StatisticsReport, StatisticsDashboard, StatisticsAlert, 
    StatisticsHistory, StatisticsCache, StatisticsConfig,
    add_statistics_relationships
)
from .wechat_group import WeChatGroup, WeChatGroupMember, WeChatMessage, WeChatConfig, WeChatListener, WeChatAutoReply, WeChatFriend, BroadcastConfig, BroadcastMessageQueue
from .external_api_config import ExternalApiConfig
# WeChatSystemConfig model removed - migrated to unified config system
from .llm_config import LLMConfig, LLMLog, PromptTemplate, LLMUsageStats, LLMRateLimit
from .message_processing import (
    Conversation, ConversationMessage, IntentPattern, ProcessingRule,
    ResponseTemplate, ProcessingLog, ContextSession, MessageProcessingConfig
)
from .groups import (
    GroupRule, GroupMember, GroupStrategy, GroupStatistics,
    GroupInvitation, GroupPermission, GroupAuditLog, add_group_relationships
)
from .user_management import (
    UserActivity, UserLoginHistory, UserProfile, UserTemplate, 
    UserSession, UserNotification, UserSecurityLog, add_user_management_relationships
)
from .order import (
    Customer, Order, OrderItem, OrderLog, OrderTemplate,
    OrderStatus, PaymentStatus, PaymentMethod
)
from .wecom_third_party import WeComThirdPartyInstance
from .drip_broadcast import DripBroadcastConfig, DripBroadcastContact

# 导出所有模型
__all__ = [
    "BaseModel",
    "User",
    "Group", 
    "FAQ",
    "FAQCategory",
    "AssistantFAQ",
    "Keyword",
    "Product",
    "ProductCategory",
    "ChatRecord",
    "ScheduledTask",
    "ConversationConfig",
    "ConversationSession",
    "SystemConfig",
    "ConfigHistory",
    "LogConfig",
    "SystemMonitor",
    "SystemAlert",
    "SystemTask",
    "BackupRecord",
    "MaintenanceRecord",
    "StatisticsReport",
    "StatisticsDashboard", 
    "StatisticsAlert",
    "StatisticsHistory",
    "StatisticsCache",
    "StatisticsConfig",
    "WeChatGroup",
    "WeChatGroupMember", 
    "WeChatMessage",
    "WeChatConfig",
    "WeChatFriend",
    "WeChatListener",
    "WeChatAutoReply",
    # "WeChatSystemConfig",  # Removed - migrated to unified config system
    "BroadcastConfig",
    "BroadcastMessageQueue",
    "ExternalApiConfig",
    "LLMConfig",
    "LLMLog",
    "PromptTemplate",
    "LLMUsageStats",
    "LLMRateLimit",
    
    # Message Processing models
    "Conversation",
    "ConversationMessage",
    "IntentPattern",
    "ProcessingRule",
    "ResponseTemplate",
    "ProcessingLog",
    "ContextSession",
    "MessageProcessingConfig",
    
    # Group Management models
    "GroupRule",
    "GroupMember", 
    "GroupStrategy",
    "GroupStatistics",
    "GroupInvitation",
    "GroupPermission",
    "GroupAuditLog",
    
    # User Management models
    "UserActivity",
    "UserLoginHistory",
    "UserProfile",
    "UserTemplate",
    "UserSession",
    "UserNotification",
    "UserSecurityLog",
    
    # Order Management models
    "Customer",
    "Order",
    "OrderItem", 
    "OrderLog",
    "OrderTemplate",
    "OrderStatus",
    "PaymentStatus",
    "PaymentMethod",
    
    # WeCom Third Party models
    "WeComThirdPartyInstance",

    # Drip Broadcast models
    "DripBroadcastConfig",
    "DripBroadcastContact",
]


def initialize_model_relationships():
    """初始化模型关系 - 在所有模型加载完成后调用"""
    try:
        # 暂时注释掉关系初始化以避免循环依赖问题
        # add_group_relationships()
        # add_user_management_relationships()
        # add_system_config_relationships()
        # add_statistics_relationships()
        pass
    except Exception as e:
        # 如果关系已经初始化过，忽略错误
        pass