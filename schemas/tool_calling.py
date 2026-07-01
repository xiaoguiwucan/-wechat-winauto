"""
工具调用相关数据模式
"""
from typing import Optional, List, Dict, Any, Union, Literal
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict, validator


class ToolCallStatus(str, Enum):
    """工具调用状态"""
    PENDING = "pending"      # 等待执行
    RUNNING = "running"      # 执行中
    SUCCESS = "success"      # 执行成功
    FAILED = "failed"        # 执行失败
    CANCELLED = "cancelled"  # 已取消


class ToolType(str, Enum):
    """工具类型"""
    ORDER = "order"          # 订单相关
    NOTIFICATION = "notification"  # 通知相关
    DATA_QUERY = "data_query"      # 数据查询
    FILE_OPERATION = "file_operation"  # 文件操作
    SYSTEM_ACTION = "system_action"    # 系统操作


class ToolCall(BaseModel):
    """工具调用定义"""
    tool_name: str = Field(..., description="工具名称")
    tool_type: ToolType = Field(..., description="工具类型")
    parameters: Dict[str, Any] = Field(..., description="工具参数")
    description: Optional[str] = Field(None, description="工具描述")
    
    # 执行配置
    timeout: int = Field(30, ge=1, le=300, description="超时时间(秒)")
    retry_count: int = Field(0, ge=0, le=3, description="重试次数")
    priority: int = Field(1, ge=1, le=10, description="优先级")
    
    model_config = ConfigDict(str_strip_whitespace=True)


class ToolCallResult(BaseModel):
    """工具调用结果"""
    tool_name: str = Field(..., description="工具名称")
    status: ToolCallStatus = Field(..., description="执行状态")
    
    # 结果数据
    result_data: Optional[Dict[str, Any]] = Field(None, description="执行结果数据")
    error_message: Optional[str] = Field(None, description="错误信息")
    
    # 执行信息
    execution_time: float = Field(..., description="执行时间(秒)")
    started_at: datetime = Field(..., description="开始时间")
    completed_at: Optional[datetime] = Field(None, description="完成时间")
    
    # 重试信息
    retry_count: int = Field(0, description="实际重试次数")
    
    model_config = ConfigDict(protected_namespaces=())


class LLMResponseWithTools(BaseModel):
    """包含工具调用的LLM响应"""
    # 基础回复
    reply_content: str = Field(..., description="回复给用户的内容")
    reply_type: str = Field("text", description="回复类型")
    
    # 工具调用
    tool_calls: List[ToolCall] = Field(default_factory=list, description="需要调用的工具列表")
    requires_tool_result: bool = Field(
        False,
        description="是否需要等待工具执行结果后再进行二次回复",
    )
    
    # 元数据
    confidence: float = Field(0.8, ge=0.0, le=1.0, description="置信度")
    reasoning: Optional[str] = Field(None, description="推理过程")
    
    # 执行结果（由系统填充）
    tool_results: List[ToolCallResult] = Field(default_factory=list, description="工具执行结果")
    
    model_config = ConfigDict(protected_namespaces=())


class ToolExecutionRequest(BaseModel):
    """工具执行请求"""
    tool_calls: List[ToolCall] = Field(..., min_length=1, description="工具调用列表")
    user_id: Optional[str] = Field(None, description="用户ID")
    group_id: Optional[str] = Field(None, description="聊天配置ID")
    group_name: Optional[str] = Field(None, description="群组/私聊名称")
    config_id: Optional[int] = Field(None, description="微信配置ID，用于识别是个人微信还是企业微信")
    llm_config_id: Optional[int] = Field(None, description="本轮工具调用应使用的LLM配置ID")
    context: Optional[Dict[str, Any]] = Field(None, description="上下文信息")
    
    # 执行配置
    parallel_execution: bool = Field(True, description="是否并行执行")
    max_execution_time: int = Field(60, ge=1, le=300, description="最大执行时间(秒)")


class ToolExecutionResponse(BaseModel):
    """工具执行响应"""
    success: bool = Field(..., description="是否全部成功")
    results: List[ToolCallResult] = Field(..., description="执行结果列表")
    total_time: float = Field(..., description="总执行时间")
    success_count: int = Field(..., description="成功数量")
    failed_count: int = Field(..., description="失败数量")
    
    # 错误信息
    errors: List[str] = Field(default_factory=list, description="错误信息列表")
    
    model_config = ConfigDict(protected_namespaces=())


# === 工具注册表 ===

class ToolRegistry:
    """工具注册表 - 管理所有工具实例"""
    
    def __init__(self):
        self.tools: Dict[str, Any] = {}  # 存储工具实例 {tool_name: tool_instance}
    
    def register_tool(self, tool_instance):
        """
        注册工具实例
        
        Args:
            tool_instance: BaseTool的实例
        """
        from schemas.base_tool import BaseTool
        if not isinstance(tool_instance, BaseTool):
            raise TypeError(f"工具必须继承自BaseTool: {type(tool_instance)}")
        
        tool_name = tool_instance.get_name()
        self.tools[tool_name] = tool_instance

    def unregister_tool(self, tool_name: str) -> bool:
        """注销工具实例（主要用于扩展卸载/重载）"""
        return self.tools.pop(tool_name, None) is not None
    
    def get_tool(self, tool_name: str) -> Optional[Any]:
        """获取工具实例"""
        return self.tools.get(tool_name)
    
    def get_tool_info(self, tool_name: str) -> Optional[Dict[str, Any]]:
        """获取工具信息"""
        tool = self.tools.get(tool_name)
        if tool:
            return tool.get_tool_info()
        return None
    
    def list_tools(self) -> List[str]:
        """列出所有工具名称"""
        return list(self.tools.keys())
    
    def is_tool_available(self, tool_name: str) -> bool:
        """检查工具是否可用"""
        tool = self.tools.get(tool_name)
        return tool is not None and tool.is_enabled()
    
    def get_all_tools_info(self) -> List[Dict[str, Any]]:
        """获取所有工具的信息"""
        return [tool.get_tool_info() for tool in self.tools.values() if tool.is_enabled()]


# 全局工具注册表
tool_registry = ToolRegistry()
