"""
大模型业务服务

处理LLM配置管理、聊天请求、fallback机制等业务逻辑
"""
import asyncio
import json
import random
import threading
import uuid
from typing import List, Optional, Dict, Any, Union, AsyncGenerator
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, and_, or_

from models.llm_config import LLMConfig, LLMLog, PromptTemplate, LLMUsageStats, LLMRateLimit
from schemas.llm import (
    LLMProvider, LLMStatus, MessageRole, ChatMessage, ChatRequest, ChatResponse,
    ChatStreamChunk, BatchChatRequest, BatchChatResponse, BatchChatResult,
    LLMConfigCreate, LLMConfigUpdate, LLMConfigInDB, LLMConfigSearch, LLMConfigSearchResponse,
    ModelTestRequest, ModelTestResult, LLMHealthCheck, LLMStats, LLMError,
    PromptTemplate as PromptTemplateSchema,
    PromptTemplateUpdate,
    PromptTemplateApply,
    prompt_template_content,
)
from utils.llm_timeout import recommended_timeout
from utils.llm_client import (
    LLMClientManager, LLMClientFactory, LLMConfig as ClientConfig,
    RateLimitError, LLMClientError, llm_client_manager
)
from config.logging import api_logger
from database.base import SessionLocal


class LLMService:
    """大模型服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.client_manager = llm_client_manager
        # 初始化客户端
        self._initialize_clients()
    
    def _initialize_clients(self):
        """初始化LLM客户端"""
        try:
            api_logger.info("[_initialize_clients] 开始初始化LLM客户端...")
            
            # 获取所有启用的配置
            configs = self.db.query(LLMConfig).filter(
                LLMConfig.enabled == True
            ).order_by(desc(LLMConfig.priority), desc(LLMConfig.id)).all()
            
            api_logger.info(f"[_initialize_clients] 找到 {len(configs)} 个启用的LLM配置")
            
            for config in configs:
                try:
                    # 检查客户端是否已存在
                    existing_client = self.client_manager.get_client(config.id)
                    if existing_client:
                        api_logger.debug(f"[_initialize_clients] 客户端已存在 - 配置ID: {config.id}, 名称: {config.name}")
                        continue
                    
                    # 创建客户端
                    client_config = self._build_client_config(config)
                    client = self.client_manager.add_client(config.id, client_config)
                    
                    api_logger.info(f"[_initialize_clients] 成功初始化客户端 - 配置ID: {config.id}, 名称: {config.name}, 提供商: {config.provider}, 模型: {config.model}")
                    
                except Exception as e:
                    api_logger.error(f"[_initialize_clients] 初始化客户端失败 - 配置ID: {config.id}, 名称: {config.name}, 错误: {e}")
                    continue
            
            total_clients = len(self.client_manager.get_all_clients())
            api_logger.info(f"[_initialize_clients] LLM客户端初始化完成，总共 {total_clients} 个客户端")
            
        except Exception as e:
            api_logger.error(f"[_initialize_clients] LLM客户端初始化失败: {e}")
    
    def initialize_clients(self):
        """手动初始化LLM客户端（公共方法）"""
        self._initialize_clients()
    
    def refresh_clients(self):
        """刷新LLM客户端"""
        try:
            api_logger.info("[refresh_clients] 开始刷新LLM客户端...")
            
            # 清除所有现有客户端
            self.client_manager._clients.clear()
            api_logger.info("[refresh_clients] 已清除所有现有客户端")
            
            # 重新初始化
            self._initialize_clients()
            
            api_logger.info("[refresh_clients] LLM客户端刷新完成")
            
        except Exception as e:
            api_logger.error(f"[refresh_clients] 刷新LLM客户端失败: {e}")
    
    # === 配置管理 ===
    
    def create_config(self, config_data: LLMConfigCreate) -> LLMConfig:
        """创建LLM配置"""
        try:
            # 检查名称是否重复
            existing = self.db.query(LLMConfig).filter(LLMConfig.name == config_data.name).first()
            if existing:
                raise ValueError(f"配置名称已存在: {config_data.name}")
            
            # 创建配置（慢模型自动使用更长超时）
            payload = config_data.model_dump()
            payload["timeout"] = recommended_timeout(
                config_data.provider.value,
                config_data.model,
                payload.get("timeout"),
            )
            config = LLMConfig(**payload)
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
            
            # 创建客户端
            client_config = self._build_client_config(config)
            self.client_manager.add_client(config.id, client_config)
            
            api_logger.info(f"创建LLM配置: {config.name} (ID: {config.id})")
            return config
            
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"创建LLM配置失败: {e}")
            raise
    
    def get_config(self, config_id: int) -> Optional[LLMConfig]:
        """获取LLM配置"""
        return self.db.query(LLMConfig).filter(LLMConfig.id == config_id).first()
    
    def get_configs(self, skip: int = 0, limit: int = 20, enabled_only: bool = False) -> tuple[List[LLMConfig], int]:
        """获取LLM配置列表"""
        query = self.db.query(LLMConfig)
        
        if enabled_only:
            query = query.filter(LLMConfig.enabled == True)
        
        total = query.count()
        configs = query.order_by(desc(LLMConfig.priority), desc(LLMConfig.id)).offset(skip).limit(limit).all()
        
        return configs, total
    
    def update_config(self, config_id: int, update_data: LLMConfigUpdate) -> Optional[LLMConfig]:
        """更新LLM配置"""
        try:
            config = self.get_config(config_id)
            if not config:
                return None
            
            # 更新字段
            update_dict = update_data.model_dump(exclude_unset=True)
            for field, value in update_dict.items():
                setattr(config, field, value)
            
            config.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(config)
            
            # 更新客户端
            self.client_manager.remove_client(config_id)
            if config.enabled:
                client_config = self._build_client_config(config)
                self.client_manager.add_client(config.id, client_config)
            
            api_logger.info(f"更新LLM配置: {config.name} (ID: {config.id})")
            return config
            
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"更新LLM配置失败: {e}")
            raise
    
    def delete_config(self, config_id: int) -> bool:
        """删除LLM配置"""
        try:
            config = self.get_config(config_id)
            if not config:
                return False
            
            # 移除客户端
            self.client_manager.remove_client(config_id)
            
            # 删除配置
            self.db.delete(config)
            self.db.commit()
            
            api_logger.info(f"删除LLM配置: {config.name} (ID: {config.id})")
            return True
            
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"删除LLM配置失败: {e}")
            raise
    
    def set_default_config(self, config_id: int) -> Optional[LLMConfig]:
        """将指定配置设为默认（enabled=True），其余全部设为 enabled=False"""
        try:
            config = self.get_config(config_id)
            if not config:
                return None
            # 将所有配置的 enabled 设为 False
            self.db.query(LLMConfig).update({LLMConfig.enabled: False})
            # 将指定配置设为 True
            config.enabled = True
            self.db.commit()
            self.db.refresh(config)
            # 刷新客户端：默认配置需在 client_manager 中可用
            self.refresh_clients()
            api_logger.info(f"已设置默认LLM配置: {config.name} (ID: {config.id})")
            return config
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"设置默认LLM配置失败: {e}")
            raise
    
    def search_configs(self, search_request: LLMConfigSearch) -> LLMConfigSearchResponse:
        """搜索LLM配置"""
        query = self.db.query(LLMConfig)
        
        # 关键词搜索
        if search_request.query:
            query = query.filter(
                or_(
                    LLMConfig.name.contains(search_request.query),
                    LLMConfig.description.contains(search_request.query),
                    LLMConfig.model.contains(search_request.query)
                )
            )
        
        # 过滤条件
        if search_request.provider:
            query = query.filter(LLMConfig.provider == search_request.provider.value)
        
        if search_request.status:
            query = query.filter(LLMConfig.status == search_request.status.value)
        
        if search_request.enabled is not None:
            query = query.filter(LLMConfig.enabled == search_request.enabled)
        
        if search_request.tags:
            for tag in search_request.tags:
                query = query.filter(LLMConfig.tags.contains([tag]))
        
        # 排序
        if search_request.sort_by == "priority":
            order_field = LLMConfig.priority
        elif search_request.sort_by == "name":
            order_field = LLMConfig.name
        elif search_request.sort_by == "created_at":
            order_field = LLMConfig.created_at
        elif search_request.sort_by == "last_used":
            order_field = LLMConfig.last_used
        else:
            order_field = LLMConfig.id
        
        if search_request.sort_order == "desc":
            query = query.order_by(desc(order_field))
        else:
            query = query.order_by(order_field)
        
        # 分页
        total = query.count()
        configs = query.offset(search_request.skip).limit(search_request.limit).all()
        
        return LLMConfigSearchResponse(
            configs=[LLMConfigInDB.model_validate(config) for config in configs],
            total=total,
            page=search_request.skip // search_request.limit + 1,
            size=search_request.limit,
            pages=(total + search_request.limit - 1) // search_request.limit
        )
    
    def _build_client_config(self, config: LLMConfig) -> ClientConfig:
        """构建客户端配置"""
        return ClientConfig(
            name=config.name,
            provider=LLMProvider(config.provider),
            model=config.model,
            api_key=config.api_key,
            api_base=config.api_base,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
            top_p=config.top_p,
            frequency_penalty=config.frequency_penalty,
            presence_penalty=config.presence_penalty,
            timeout=config.timeout,
            max_retries=config.max_retries,
            retry_delay=config.retry_delay,
            rate_limit_rpm=config.rate_limit_rpm,
            rate_limit_tpm=config.rate_limit_tpm
        )
    
    # === 聊天请求 ===
    
    async def chat(self, request: ChatRequest) -> ChatResponse:
        """聊天请求"""
        request_id = str(uuid.uuid4())
        start_time = datetime.utcnow()
        
        api_logger.info(f"[chat] 开始处理聊天请求 - 请求ID: {request_id}")
        api_logger.debug(f"[chat] 请求参数 - model_id: {request.model_id}, provider: {request.provider}, max_tokens: {request.max_tokens}")
        api_logger.debug(f"[chat] 消息数量: {len(request.messages)}")
        
        try:
            # 选择模型
            api_logger.debug(f"[chat] 开始选择模型...")
            client, config = await self._select_model(request)
            if not client:
                api_logger.error(f"[chat] 没有可用的模型配置")
                raise LLMClientError("没有可用的模型配置")
            
            api_logger.info(f"[chat] 选择模型成功 - 名称: {config.name}, 提供商: {config.provider}, 模型: {config.model}")
            
            # 发送请求
            api_logger.debug(f"[chat] 开始发送请求到LLM客户端...")
            response = await client.chat(request)
            api_logger.info(f"[chat] LLM客户端响应成功 - 响应时间: {response.response_time:.2f}s")
            
            # 更新配置统计
            api_logger.debug(f"[chat] 开始更新配置统计...")
            await self._update_config_stats(config.id, True, response.response_time, 
                                          response.usage.total_tokens if response.usage else 0)
            
            # 记录日志
            api_logger.debug(f"[chat] 开始记录请求日志...")
            await self._log_request(request_id, config.id, request, response, True)
            
            api_logger.info(f"[chat] 聊天请求处理完成 - 总耗时: {(datetime.utcnow() - start_time).total_seconds():.2f}s")
            return response
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"[chat] 聊天请求失败: {error_msg}", exc_info=True)
            
            # 如果指定了模型但失败，尝试fallback
            if not request.model_id and not request.provider:
                api_logger.info(f"[chat] 开始尝试fallback...")
                try:
                    response = await self._fallback_chat(request, exclude_configs=[config.id] if 'config' in locals() else [])
                    if response:
                        api_logger.info(f"[chat] Fallback成功")
                        return response
                except Exception as fallback_error:
                    api_logger.error(f"[chat] Fallback失败: {fallback_error}")
            
            # 记录失败日志
            if 'config' in locals():
                api_logger.debug(f"[chat] 记录失败统计和日志...")
                await self._update_config_stats(config.id, False, 0, 0)
                await self._log_request(request_id, config.id, request, None, False, error_msg)
            
            # 重新抛出原始错误
            raise LLMClientError(error_msg)

    def sync_chat_request(self, request: ChatRequest) -> ChatResponse:
        """同步执行 chat（在已有事件循环时自动切换到独立线程）。"""

        def _run_in_new_loop() -> ChatResponse:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(self.chat(request))
            finally:
                try:
                    loop.stop()
                    pending = asyncio.all_tasks(loop)
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                except Exception as e:
                    api_logger.warning(f"[sync_chat_request] 清理事件循环时出现警告: {e}")
                finally:
                    if not loop.is_closed():
                        loop.close()
                asyncio.set_event_loop(None)

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return _run_in_new_loop()

        result: Dict[str, Optional[ChatResponse]] = {"value": None}
        error: Dict[str, Optional[Exception]] = {"value": None}

        def _worker():
            try:
                result["value"] = _run_in_new_loop()
            except Exception as e:
                error["value"] = e

        thread = threading.Thread(target=_worker, name="llm-sync-chat-request", daemon=True)
        thread.start()
        thread.join()

        if error["value"] is not None:
            raise error["value"]
        if result["value"] is None:
            raise RuntimeError("sync_chat_request failed without result")
        return result["value"]
    
    async def chat_stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk, None]:
        """流式聊天请求"""
        request_id = str(uuid.uuid4())
        
        try:
            # 选择模型
            client, config = await self._select_model(request)
            if not client:
                raise LLMClientError("没有可用的模型配置")
            
            api_logger.info(f"流式聊天使用模型: {config.name} ({config.provider}/{config.model})")
            
            # 流式请求
            total_tokens = 0
            async for chunk in client.chat_stream(request):
                yield chunk
                
                # 记录最后一块的Token使用
                if chunk.finished and chunk.usage:
                    total_tokens = chunk.usage.total_tokens
            
            # 更新配置统计
            await self._update_config_stats(config.id, True, 0, total_tokens)
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"流式聊天请求失败: {error_msg}")
            
            if 'config' in locals():
                await self._update_config_stats(config.id, False, 0, 0)
            
            raise LLMClientError(error_msg)
    
    async def batch_chat(self, batch_request: BatchChatRequest) -> BatchChatResponse:
        """批量聊天请求"""
        start_time = datetime.utcnow()
        results = []
        
        # 限制并发数
        semaphore = asyncio.Semaphore(batch_request.parallel_limit)
        
        async def process_request(index: int, request: ChatRequest) -> BatchChatResult:
            async with semaphore:
                try:
                    response = await self.chat(request)
                    return BatchChatResult(
                        index=index,
                        success=True,
                        response=response
                    )
                except Exception as e:
                    error_msg = str(e)
                    error_code = getattr(e, 'error_code', None)
                    
                    return BatchChatResult(
                        index=index,
                        success=False,
                        error=error_msg,
                        error_code=error_code
                    )
        
        # 并发处理
        tasks = [
            process_request(i, request) 
            for i, request in enumerate(batch_request.requests)
        ]
        
        if batch_request.fail_fast:
            # 快速失败模式
            for task in asyncio.as_completed(tasks):
                result = await task
                results.append(result)
                if not result.success:
                    # 取消剩余任务
                    for remaining_task in tasks:
                        if not remaining_task.done():
                            remaining_task.cancel()
                    break
        else:
            # 等待所有任务完成
            results = await asyncio.gather(*tasks, return_exceptions=False)
        
        # 按索引排序
        results.sort(key=lambda x: x.index)
        
        # 统计结果
        successful = sum(1 for r in results if r.success)
        failed = len(results) - successful
        total_time = (datetime.utcnow() - start_time).total_seconds()
        
        return BatchChatResponse(
            total=len(batch_request.requests),
            successful=successful,
            failed=failed,
            results=results,
            total_time=total_time
        )
    
    async def _select_model(self, request: ChatRequest) -> tuple[Optional[Any], Optional[LLMConfig]]:
        """选择模型"""
        api_logger.debug(f"[_select_model] 开始选择模型 - model_id: {request.model_id}, provider: {request.provider}")
        
        # 如果指定了模型ID：按 id 使用该配置，不检查 enabled（选中即用）
        if request.model_id:
            api_logger.debug(f"[_select_model] 尝试使用指定的模型ID: {request.model_id}")
            config = self.get_config(request.model_id)
            if config:
                client = self.client_manager.get_client(config.id)
                if not client:
                    # 客户端可能未初始化（如非默认配置），按需创建
                    try:
                        client_config = self._build_client_config(config)
                        client = self.client_manager.add_client(config.id, client_config)
                    except Exception as e:
                        api_logger.warning(f"[_select_model] 为配置 {config.id} 创建客户端失败: {e}")
                if client:
                    api_logger.info(f"[_select_model] 成功选择指定模型 - ID: {config.id}, 名称: {config.name}")
                    return client, config
                else:
                    api_logger.warning(f"[_select_model] 指定模型ID {request.model_id} 的客户端不可用")
            else:
                api_logger.warning(f"[_select_model] 指定模型ID {request.model_id} 不存在")
        
        # 如果指定了服务商
        if request.provider:
            api_logger.debug(f"[_select_model] 尝试使用指定的服务商: {request.provider.value}")
            configs = self.db.query(LLMConfig).filter(
                LLMConfig.provider == request.provider.value,
                LLMConfig.enabled == True,
                LLMConfig.status == LLMStatus.ACTIVE.value
            ).order_by(desc(LLMConfig.priority)).all()
            
            api_logger.debug(f"[_select_model] 找到 {len(configs)} 个指定服务商的配置")
            for config in configs:
                client = self.client_manager.get_client(config.id)
                if client:
                    api_logger.info(f"[_select_model] 成功选择服务商模型 - ID: {config.id}, 名称: {config.name}, 提供商: {config.provider}")
                    return client, config
                else:
                    api_logger.debug(f"[_select_model] 配置 {config.id} 的客户端不可用，尝试下一个")
        
        # 选择最高优先级的可用模型
        api_logger.debug(f"[_select_model] 尝试选择最高优先级的可用模型")
        configs = self.db.query(LLMConfig).filter(
            LLMConfig.enabled == True,
            LLMConfig.status == LLMStatus.ACTIVE.value
        ).order_by(desc(LLMConfig.priority)).all()
        
        api_logger.debug(f"[_select_model] 找到 {len(configs)} 个启用的配置")
        for config in configs:
            client = self.client_manager.get_client(config.id)
            if client:
                api_logger.info(f"[_select_model] 成功选择最高优先级模型 - ID: {config.id}, 名称: {config.name}, 优先级: {config.priority}")
                return client, config
            else:
                api_logger.debug(f"[_select_model] 配置 {config.id} 的客户端不可用，尝试下一个")
        
        api_logger.error(f"[_select_model] 没有找到可用的模型配置")
        return None, None
    
    async def _fallback_chat(self, request: ChatRequest, exclude_configs: List[int]) -> Optional[ChatResponse]:
        """Fallback聊天请求"""
        configs = self.db.query(LLMConfig).filter(
            LLMConfig.enabled == True,
            LLMConfig.status == LLMStatus.ACTIVE.value,
            ~LLMConfig.id.in_(exclude_configs)
        ).order_by(desc(LLMConfig.priority)).all()
        
        for config in configs:
            try:
                client = self.client_manager.get_client(config.id)
                if client:
                    api_logger.info(f"Fallback尝试模型: {config.name}")
                    response = await client.chat(request)
                    
                    # 更新统计
                    await self._update_config_stats(config.id, True, response.response_time,
                                                  response.usage.total_tokens if response.usage else 0)
                    
                    return response
                    
            except Exception as e:
                api_logger.warning(f"Fallback模型失败: {config.name}, 错误: {e}")
                await self._update_config_stats(config.id, False, 0, 0)
                continue
        
        return None
    
    async def _update_config_stats(self, config_id: int, success: bool, response_time: float, tokens: int):
        """更新配置统计"""
        api_logger.debug(f"[_update_config_stats] 开始更新配置统计 - config_id: {config_id}, success: {success}, response_time: {response_time:.2f}s, tokens: {tokens}")
        
        try:
            config = self.get_config(config_id)
            if not config:
                api_logger.warning(f"[_update_config_stats] 配置 {config_id} 不存在")
                return
            
            # 更新请求统计
            old_total = config.total_requests
            old_success = config.successful_requests
            old_failed = config.failed_requests
            old_tokens = config.total_tokens
            
            config.total_requests += 1
            if success:
                config.successful_requests += 1
                config.last_used = datetime.utcnow()
                config.status = LLMStatus.ACTIVE.value
                config.error_count = 0  # 重置错误计数
                api_logger.debug(f"[_update_config_stats] 成功请求统计更新 - 总请求: {old_total}->{config.total_requests}, 成功: {old_success}->{config.successful_requests}")
            else:
                config.failed_requests += 1
                config.error_count += 1
                api_logger.debug(f"[_update_config_stats] 失败请求统计更新 - 总请求: {old_total}->{config.total_requests}, 失败: {old_failed}->{config.failed_requests}, 错误计数: {config.error_count}")
                
                # 如果错误次数过多，标记为错误状态
                if config.error_count >= 5:
                    config.status = LLMStatus.ERROR.value
                    api_logger.warning(f"[_update_config_stats] 配置 {config_id} 错误次数过多，标记为错误状态")
            
            config.total_tokens += tokens
            api_logger.debug(f"[_update_config_stats] Token统计更新 - 总Token: {old_tokens}->{config.total_tokens}")
            
            self.db.commit()
            api_logger.debug(f"[_update_config_stats] 配置统计更新完成")
            
        except Exception as e:
            api_logger.error(f"[_update_config_stats] 更新配置统计失败: {e}", exc_info=True)
            self.db.rollback()
    
    async def _log_request(self, request_id: str, config_id: int, request: ChatRequest, 
                          response: Optional[ChatResponse], success: bool, error_msg: str = None):
        """记录请求日志"""
        api_logger.debug(f"[_log_request] 开始记录请求日志 - request_id: {request_id}, config_id: {config_id}, success: {success}")
        
        try:
            config = self.get_config(config_id)
            if not config:
                api_logger.warning(f"[_log_request] 配置 {config_id} 不存在，跳过日志记录")
                return
            
            api_logger.debug(f"[_log_request] 创建LLMLog记录...")
            log = LLMLog(
                request_id=request_id,
                config_id=config_id,
                provider=config.provider,
                model=config.model,
                messages=[msg.model_dump() for msg in request.messages],
                temperature=request.temperature or config.temperature,
                max_tokens=request.max_tokens or config.max_tokens,
                top_p=request.top_p or config.top_p,
                frequency_penalty=request.frequency_penalty or config.frequency_penalty,
                presence_penalty=request.presence_penalty or config.presence_penalty,
                user_id=request.user_id,
                session_id=request.session_id,
                context=request.context,
                success=success
            )
            
            if response:
                api_logger.debug(f"[_log_request] 添加响应信息到日志...")
                log.response_content = response.content
                log.response_time = response.response_time
                if response.usage:
                    log.prompt_tokens = response.usage.prompt_tokens
                    log.completion_tokens = response.usage.completion_tokens
                    log.total_tokens = response.usage.total_tokens
                    api_logger.debug(f"[_log_request] Token使用情况 - 提示: {log.prompt_tokens}, 完成: {log.completion_tokens}, 总计: {log.total_tokens}")
                log.confidence = response.confidence
                log.safety_score = response.safety_score
            
            if error_msg:
                api_logger.debug(f"[_log_request] 添加错误信息到日志: {error_msg}")
                log.error_message = error_msg
            
            self.db.add(log)
            self.db.commit()
            api_logger.debug(f"[_log_request] 请求日志记录完成")
            
        except Exception as e:
            api_logger.error(f"[_log_request] 记录请求日志失败: {e}", exc_info=True)
            self.db.rollback()
    
    # === 健康检查 ===
    
    async def health_check_all(self) -> List[LLMHealthCheck]:
        """检查所有模型健康状态"""
        configs = self.db.query(LLMConfig).filter(LLMConfig.enabled == True).all()
        results = []
        
        for config in configs:
            result = await self._health_check_config(config)
            results.append(result)
        
        return results
    
    async def health_check_config(self, config_id: int) -> Optional[LLMHealthCheck]:
        """检查指定配置的健康状态"""
        config = self.get_config(config_id)
        if not config:
            return None
        
        return await self._health_check_config(config)
    
    async def _health_check_config(self, config: LLMConfig) -> LLMHealthCheck:
        """执行健康检查"""
        check_time = datetime.utcnow()
        
        try:
            # 获取或创建客户端
            client = self.client_manager.get_client(config.id)
            if not client:
                client_config = self._build_client_config(config)
                client = self.client_manager.add_client(config.id, client_config)
            
            # 执行健康检查
            health_result = await client.health_check()
            
            is_healthy = health_result["healthy"]
            response_time = health_result.get("response_time", 0)
            error_message = health_result.get("error")
            
            # 计算成功率
            if config.total_requests > 0:
                success_rate = config.successful_requests / config.total_requests
            else:
                success_rate = 0.0
            
            # 更新配置状态
            if is_healthy:
                config.status = LLMStatus.ACTIVE.value
                config.last_used = check_time
            else:
                config.status = LLMStatus.ERROR.value
                config.last_error = error_message
            
            self.db.commit()
            
            return LLMHealthCheck(
                config_id=config.id,
                provider=LLMProvider(config.provider),
                model=config.model,
                status=LLMStatus(config.status),
                is_healthy=is_healthy,
                response_time=response_time,
                error_message=error_message,
                success_rate=success_rate,
                avg_response_time=0.0,  # TODO: 计算平均响应时间
                last_success=config.last_used,
                last_error=check_time if not is_healthy else None,
                check_time=check_time
            )
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"健康检查失败: {config.name}, 错误: {error_msg}")
            
            # 更新配置状态
            config.status = LLMStatus.ERROR.value
            config.last_error = error_msg
            self.db.commit()
            
            return LLMHealthCheck(
                config_id=config.id,
                provider=LLMProvider(config.provider),
                model=config.model,
                status=LLMStatus.ERROR,
                is_healthy=False,
                error_message=error_msg,
                success_rate=config.successful_requests / config.total_requests if config.total_requests > 0 else 0.0,
                avg_response_time=0.0,
                last_success=config.last_used,
                last_error=check_time,
                check_time=check_time
            )
    
    # === 模型测试 ===
    
    async def test_model(self, test_request: ModelTestRequest) -> ModelTestResult:
        """测试模型"""
        config = self.get_config(test_request.config_id)
        if not config:
            return ModelTestResult(
                config_id=test_request.config_id,
                success=False,
                error_message="配置不存在",
                error_type="not_found",
                test_message=test_request.test_message,
                test_time=datetime.utcnow()
            )
        
        try:
            # 构建测试请求
            messages = []
            if test_request.include_system_prompt:
                messages.append(ChatMessage(
                    role=MessageRole.SYSTEM,
                    content="你是一个友好的AI助手，请简洁地回答用户的问题。"
                ))
            
            messages.append(ChatMessage(
                role=MessageRole.USER,
                content=test_request.test_message
            ))
            
            chat_request = ChatRequest(
                messages=messages,
                model_id=test_request.config_id
            )
            
            # 发送测试请求
            start_time = datetime.utcnow()
            response = await asyncio.wait_for(
                self.chat(chat_request),
                timeout=test_request.test_timeout
            )
            
            return ModelTestResult(
                config_id=test_request.config_id,
                success=True,
                response_content=response.content,
                response_time=response.response_time,
                token_usage=response.usage,
                test_message=test_request.test_message,
                test_time=start_time,
                model_used=response.model_used
            )
            
        except asyncio.TimeoutError:
            return ModelTestResult(
                config_id=test_request.config_id,
                success=False,
                error_message="测试超时",
                error_type="timeout",
                test_message=test_request.test_message,
                test_time=datetime.utcnow()
            )
        except Exception as e:
            error_msg = str(e)
            error_type = type(e).__name__
            
            return ModelTestResult(
                config_id=test_request.config_id,
                success=False,
                error_message=error_msg,
                error_type=error_type,
                test_message=test_request.test_message,
                test_time=datetime.utcnow()
            )
    
    # === 统计分析 ===
    
    def get_stats(self, start_date: Optional[datetime] = None, end_date: Optional[datetime] = None) -> LLMStats:
        """获取统计信息"""
        if not start_date:
            start_date = datetime.utcnow() - timedelta(days=30)
        if not end_date:
            end_date = datetime.utcnow()
        
        # 基本统计
        total_configs = self.db.query(LLMConfig).count()
        active_configs = self.db.query(LLMConfig).filter(
            LLMConfig.enabled == True,
            LLMConfig.status == LLMStatus.ACTIVE.value
        ).count()
        
        # 请求统计
        log_query = self.db.query(LLMLog).filter(
            LLMLog.timestamp.between(start_date, end_date)
        )
        
        total_requests = log_query.count()
        successful_requests = log_query.filter(LLMLog.success == True).count()
        failed_requests = total_requests - successful_requests
        
        # Token统计
        token_stats = log_query.with_entities(
            func.sum(LLMLog.total_tokens).label('total_tokens'),
            func.sum(LLMLog.prompt_tokens).label('prompt_tokens'),
            func.sum(LLMLog.completion_tokens).label('completion_tokens')
        ).first()
        
        total_tokens = token_stats.total_tokens or 0
        prompt_tokens = token_stats.prompt_tokens or 0
        completion_tokens = token_stats.completion_tokens or 0
        
        # 性能统计
        response_time_stats = log_query.filter(
            LLMLog.success == True,
            LLMLog.response_time.isnot(None)
        ).with_entities(
            func.avg(LLMLog.response_time).label('avg_response_time')
        ).first()
        
        avg_response_time = float(response_time_stats.avg_response_time or 0)
        success_rate = successful_requests / total_requests if total_requests > 0 else 0
        
        # 按服务商统计
        provider_stats = {}
        providers = self.db.query(LLMLog.provider).distinct().all()
        
        for (provider,) in providers:
            provider_query = log_query.filter(LLMLog.provider == provider)
            provider_total = provider_query.count()
            provider_success = provider_query.filter(LLMLog.success == True).count()
            provider_tokens = provider_query.with_entities(
                func.sum(LLMLog.total_tokens)
            ).scalar() or 0
            
            provider_stats[provider] = {
                "total_requests": provider_total,
                "successful_requests": provider_success,
                "failed_requests": provider_total - provider_success,
                "success_rate": provider_success / provider_total if provider_total > 0 else 0,
                "total_tokens": provider_tokens
            }
        
        return LLMStats(
            total_configs=total_configs,
            active_configs=active_configs,
            total_requests=total_requests,
            successful_requests=successful_requests,
            failed_requests=failed_requests,
            total_tokens=total_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            avg_response_time=avg_response_time,
            success_rate=success_rate,
            provider_stats=provider_stats,
            start_time=start_date,
            end_time=end_date
        )
    
    # === 提示词模板 ===
    
    def create_template(self, template_data: PromptTemplateSchema) -> PromptTemplate:
        """创建提示词模板"""
        try:
            # 检查名称是否重复
            existing = self.db.query(PromptTemplate).filter(
                PromptTemplate.name == template_data.name
            ).first()
            if existing:
                raise ValueError(f"模板名称已存在: {template_data.name}")
            
            template = PromptTemplate(**template_data.model_dump(exclude={'id'}))
            self.db.add(template)
            self.db.commit()
            self.db.refresh(template)
            
            api_logger.info(f"创建提示词模板: {template.name}")
            return template
            
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"创建提示词模板失败: {e}")
            raise

    def update_template(
        self, template_id: int, data: PromptTemplateUpdate
    ) -> PromptTemplate:
        """更新提示词模板"""
        template = self.get_template(template_id)
        if not template:
            raise ValueError("模板不存在")

        try:
            update_data = data.model_dump(exclude_unset=True)
            if "name" in update_data and update_data["name"] != template.name:
                existing = self.db.query(PromptTemplate).filter(
                    PromptTemplate.name == update_data["name"],
                    PromptTemplate.id != template_id,
                ).first()
                if existing:
                    raise ValueError(f"模板名称已存在: {update_data['name']}")

            for field, value in update_data.items():
                setattr(template, field, value)

            self.db.commit()
            self.db.refresh(template)
            api_logger.info(f"更新提示词模板: {template.name}")
            return template
        except ValueError:
            self.db.rollback()
            raise
        except Exception as e:
            self.db.rollback()
            api_logger.error(f"更新提示词模板失败: {e}")
            raise
    
    def get_template(self, template_id: int) -> Optional[PromptTemplate]:
        """获取提示词模板"""
        return self.db.query(PromptTemplate).filter(PromptTemplate.id == template_id).first()
    
    def get_templates(self, category: Optional[str] = None, is_active: bool = True) -> List[PromptTemplate]:
        """获取提示词模板列表"""
        query = self.db.query(PromptTemplate)
        
        if is_active:
            query = query.filter(PromptTemplate.is_active == True)
        
        if category:
            query = query.filter(PromptTemplate.category == category)
        
        return query.order_by(desc(PromptTemplate.use_count)).all()
    
    def apply_template(self, apply_request: PromptTemplateApply) -> ChatMessage:
        """应用提示词模板"""
        template = self.get_template(apply_request.template_id)
        if not template:
            raise ValueError("模板不存在")
        
        try:
            # 替换变量
            user_prompt = template.user_prompt_template
            for var, value in apply_request.variables.items():
                user_prompt = user_prompt.replace(f"{{{var}}}", value)
            
            # 添加额外上下文
            if apply_request.additional_context:
                user_prompt += f"\n\n{apply_request.additional_context}"
            
            # 更新使用统计
            template.use_count += 1
            template.last_used = datetime.utcnow()
            self.db.commit()
            
            return ChatMessage(
                role=MessageRole.USER,
                content=user_prompt
            )
            
        except Exception as e:
            api_logger.error(f"应用提示词模板失败: {e}")
            raise

    async def generate_response(self, prompt: str, max_tokens: int = 1000) -> Dict[str, Any]:
        """同步生成回复（用于智能回复服务）"""
        api_logger.info(f"[generate_response] 开始同步生成回复 - max_tokens: {max_tokens}")
        api_logger.debug(f"[generate_response] 提示词长度: {len(prompt)} 字符")
        api_logger.debug(f"[generate_response] 提示词内容: {prompt[:200]}...")
        
        try:
            import asyncio
            
            # 构建聊天请求
            api_logger.debug(f"[generate_response] 开始构建ChatRequest...")
            chat_request = ChatRequest(
                messages=[ChatMessage(role=MessageRole.SYSTEM, content=prompt)],
                max_tokens=max_tokens
            )
            api_logger.debug(f"[generate_response] ChatRequest构建完成 - 消息数量: {len(chat_request.messages)}")
            
            # 从数据库获取第一个启用的LLM配置
            api_logger.debug(f"[generate_response] 开始查询启用的LLM配置...")
            config = self.db.query(LLMConfig).filter(
                LLMConfig.enabled == True
            ).order_by(desc(LLMConfig.priority), desc(LLMConfig.id)).first()
            
            if config:
                api_logger.info(f"[generate_response] 找到LLM配置 - ID: {config.id}, 名称: {config.name}, 提供商: {config.provider}, 模型: {config.model}")
                chat_request.model_id = config.id
            else:
                api_logger.error(f"[generate_response] 没有找到可用的LLM配置")
                return {
                    "success": False,
                    "error": "没有可用的LLM配置",
                    "content": None
                }
            
            # 检查是否已有事件循环在运行
            try:
                current_loop = asyncio.get_running_loop()
                api_logger.debug(f"[generate_response] 检测到已有事件循环在运行，使用asyncio.create_task...")
                
                # 如果已有事件循环，创建一个任务并等待完成
                task = asyncio.create_task(self.chat(chat_request))
                response = await task
                
            except RuntimeError:
                # 没有事件循环在运行，创建新的
                api_logger.debug(f"[generate_response] 没有事件循环在运行，创建新的事件循环...")
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                
                try:
                    response = loop.run_until_complete(self.chat(chat_request))
                finally:
                    # 改进事件循环关闭逻辑
                    try:
                        # 先停止事件循环
                        loop.stop()
                        # 等待所有任务完成
                        pending = asyncio.all_tasks(loop)
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    except Exception as e:
                        api_logger.warning(f"[generate_response] 清理事件循环时出现警告: {e}")
                    finally:
                        # 最后关闭事件循环
                        if not loop.is_closed():
                            loop.close()
            
            api_logger.info(f"[generate_response] 异步chat调用完成 - 响应时间: {response.response_time:.2f}s")
            
            result = {
                "success": True,
                "content": response.content,
                "model_used": response.model_used,
                "provider_used": response.provider_used,
                "response_time": response.response_time,
                "usage": response.usage.model_dump() if response.usage else None
            }
            
            api_logger.info(f"[generate_response] 回复生成成功 - 模型: {result['model_used']}, 提供商: {result['provider_used']}")
            api_logger.debug(f"[generate_response] 回复内容: {result['content'][:100]}...")
            if result['usage']:
                api_logger.debug(f"[generate_response] Token使用情况: {result['usage']}")
            
            return result
                
        except Exception as e:
            api_logger.error(f"[generate_response] 同步生成回复失败: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "content": None
            }

    async def generate_response_with_messages(
        self,
        system_message: str,
        user_message: str,
        config_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """使用system和user消息生成回复（用于智能回复服务）。
        config_id: 指定使用的配置 id；为 None 时使用默认配置（enabled==True）。
        """
        api_logger.info(f"[generate_response_with_messages] 开始生成回复")
        api_logger.debug(f"[generate_response_with_messages] System消息长度: {len(system_message)} 字符")
        api_logger.debug(f"[generate_response_with_messages] User消息长度: {len(user_message)} 字符")
        api_logger.debug(f"[generate_response_with_messages] System消息: {system_message[:100]}...")
        api_logger.debug(f"[generate_response_with_messages] User消息: {user_message[:200]}...")
        
        try:
            import asyncio
            
            # 构建聊天请求
            api_logger.debug(f"[generate_response_with_messages] 开始构建ChatRequest...")
            chat_request = ChatRequest(
                messages=[
                    ChatMessage(role=MessageRole.SYSTEM, content=system_message),
                    ChatMessage(role=MessageRole.USER, content=user_message)
                ]
            )
            api_logger.debug(f"[generate_response_with_messages] ChatRequest构建完成 - 消息数量: {len(chat_request.messages)}")
            
            # 确定使用的配置：有 config_id 则按 id 用（不校验 enabled），否则用默认（enabled==True）
            db = SessionLocal()
            try:
                if config_id is not None:
                    config = db.query(LLMConfig).filter(LLMConfig.id == config_id).first()
                    if not config:
                        api_logger.error(f"[generate_response_with_messages] 指定配置不存在: {config_id}")
                        return {
                            "success": False,
                            "error": "所选大模型配置不存在",
                            "content": None
                        }
                    api_logger.info(f"[generate_response_with_messages] 使用指定配置 - ID: {config.id}, 名称: {config.name}")
                else:
                    config = db.query(LLMConfig).filter(
                        LLMConfig.enabled == True
                    ).order_by(desc(LLMConfig.priority), desc(LLMConfig.id)).first()
                    if not config:
                        api_logger.error(f"[generate_response_with_messages] 没有找到默认LLM配置（enabled=True）")
                        return {
                            "success": False,
                            "error": "没有可用的LLM配置",
                            "content": None
                        }
                    api_logger.info(f"[generate_response_with_messages] 使用默认配置 - ID: {config.id}, 名称: {config.name}")
                chat_request.model_id = config.id
            finally:
                db.close()
            
            # 检查是否已有事件循环在运行
            try:
                current_loop = asyncio.get_running_loop()
                api_logger.debug(f"[generate_response_with_messages] 检测到已有事件循环在运行，使用asyncio.create_task...")
                
                # 如果已有事件循环，创建一个任务并等待完成
                task = asyncio.create_task(self.chat(chat_request))
                response = await task
                
            except RuntimeError:
                # 没有事件循环在运行，创建新的
                api_logger.debug(f"[generate_response_with_messages] 没有事件循环在运行，创建新的事件循环...")
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                
                try:
                    response = loop.run_until_complete(self.chat(chat_request))
                finally:
                    # 改进事件循环关闭逻辑
                    try:
                        # 先停止事件循环
                        loop.stop()
                        # 等待所有任务完成
                        pending = asyncio.all_tasks(loop)
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    except Exception as e:
                        api_logger.warning(f"[generate_response_with_messages] 清理事件循环时出现警告: {e}")
                    finally:
                        # 最后关闭事件循环
                        if not loop.is_closed():
                            loop.close()
            
            api_logger.info(f"[generate_response_with_messages] 异步chat调用完成 - 响应时间: {response.response_time:.2f}s")
            
            result = {
                "success": True,
                "content": response.content,
                "model_used": response.model_used,
                "provider_used": response.provider_used,
                "response_time": response.response_time,
                "usage": response.usage.model_dump() if response.usage else None
            }
            
            api_logger.info(f"[generate_response_with_messages] 回复生成成功 - 模型: {result['model_used']}, 提供商: {result['provider_used']}")
            api_logger.debug(f"[generate_response_with_messages] 回复内容: {result['content'][:100]}...")
            if result['usage']:
                api_logger.debug(f"[generate_response_with_messages] Token使用情况: {result['usage']}")
            
            return result
                
        except Exception as e:
            api_logger.error(f"[generate_response_with_messages] 生成回复失败: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "content": None
            }