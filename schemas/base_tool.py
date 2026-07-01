"""
工具基类定义
所有工具都应该继承此基类并实现相应的方法
"""
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest


class BaseTool(ABC):
    """工具基类"""
    
    @abstractmethod
    def get_name(self) -> str:
        """获取工具名称"""
        pass
    
    @abstractmethod
    def get_description(self) -> str:
        """获取工具描述"""
        pass
    
    @abstractmethod
    def get_tool_type(self) -> ToolType:
        """获取工具类型"""
        pass
    
    @abstractmethod
    def get_parameters(self) -> Dict[str, Any]:
        """获取工具参数定义"""
        pass
    
    @abstractmethod
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """
        执行工具
        
        Args:
            tool_call: 工具调用信息
            request: 工具执行请求
            
        Returns:
            执行结果字典
        """
        pass
    
    def is_enabled(self) -> bool:
        """工具是否启用，默认启用"""
        return True
    
    def get_timeout(self) -> int:
        """获取工具默认超时时间（秒），默认30秒"""
        return 30
    
    def get_max_retry(self) -> int:
        """获取工具最大重试次数，默认0次"""
        return 0
    
    def get_tool_info(self) -> Dict[str, Any]:
        """获取完整的工具信息"""
        return {
            "tool_name": self.get_name(),
            "tool_type": self.get_tool_type(),
            "description": self.get_description(),
            "parameters": self.get_parameters(),
            "enabled": self.is_enabled(),
            "timeout": self.get_timeout(),
            "max_retry": self.get_max_retry()
        }

