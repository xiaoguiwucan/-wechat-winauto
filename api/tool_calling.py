"""
工具调用API接口
"""
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database.base import get_db
from schemas.tool_calling import (
    ToolExecutionRequest, ToolExecutionResponse, ToolCallResult,
    LLMResponseWithTools, tool_registry
)
from core.tool_execution_manager import get_tool_execution_service
from config.logging import api_logger

router = APIRouter(prefix="/api/tool-calling", tags=["工具调用"])


@router.post("/execute", response_model=ToolExecutionResponse)
async def execute_tools(
    request: ToolExecutionRequest,
    db: Session = Depends(get_db)
):
    """执行工具调用"""
    try:
        api_logger.info(f"[execute_tools] 收到工具执行请求 - 工具数量: {len(request.tool_calls)}")
        
        service = get_tool_execution_service()
        result = await service.execute_tools(request)
        
        api_logger.info(f"[execute_tools] 工具执行完成 - 成功: {result.success_count}, 失败: {result.failed_count}")
        
        return result
        
    except Exception as e:
        api_logger.error(f"[execute_tools] 工具执行异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tools", response_model=List[Dict[str, Any]])
async def list_available_tools():
    """获取可用工具列表"""
    try:
        tools = tool_registry.get_all_tools_info()
        api_logger.info(f"[list_available_tools] 返回 {len(tools)} 个可用工具")
        return tools
        
    except Exception as e:
        api_logger.error(f"[list_available_tools] 获取工具列表异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tools/{tool_name}", response_model=Dict[str, Any])
async def get_tool_info(tool_name: str):
    """获取特定工具的详细信息"""
    try:
        tool_info = tool_registry.get_tool_info(tool_name)
        if not tool_info:
            raise HTTPException(status_code=404, detail=f"工具 {tool_name} 不存在")
        
        return tool_info
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"[get_tool_info] 获取工具信息异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/test", response_model=ToolExecutionResponse)
async def test_tool_execution(
    tool_name: str,
    parameters: Dict[str, Any],
    db: Session = Depends(get_db)
):
    """测试工具执行"""
    try:
        api_logger.info(f"[test_tool_execution] 测试工具执行 - 工具: {tool_name}")
        
        # 获取工具实例
        tool = tool_registry.get_tool(tool_name)
        if not tool:
            raise HTTPException(status_code=404, detail=f"工具 {tool_name} 不存在")
        
        # 创建测试工具调用
        from schemas.tool_calling import ToolCall
        test_tool_call = ToolCall(
            tool_name=tool_name,
            tool_type=tool.get_tool_type(),
            parameters=parameters,
            description=f"测试 {tool_name}"
        )
        
        # 执行测试
        service = get_tool_execution_service()
        request = ToolExecutionRequest(tool_calls=[test_tool_call])
        result = await service.execute_tools(request)
        
        api_logger.info(f"[test_tool_execution] 测试完成 - 成功: {result.success}")
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"[test_tool_execution] 测试工具执行异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
