"""
工具执行服务管理器
管理全局ToolExecutionService实例
"""
from typing import Optional
from sqlalchemy.orm import Session
from services.tool_execution_service import ToolExecutionService
from schemas.tool_calling import tool_registry
from config.logging import app_logger

# 尝试导入工具类，如果失败则设置为None
try:
    from tools import (
        CreateOrderTool,
        UpdateOrderTool,
        AddOrderItemTool,
        QueryOrderTool,
        SendNotificationTool,
        SendMediaTool,
        SendLocationTool,
        SendAtNotificationTool,
        SendPersonalCardTool,
        SendFavoriteTool,
        SwitchSessionModeTool,
        PythonCodeExecutorTool,
        CreateBroadcastConfigTool,
        UpdateCustomerNoteTool,
        WeComContactPersonalLabelTool,
    )
    from tools.set_friend_remark_tag_tool import SetFriendRemarkTagTool
    from tools.clear_session_chat_history_tool import ClearSessionChatHistoryTool
    from tools.cancel_no_reply_followup_tool import CancelNoReplyFollowupTool

    TOOLS_AVAILABLE = True
except ImportError as e:
    app_logger.warning(f"工具模块导入失败: {e}")
    app_logger.warning("工具功能将不可用，但程序会继续运行")
    CreateOrderTool = None
    UpdateOrderTool = None
    AddOrderItemTool = None
    QueryOrderTool = None
    SendNotificationTool = None
    SendMediaTool = None
    SendLocationTool = None
    SendAtNotificationTool = None
    SendPersonalCardTool = None
    SendFavoriteTool = None
    SwitchSessionModeTool = None
    PythonCodeExecutorTool = None
    CreateBroadcastConfigTool = None
    UpdateCustomerNoteTool = None
    WeComContactPersonalLabelTool = None
    SetFriendRemarkTagTool = None
    ClearSessionChatHistoryTool = None
    CancelNoReplyFollowupTool = None
    TOOLS_AVAILABLE = False

# 全局ToolExecutionService实例
_tool_execution_service: Optional[ToolExecutionService] = None


def get_tool_execution_service() -> ToolExecutionService:
    """获取全局ToolExecutionService实例"""
    global _tool_execution_service
    if _tool_execution_service is None:
        raise RuntimeError("ToolExecutionService尚未初始化")
    return _tool_execution_service


def initialize_tool_execution_service(db: Session) -> bool:
    """
    初始化全局ToolExecutionService实例
    
    Args:
        db: 数据库会话
        
    Returns:
        是否初始化成功
    """
    global _tool_execution_service
    try:
        app_logger.info("初始化ToolExecutionService...")
        
        # 检查工具是否可用
        if not TOOLS_AVAILABLE:
            app_logger.warning("工具模块不可用，跳过工具注册")
            # 即使没有工具，也创建服务实例，以便其他功能可以正常使用
            _tool_execution_service = ToolExecutionService(db)
            app_logger.info("ToolExecutionService初始化完成（无工具）")
            return True
        
        # 注册所有工具（只注册成功导入的工具）
        app_logger.info("注册工具...")
        registered_count = 0
        
        if CreateOrderTool is not None:
            try:
                tool_registry.register_tool(CreateOrderTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册CreateOrderTool失败: {e}")
        
        if UpdateOrderTool is not None:
            try:
                tool_registry.register_tool(UpdateOrderTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册UpdateOrderTool失败: {e}")
        
        if AddOrderItemTool is not None:
            try:
                tool_registry.register_tool(AddOrderItemTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册AddOrderItemTool失败: {e}")
        
        if QueryOrderTool is not None:
            try:
                tool_registry.register_tool(QueryOrderTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册QueryOrderTool失败: {e}")
        
        if SendNotificationTool is not None:
            try:
                tool_registry.register_tool(SendNotificationTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendNotificationTool失败: {e}")
        
        if SendMediaTool is not None:
            try:
                tool_registry.register_tool(SendMediaTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendMediaTool失败: {e}")
        
        if SendLocationTool is not None:
            try:
                tool_registry.register_tool(SendLocationTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendLocationTool失败: {e}")

        if SendAtNotificationTool is not None:
            try:
                tool_registry.register_tool(SendAtNotificationTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendAtNotificationTool失败: {e}")
        
        if SendPersonalCardTool is not None:
            try:
                tool_registry.register_tool(SendPersonalCardTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendPersonalCardTool失败: {e}")

        if SendFavoriteTool is not None:
            try:
                tool_registry.register_tool(SendFavoriteTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SendFavoriteTool失败: {e}")

        if SwitchSessionModeTool is not None:
            try:
                tool_registry.register_tool(SwitchSessionModeTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SwitchSessionModeTool失败: {e}")
        
        if PythonCodeExecutorTool is not None:
            try:
                tool_registry.register_tool(PythonCodeExecutorTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册PythonCodeExecutorTool失败: {e}")
        
        if CreateBroadcastConfigTool is not None:
            try:
                tool_registry.register_tool(CreateBroadcastConfigTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册CreateBroadcastConfigTool失败: {e}")
        
        if UpdateCustomerNoteTool is not None:
            try:
                tool_registry.register_tool(UpdateCustomerNoteTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册UpdateCustomerNoteTool失败: {e}")

        if WeComContactPersonalLabelTool is not None:
            try:
                tool_registry.register_tool(WeComContactPersonalLabelTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册WeComContactPersonalLabelTool失败: {e}")

        if SetFriendRemarkTagTool is not None:
            try:
                tool_registry.register_tool(SetFriendRemarkTagTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册SetFriendRemarkTagTool失败: {e}")

        if ClearSessionChatHistoryTool is not None:
            try:
                tool_registry.register_tool(ClearSessionChatHistoryTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册ClearSessionChatHistoryTool失败: {e}")

        if CancelNoReplyFollowupTool is not None:
            try:
                tool_registry.register_tool(CancelNoReplyFollowupTool(db))
                registered_count += 1
            except Exception as e:
                app_logger.warning(f"注册CancelNoReplyFollowupTool失败: {e}")
        
        registered_tools = tool_registry.list_tools()
        app_logger.info(f"已注册 {len(registered_tools)} 个工具: {', '.join(registered_tools) if registered_tools else '无'}")
        
        # 创建服务实例
        _tool_execution_service = ToolExecutionService(db)
        
        app_logger.info("ToolExecutionService初始化成功")
        return True
        
    except Exception as e:
        app_logger.error(f"ToolExecutionService初始化失败: {e}")
        _tool_execution_service = None
        return False


def cleanup_tool_execution_service():
    """清理全局ToolExecutionService实例"""
    global _tool_execution_service
    if _tool_execution_service is not None:
        try:
            app_logger.info("清理ToolExecutionService资源...")
            if hasattr(_tool_execution_service, 'db') and _tool_execution_service.db:
                _tool_execution_service.db.close()
            _tool_execution_service = None
            app_logger.info("ToolExecutionService资源清理完成")
        except Exception as e:
            app_logger.error(f"清理ToolExecutionService资源失败: {e}")


def is_tool_execution_service_initialized() -> bool:
    """检查ToolExecutionService是否已初始化"""
    return _tool_execution_service is not None

