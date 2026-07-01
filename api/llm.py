"""
大模型API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import json

from database.base import get_db
from services.llm_service import LLMService
from schemas.llm import (
    LLMConfigCreate, LLMConfigUpdate, LLMConfigInDB, LLMConfigSearch, LLMConfigSearchResponse,
    ChatRequest, ChatResponse, ChatStreamChunk, BatchChatRequest, BatchChatResponse,
    ModelTestRequest, ModelTestResult, LLMHealthCheck, LLMStats,
    PromptTemplate,
    PromptTemplateUpdate,
    PromptTemplateApply,
    MessageRole,
    ChatMessage,
    LLMProvider,
)
from core.dependencies import (
    get_current_user, require_permission,
    require_llm_read, require_llm_write, require_llm_delete
)
from utils.response import success_response, error_response, pagination_response
from config.logging import api_logger

router = APIRouter()


# === 配置管理 ===

@router.get("/configs")
async def get_llm_configs(
    page: Optional[int] = Query(None, ge=1, description="页码"),
    size: Optional[int] = Query(None, ge=1, le=100, description="页大小"),
    skip: Optional[int] = Query(None, ge=0, description="跳过数量"),
    limit: Optional[int] = Query(None, ge=1, le=100, description="返回数量"),
    enabled_only: bool = Query(False, description="仅返回启用的配置"),
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """获取LLM配置列表"""
    try:
        # 支持两种分页参数格式：page/size 和 skip/limit
        if page is not None and size is not None:
            # 使用 page/size 格式
            skip = (page - 1) * size
            limit = size
        elif skip is not None and limit is not None:
            # 使用 skip/limit 格式
            pass
        else:
            # 默认值
            skip = 0
            limit = 20
        
        service = LLMService(db)
        configs, total = service.get_configs(skip=skip, limit=limit, enabled_only=enabled_only)
        
        configs_data = [LLMConfigInDB.model_validate(config) for config in configs]
        
        # 计算当前页码
        current_page = skip // limit + 1 if limit > 0 else 1
        
        return pagination_response(
            list_data=configs_data,
            total=total,
            page=current_page,
            page_size=limit
        )
    except Exception as e:
        api_logger.error(f"获取LLM配置列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取配置列表失败"
        )


@router.post("/configs/search", response_model=LLMConfigSearchResponse)
async def search_llm_configs(
    search_request: LLMConfigSearch,
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """搜索LLM配置"""
    try:
        service = LLMService(db)
        result = service.search_configs(search_request)
        return result
    except Exception as e:
        api_logger.error(f"搜索LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="搜索配置失败"
        )


@router.get("/configs/{config_id}", response_model=LLMConfigInDB)
async def get_llm_config(
    config_id: int,
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """获取LLM配置详情"""
    try:
        service = LLMService(db)
        config = service.get_config(config_id)
        
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="配置不存在"
            )
        
        return LLMConfigInDB.model_validate(config)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取配置失败"
        )


@router.post("/configs", response_model=LLMConfigInDB)
async def create_llm_config(
    config_data: LLMConfigCreate,
    current_user = Depends(require_llm_write),
    db: Session = Depends(get_db)
):
    """创建LLM配置"""
    try:
        service = LLMService(db)
        config = service.create_config(config_data)
        return LLMConfigInDB.model_validate(config)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"创建LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建配置失败"
        )


@router.put("/configs/{config_id}", response_model=LLMConfigInDB)
async def update_llm_config(
    config_id: int,
    update_data: LLMConfigUpdate,
    current_user = Depends(require_llm_write),
    db: Session = Depends(get_db)
):
    """更新LLM配置"""
    try:
        service = LLMService(db)
        config = service.update_config(config_id, update_data)
        
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="配置不存在"
            )
        
        return LLMConfigInDB.model_validate(config)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新配置失败"
        )


@router.delete("/configs/{config_id}")
async def delete_llm_config(
    config_id: int,
    current_user = Depends(require_llm_delete),
    db: Session = Depends(get_db)
):
    """删除LLM配置"""
    try:
        service = LLMService(db)
        success = service.delete_config(config_id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="配置不存在"
            )
        
        return success_response(message="配置删除成功")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除配置失败"
        )


@router.put("/configs/{config_id}/set-default")
async def set_default_llm_config(
    config_id: int,
    current_user = Depends(require_llm_write),
    db: Session = Depends(get_db)
):
    """设置默认大模型配置（enabled=True，其余为 False）"""
    try:
        service = LLMService(db)
        config = service.set_default_config(config_id)
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="配置不存在"
            )
        return success_response(data=LLMConfigInDB.model_validate(config), message="已设为默认配置")
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"设置默认LLM配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="设置默认配置失败"
        )


# === 聊天请求 ===

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """聊天请求"""
    try:
        service = LLMService(db)
        
        # 添加用户信息到请求
        if not request.user_id:
            request.user_id = str(current_user.id)
        
        response = await service.chat(request)
        return response
    except Exception as e:
        api_logger.error(f"聊天请求失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """流式聊天请求"""
    try:
        service = LLMService(db)
        
        # 添加用户信息到请求
        if not request.user_id:
            request.user_id = str(current_user.id)
        
        async def generate_stream():
            try:
                async for chunk in service.chat_stream(request):
                    # 转换为Server-Sent Events格式
                    chunk_json = chunk.model_dump_json()
                    yield f"data: {chunk_json}\n\n"
                
                # 发送结束标志
                yield "data: [DONE]\n\n"
                
            except Exception as e:
                error_chunk = {
                    "error": str(e),
                    "finished": True
                }
                yield f"data: {json.dumps(error_chunk)}\n\n"
        
        return StreamingResponse(
            generate_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Headers": "*",
                "Access-Control-Allow-Methods": "*"
            }
        )
    except Exception as e:
        api_logger.error(f"流式聊天请求失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.post("/chat/batch", response_model=BatchChatResponse)
async def batch_chat(
    batch_request: BatchChatRequest,
    current_user = Depends(require_llm_write),  # 批量请求需要写权限
    db: Session = Depends(get_db)
):
    """批量聊天请求"""
    try:
        service = LLMService(db)
        
        # 添加用户信息到所有请求
        for request in batch_request.requests:
            if not request.user_id:
                request.user_id = str(current_user.id)
        
        response = await service.batch_chat(batch_request)
        return response
    except Exception as e:
        api_logger.error(f"批量聊天请求失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


# === 健康检查 ===

@router.get("/health", response_model=List[LLMHealthCheck])
async def health_check_all(
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """检查所有模型健康状态"""
    try:
        service = LLMService(db)
        results = await service.health_check_all()
        return results
    except Exception as e:
        api_logger.error(f"健康检查失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="健康检查失败"
        )


@router.get("/health/{config_id}", response_model=LLMHealthCheck)
async def health_check_config(
    config_id: int,
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """检查指定配置的健康状态"""
    try:
        service = LLMService(db)
        result = await service.health_check_config(config_id)
        
        if not result:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="配置不存在"
            )
        
        return result
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"健康检查失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="健康检查失败"
        )


# === 模型测试 ===

@router.post("/test", response_model=ModelTestResult)
async def test_model(
    test_request: ModelTestRequest,
    current_user = Depends(require_llm_write),
    db: Session = Depends(get_db)
):
    """测试模型"""
    try:
        service = LLMService(db)
        result = await service.test_model(test_request)
        return result
    except Exception as e:
        api_logger.error(f"模型测试失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="模型测试失败"
        )


# === 统计分析 ===

@router.get("/stats", response_model=LLMStats)
async def get_llm_stats(
    days: int = Query(30, ge=1, le=365, description="统计天数"),
    current_user = Depends(require_llm_read),
    db: Session = Depends(get_db)
):
    """获取LLM统计信息"""
    try:
        from datetime import datetime, timedelta
        
        service = LLMService(db)
        end_date = datetime.utcnow()
        start_date = end_date - timedelta(days=days)
        
        stats = service.get_stats(start_date=start_date, end_date=end_date)
        return stats
    except Exception as e:
        api_logger.error(f"获取LLM统计失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取统计信息失败"
        )


# === 提示词模板 ===

@router.get("/templates", response_model=List[PromptTemplate])
async def get_prompt_templates(
    category: Optional[str] = Query(None, description="模板分类"),
    is_active: bool = Query(True, description="是否激活"),
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """获取提示词模板列表"""
    try:
        service = LLMService(db)
        templates = service.get_templates(category=category, is_active=is_active)
        return [PromptTemplate.model_validate(t) for t in templates]
    except Exception as e:
        api_logger.error(f"获取提示词模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取模板列表失败"
        )


@router.get("/templates/{template_id}", response_model=PromptTemplate)
async def get_prompt_template(
    template_id: int,
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """获取提示词模板详情"""
    try:
        service = LLMService(db)
        template = service.get_template(template_id)
        
        if not template:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="模板不存在"
            )
        
        return PromptTemplate.model_validate(template)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取提示词模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取模板失败"
        )


@router.post("/templates", response_model=PromptTemplate)
async def create_prompt_template(
    template_data: PromptTemplate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """创建提示词模板"""
    try:
        service = LLMService(db)
        payload = template_data.model_copy(
            update={"created_by": current_user.username}
        )
        template = service.create_template(payload)
        return PromptTemplate.model_validate(template)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"创建提示词模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建模板失败"
        )


@router.put("/templates/{template_id}", response_model=PromptTemplate)
async def update_prompt_template(
    template_id: int,
    template_data: PromptTemplateUpdate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """更新提示词模板"""
    try:
        service = LLMService(db)
        template = service.update_template(template_id, template_data)
        return PromptTemplate.model_validate(template)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        api_logger.error(f"更新提示词模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新模板失败",
        )


@router.post("/templates/{template_id}/apply", response_model=ChatMessage)
async def apply_prompt_template(
    template_id: int,
    apply_request: PromptTemplateApply,
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """应用提示词模板"""
    try:
        # 设置模板ID
        apply_request.template_id = template_id
        
        service = LLMService(db)
        message = service.apply_template(apply_request)
        return message
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"应用提示词模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="应用模板失败"
        )


# === 工具函数 ===

@router.get("/providers")
async def get_supported_providers(
    current_user = Depends(get_current_user)
):
    """获取支持的服务商列表"""
    try:
        from utils.llm_client import LLMClientFactory
        providers = LLMClientFactory.get_supported_providers()
        return success_response(
            data=[{"value": p.value, "label": p.value.title()} for p in providers],
            message="获取服务商列表成功"
        )
    except Exception as e:
        api_logger.error(f"获取服务商列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取服务商列表失败"
        )


@router.get("/models")
async def get_available_models(
    provider: Optional[str] = Query(None, description="过滤指定服务商"),
    current_user = Depends(get_current_user)
):
    """获取可用模型列表"""
    try:
        from utils.llm_client import LLMClientFactory
        
        supported_providers = LLMClientFactory.get_supported_providers()
        
        # 预定义的模型列表
        models_by_provider = {
            "openai": [
                {"name": "gpt-4", "description": "GPT-4 模型", "max_tokens": 8192},
                {"name": "gpt-4-turbo", "description": "GPT-4 Turbo 模型", "max_tokens": 128000},
                {"name": "gpt-3.5-turbo", "description": "GPT-3.5 Turbo 模型", "max_tokens": 4096},
                {"name": "gpt-3.5-turbo-16k", "description": "GPT-3.5 Turbo 16K 模型", "max_tokens": 16384}
            ],
            "kimi": [
                {"name": "kimi-k2.5", "description": "Kimi K2.5", "max_tokens": 131072},
                {"name": "kimi-k2-0905-preview", "description": "Kimi K2 0905 Preview", "max_tokens": 131072},
                {"name": "kimi-k2-0711-preview", "description": "Kimi K2 0711 Preview", "max_tokens": 131072},
                {"name": "kimi-k2-turbo-preview", "description": "Kimi K2 Turbo Preview", "max_tokens": 131072},
                {"name": "kimi-k2-thinking-turbo", "description": "Kimi K2 Thinking Turbo", "max_tokens": 131072},
                {"name": "kimi-k2-thinking", "description": "Kimi K2 Thinking", "max_tokens": 131072},
                {"name": "moonshot-v1-8k", "description": "Moonshot v1 8K", "max_tokens": 8192},
                {"name": "moonshot-v1-32k", "description": "Moonshot v1 32K", "max_tokens": 32768},
                {"name": "moonshot-v1-128k", "description": "Moonshot v1 128K", "max_tokens": 131072},
                {"name": "moonshot-v1-auto", "description": "Moonshot v1 Auto", "max_tokens": 131072},
                {"name": "moonshot-v1-8k-vision-preview", "description": "Moonshot v1 8K Vision Preview", "max_tokens": 8192},
                {"name": "moonshot-v1-32k-vision-preview", "description": "Moonshot v1 32K Vision Preview", "max_tokens": 32768},
                {"name": "moonshot-v1-128k-vision-preview", "description": "Moonshot v1 128K Vision Preview", "max_tokens": 131072},
            ],
            "deepseek": [
                {"name": "deepseek-v4-pro", "description": "DeepSeek V4 Pro（性能更强）", "max_tokens": 131072},
                {"name": "deepseek-v4-flash", "description": "DeepSeek V4 Flash（更快捷高效）", "max_tokens": 131072},
                {"name": "deepseek-chat", "description": "DeepSeek Chat 模型", "max_tokens": 32768},
                {"name": "deepseek-coder", "description": "DeepSeek Coder 模型", "max_tokens": 16384}
            ],
            "qwen": [
                {"name": "qwen-turbo", "description": "通义千问 Turbo（文本）", "max_tokens": 8192},
                {"name": "qwen-plus", "description": "通义千问 Plus（文本）", "max_tokens": 32768},
                {"name": "qwen-max", "description": "通义千问 Max（文本）", "max_tokens": 32768},
                {"name": "qwen-long", "description": "通义千问 Long 长文本", "max_tokens": 131072},
                {"name": "qwen-flash", "description": "通义千问 Flash（文本，低成本）", "max_tokens": 65536},
                {"name": "qwen3.6-plus", "description": "Qwen3.6 Plus（文本/多模态路由）", "max_tokens": 65536},
                {"name": "qwen3.6-max-preview", "description": "Qwen3.6 Max Preview", "max_tokens": 65536},
                {"name": "qwen3.6-plus-2026-04-02", "description": "Qwen3.6 Plus 指定版本", "max_tokens": 65536},
                {"name": "qwen3.5-plus", "description": "Qwen3.5 Plus（文本/多模态路由）", "max_tokens": 65536},
                {"name": "qwen3.5-plus-2026-02-15", "description": "Qwen3.5 Plus 指定版本", "max_tokens": 65536},
                {"name": "qwen3.5-flash", "description": "Qwen3.5 Flash", "max_tokens": 65536},
                {"name": "qwen3.5-flash-2026-02-23", "description": "Qwen3.5 Flash 指定版本", "max_tokens": 65536},
                {"name": "qwen3-max", "description": "Qwen3 Max", "max_tokens": 65536},
                {"name": "qwen3-max-preview", "description": "Qwen3 Max Preview", "max_tokens": 65536},
                {"name": "qwen3-max-2026-01-23", "description": "Qwen3 Max 指定版本", "max_tokens": 65536},
                {"name": "qwen3-max-2025-09-23", "description": "Qwen3 Max 指定版本", "max_tokens": 65536},
                {"name": "qwen3-vl-plus", "description": "Qwen3 VL Plus（仅多模态端点）", "max_tokens": 65536},
                {"name": "qwen3-vl-flash", "description": "Qwen3 VL Flash（仅多模态端点）", "max_tokens": 65536},
                {"name": "qwen3-vl-235b-a22b-thinking", "description": "Qwen3 VL 235B Thinking", "max_tokens": 65536},
                {"name": "qwen3-vl-235b-a22b-instruct", "description": "Qwen3 VL 235B Instruct", "max_tokens": 65536},
                {"name": "qwen-vl-max", "description": "通义千问 VL Max（仅多模态端点）", "max_tokens": 32768},
                {"name": "qwen-vl-max-latest", "description": "通义千问 VL Max Latest", "max_tokens": 32768},
                {"name": "qwen-vl-plus", "description": "通义千问 VL Plus（仅多模态端点）", "max_tokens": 32768},
                {"name": "qwen-vl-plus-latest", "description": "通义千问 VL Plus Latest", "max_tokens": 32768},
                {"name": "qwen-vl-plus-2025-08-15", "description": "通义千问 VL Plus 版本", "max_tokens": 32768},
                {"name": "qwen-vl-plus-2025-07-10", "description": "通义千问 VL Plus 版本", "max_tokens": 32768},
                {"name": "qwen2.5-vl-3b-instruct", "description": "Qwen2.5 VL 3B 开源同款（多模态）", "max_tokens": 32768},
                {"name": "qwen2.5-vl-7b-instruct", "description": "Qwen2.5 VL 7B Instruct", "max_tokens": 32768},
                {"name": "qwen2.5-vl-32b-instruct", "description": "Qwen2.5 VL 32B Instruct", "max_tokens": 32768},
                {"name": "qwen2.5-vl-72b-instruct", "description": "Qwen2.5 VL 72B Instruct", "max_tokens": 32768},
                {"name": "qvq-72b-preview", "description": "QVQ 视觉推理 Preview", "max_tokens": 32768},
                {"name": "qwq-32b-preview", "description": "QwQ 推理 Preview", "max_tokens": 32768},
                {"name": "qwen-doc-turbo", "description": "Qwen Doc（文档/PPT 等，见百炼说明）", "max_tokens": 32768},
                {"name": "qwen-coder-plus", "description": "通义千问 Coder Plus", "max_tokens": 32768},
                {"name": "qwen-coder-plus-2025-09-23", "description": "Qwen Coder 指定版本", "max_tokens": 32768},
                {"name": "qwen-audio-turbo", "description": "通义千问 Audio Turbo（多模态语音）", "max_tokens": 8192},
            ],
            "zhipu": [
                {"name": "glm-4", "description": "智谱 GLM-4 模型", "max_tokens": 8192},
                {"name": "glm-3-turbo", "description": "智谱 GLM-3-Turbo 模型", "max_tokens": 4096}
            ],
            "baichuan": [
                {"name": "Baichuan2-Turbo", "description": "百川 Baichuan2-Turbo 模型", "max_tokens": 4096},
                {"name": "Baichuan2-Turbo-192k", "description": "百川 Baichuan2-Turbo-192k 模型", "max_tokens": 196608}
            ],
            "bailian": [
                {"name": "bailian-app", "description": "阿里云百炼应用（使用应用ID）", "max_tokens": 32768}
            ]
        }
        
        if provider:
            # 过滤指定服务商
            if provider in models_by_provider:
                return success_response(
                    data={
                        "provider": provider,
                        "models": models_by_provider[provider]
                    }
                )
            else:
                return error_response("不支持的服务商")
        else:
            # 返回所有服务商的模型
            all_models = {}
            for prov in supported_providers:
                if prov.value in models_by_provider:
                    all_models[prov.value] = models_by_provider[prov.value]
            
            return success_response(data=all_models)
            
    except Exception as e:
        api_logger.error(f"获取可用模型列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取模型列表失败"
        )


@router.post("/clients/refresh")
async def refresh_llm_clients(
    current_user = Depends(require_llm_write),
    db: Session = Depends(get_db)
):
    """刷新LLM客户端"""
    try:
        service = LLMService(db)
        service.refresh_clients()
        
        # 获取刷新后的客户端信息
        all_clients = service.client_manager.get_all_clients()
        client_info = []
        
        for config_id, client in all_clients.items():
            client_info.append({
                "config_id": config_id,
                "provider": client.provider.value,
                "model": client.model,
                "status": "active"
            })
        
        return success_response(
            message="LLM客户端刷新成功",
            data={
                "total_clients": len(client_info),
                "clients": client_info
            }
        )
        
    except Exception as e:
        api_logger.error(f"刷新LLM客户端失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="刷新客户端失败"
        )


@router.post("/quick-chat")
async def quick_chat(
    message: str = Query(..., description="聊天消息"),
    provider: Optional[str] = Query(None, description="指定服务商"),
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """快速聊天（简化接口）"""
    try:
        service = LLMService(db)
        
        # 构建聊天请求
        chat_request = ChatRequest(
            messages=[ChatMessage(role=MessageRole.USER, content=message)],
            provider=LLMProvider(provider) if provider else None,
            user_id=str(current_user.id)
        )
        
        response = await service.chat(chat_request)
        
        return success_response(
            data={
                "message": response.content,
                "model": response.model_used,
                "provider": response.provider_used.value,
                "response_time": response.response_time,
                "usage": response.usage.model_dump() if response.usage else None
            },
            message="聊天成功"
        )
    except Exception as e:
        api_logger.error(f"快速聊天失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )