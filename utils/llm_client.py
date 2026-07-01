"""
大模型客户端封装

支持多种LLM服务商的统一API调用
"""
import asyncio
import httpx
import json
import re
import time
import uuid
from typing import Dict, List, Optional, Any, AsyncGenerator, Union, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
from enum import Enum

from schemas.llm import (
    LLMProvider, ChatMessage, ChatRequest, ChatResponse, ChatUsage,
    ChatStreamChunk, LLMError, MessageRole, LLMStatus
)
from config.logging import api_logger
from utils.llm_timeout import effective_http_timeout, is_slow_llm_model


class RateLimitError(Exception):
    """限流错误"""
    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.retry_after = retry_after


class LLMClientError(Exception):
    """LLM客户端错误"""
    def __init__(self, message: str, error_code: str = None, provider: str = None):
        super().__init__(message)
        self.error_code = error_code
        self.provider = provider


@dataclass
class LLMConfig:
    """LLM配置"""
    name: str
    provider: LLMProvider
    model: str
    api_key: str
    api_base: Optional[str] = None
    
    # 模型参数
    temperature: float = 0.7
    max_tokens: int = 2048
    top_p: float = 1.0
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    
    # 请求配置
    timeout: int = 180
    max_retries: int = 3
    retry_delay: int = 1
    
    # 限流配置
    rate_limit_rpm: Optional[int] = None
    rate_limit_tpm: Optional[int] = None


class BaseLLMClient:
    """LLM客户端基类"""
    
    def __init__(self, config: LLMConfig):
        self.config = config
        self.provider = config.provider
        self.model = config.model
        
        # 记录HTTP配置（按事件循环/线程惰性创建客户端，避免跨loop复用问题）
        self._timeout = httpx.Timeout(config.timeout)
        self._headers = self._get_headers()
        
        # 限流状态
        self._request_times: List[float] = []
        self._token_usage: List[tuple] = []  # (timestamp, tokens)
        
    def _get_headers(self) -> Dict[str, str]:
        """获取请求头"""
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}"
        }
    
    def _get_api_url(self) -> str:
        """获取API URL"""
        raise NotImplementedError

    def _get_api_url_for_request(self, request: ChatRequest) -> str:
        """按单次请求解析 API URL（默认与 _get_api_url 相同）。"""
        return self._get_api_url()
    
    def _format_messages(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        """格式化消息"""
        formatted = []
        for msg in messages:
            formatted_msg = {
                "role": msg.role.value,
                "content": msg.content
            }
            if msg.name:
                formatted_msg["name"] = msg.name
            formatted.append(formatted_msg)
        return formatted
    
    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """构建请求数据"""
        data = {
            "model": self.model,
            "messages": self._format_messages(request.messages),
            "temperature": request.temperature or self.config.temperature,
            # "max_tokens": request.max_tokens or self.config.max_tokens,  # 暂时不需要
            "top_p": request.top_p or self.config.top_p,
            "frequency_penalty": request.frequency_penalty or self.config.frequency_penalty,
            "presence_penalty": request.presence_penalty or self.config.presence_penalty,
            "stream": request.stream
        }
        
        # 移除None值
        return {k: v for k, v in data.items() if v is not None}
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        """解析响应数据"""
        raise NotImplementedError
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        """解析流式响应块"""
        raise NotImplementedError
    
    def _check_rate_limit(self, estimated_tokens: int = 0):
        """检查限流"""
        current_time = time.time()
        
        # 检查请求频率限制
        if self.config.rate_limit_rpm:
            # 清理1分钟前的记录
            self._request_times = [t for t in self._request_times if current_time - t < 60]
            
            if len(self._request_times) >= self.config.rate_limit_rpm:
                raise RateLimitError(
                    f"请求频率超限: {len(self._request_times)}/{self.config.rate_limit_rpm} RPM",
                    retry_after=60
                )
        
        # 检查Token使用限制
        if self.config.rate_limit_tpm and estimated_tokens > 0:
            # 清理1分钟前的记录
            self._token_usage = [(t, tokens) for t, tokens in self._token_usage if current_time - t < 60]
            
            current_tokens = sum(tokens for _, tokens in self._token_usage)
            if current_tokens + estimated_tokens > self.config.rate_limit_tpm:
                raise RateLimitError(
                    f"Token使用超限: {current_tokens + estimated_tokens}/{self.config.rate_limit_tpm} TPM",
                    retry_after=60
                )
        
        # 记录当前请求
        self._request_times.append(current_time)
    
    def _record_token_usage(self, tokens: int):
        """记录Token使用"""
        if tokens > 0:
            self._token_usage.append((time.time(), tokens))
    
    def _create_async_client(self) -> httpx.AsyncClient:
        """为当前事件循环创建独立的AsyncClient"""
        return httpx.AsyncClient(timeout=self._timeout, headers=self._headers)

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """聊天请求"""
        request_id = str(uuid.uuid4())
        start_time = time.time()
        
        # 估算输入Token数（粗略估计）
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        
        try:
            api_logger.info(f"开始LLM请求: {request_id}, 提供商: {self.provider.value}, 模型: {self.model}")
            
            # 检查限流
            self._check_rate_limit(estimated_tokens)
            
            # 构建请求数据
            request_data = self._build_request_data(request)
            
            # 详细打印发送给大模型的内容
            api_logger.info(f"========== LLM请求内容 [{request_id}] ==========")
            api_logger.info(f"请求ID: {request_id}")
            api_logger.info(f"请求参数:")

            api_logger.info(f"消息列表 (共 {len(request.messages)} 条):")
            for idx, msg in enumerate(request.messages, 1):
                api_logger.info(f"  [{idx}] Role: {msg.role.value}")
                api_logger.info(f"      Content: {msg.content}")
                if msg.name:
                    api_logger.info(f"      Name: {msg.name}")
            api_logger.info(f"完整请求数据 (JSON):")
            # 格式化JSON输出，确保中文字符正确显示
            try:
                formatted_json = json.dumps(request_data, ensure_ascii=False, indent=2)
                api_logger.info(formatted_json)
            except Exception as e:
                api_logger.warning(f"JSON格式化失败: {e}, 使用原始数据")
                api_logger.info(str(request_data))
            api_logger.info(f"===========================================")
            
            # 发送请求
            api_url = self._get_api_url_for_request(request)
            response = await self._make_request(request_data, api_url=api_url)
            
            # 解析响应
            result = self._parse_response(response, request_id, time.time() - start_time)
            
            # 记录Token使用
            if result.usage:
                self._record_token_usage(result.usage.total_tokens)
            
            api_logger.info(f"LLM响应成功: {request_id}, 耗时: {result.response_time:.2f}s")
            return result
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"LLM请求失败: {request_id}, 错误: {error_msg}")
            
            # 重新抛出已知异常
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            
            # 包装未知异常
            raise LLMClientError(f"请求失败: {error_msg}", provider=self.provider.value)
    
    async def chat_stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk, None]:
        """流式聊天请求"""
        request_id = str(uuid.uuid4())
        
        # 估算输入Token数
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        
        try:
            # 检查限流
            self._check_rate_limit(estimated_tokens)
            
            # 构建请求数据
            request_data = self._build_request_data(request)
            request_data["stream"] = True
            
            # 详细打印发送给大模型的内容（流式）
            api_logger.info(f"========== LLM流式请求内容 [{request_id}] ==========")
            api_logger.info(f"请求参数:")
            api_logger.info(f"消息列表 (共 {len(request.messages)} 条):")
            for idx, msg in enumerate(request.messages, 1):
                api_logger.info(f"  [{idx}] Role: {msg.role.value}")
                api_logger.info(f"      Content: {msg.content}")
                if msg.name:
                    api_logger.info(f"      Name: {msg.name}")
            api_logger.info(f"完整请求数据 (JSON):")
            # 格式化JSON输出，确保中文字符正确显示
            try:
                formatted_json = json.dumps(request_data, ensure_ascii=False, indent=2)
                api_logger.info(formatted_json)
            except Exception as e:
                api_logger.warning(f"JSON格式化失败: {e}, 使用原始数据")
                api_logger.info(str(request_data))
            api_logger.info(f"===========================================")
            
            # 发送流式请求（为该调用创建独立客户端）
            api_url = self._get_api_url_for_request(request)
            async with self._create_async_client().stream("POST", api_url, json=request_data) as response:
                response.raise_for_status()
                
                async for line in response.aiter_lines():
                    if line.strip():
                        if line.startswith("data: "):
                            line = line[6:]  # 移除 "data: " 前缀
                        
                        if line.strip() == "[DONE]":
                            break
                        
                        try:
                            chunk_data = json.loads(line)
                            chunk = self._parse_stream_chunk(chunk_data, request_id)
                            if chunk:
                                yield chunk
                                
                                # 记录最后一块的Token使用
                                if chunk.finished and chunk.usage:
                                    self._record_token_usage(chunk.usage.total_tokens)
                                    
                        except json.JSONDecodeError:
                            continue
            
            api_logger.info(f"LLM流式响应完成: {request_id}")
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"LLM流式请求失败: {request_id}, 错误: {error_msg}")
            
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            
            raise LLMClientError(f"流式请求失败: {error_msg}", provider=self.provider.value)
    
    async def _make_request(
        self, data: Dict[str, Any], *, api_url: Optional[str] = None
    ) -> Dict[str, Any]:
        """发送HTTP请求"""
        retries = 0
        last_exception = None
        url = api_url if api_url is not None else self._get_api_url()

        while retries <= self.config.max_retries:
            try:
                # 为该请求创建独立客户端，避免跨线程/事件循环复用
                async with self._create_async_client() as client:
                    response = await client.post(url, json=data)
                
                api_logger.debug(f"收到响应，状态码: {response.status_code}, Headers: {dict(response.headers)}")
                
                # 检查HTTP状态码
                if response.status_code == 429:
                    # 限流错误
                    retry_after = int(response.headers.get("Retry-After", 60))
                    raise RateLimitError("API限流", retry_after=retry_after)
                
                if not (response.status_code == 200):
                    raise Exception(f"LLM请求失败: {response.status_code} {response.text}")
                
                # 获取响应文本并记录
                response_text = response.text
                api_logger.debug(f"响应文本长度: {len(response_text)} 字符")
                api_logger.debug(f"响应文本前2000字符: {response_text[:2000]}")
                
                # 解析JSON
                try:
                    response_json = response.json()
                    api_logger.debug(f"JSON解析成功，键: {list(response_json.keys())}")
                    return response_json
                except json.JSONDecodeError as e:
                    api_logger.error(f"JSON解析失败: {e}, 响应文本: {response_text[:1000]}")
                    raise
                
            except httpx.HTTPStatusError as e:
                error_data = {}
                try:
                    error_data = e.response.json()
                except:
                    pass
                
                error_msg = error_data.get("error", {}).get("message", str(e))
                raise LLMClientError(f"HTTP错误: {error_msg}", error_code=str(e.response.status_code))
            
            except Exception as e:
                last_exception = e
                if retries < self.config.max_retries:
                    await asyncio.sleep(self.config.retry_delay * (2 ** retries))  # 指数退避
                    retries += 1
                else:
                    break
        
        raise LLMClientError(f"请求重试失败: {last_exception}")
    
    async def health_check(self) -> Dict[str, Any]:
        """健康检查"""
        try:
            # 发送简单的测试请求
            test_request = ChatRequest(
                messages=[ChatMessage(role=MessageRole.USER, content="测试")]
            )
            
            start_time = time.time()
            response = await self.chat(test_request)
            response_time = time.time() - start_time
            
            return {
                "status": LLMStatus.ACTIVE,
                "healthy": True,
                "response_time": response_time,
                "model": self.model,
                "provider": self.provider.value
            }
            
        except Exception as e:
            return {
                "status": LLMStatus.ERROR,
                "healthy": False,
                "error": str(e),
                "model": self.model,
                "provider": self.provider.value
            }
    
    async def close(self):
        """关闭客户端（按调用创建，无需全局关闭）"""
        # 使用按调用创建的客户端，无需在此处关闭
        return


class OpenAIClient(BaseLLMClient):
    """OpenAI客户端"""
    
    def _get_api_url(self) -> str:
        base_url = self.config.api_base or "https://api.openai.com/v1"
        return f"{base_url}/chat/completions"
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        choice = response_data["choices"][0]
        content = choice["message"]["content"]
        
        usage_data = response_data.get("usage", {})
        usage = ChatUsage(
            prompt_tokens=usage_data.get("prompt_tokens", 0),
            completion_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0)
        ) if usage_data else None
        
        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        choices = chunk_data.get("choices", [])
        if not choices:
            return None
        
        choice = choices[0]
        delta = choice.get("delta", {})
        content = delta.get("content", "")
        finish_reason = choice.get("finish_reason")
        
        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now()
        )


class KimiClient(OpenAIClient):
    """Kimi（月之暗面 Moonshot）客户端（OpenAI兼容）"""

    def _get_api_url(self) -> str:
        base_url = self.config.api_base or "https://api.moonshot.cn/v1"
        return f"{base_url}/chat/completions"

    def _format_messages(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        """格式化消息；Kimi 要求所有 role 的 content 不得为空，过滤掉 content 为空的项。"""
        formatted = []
        for msg in messages:
            if msg.content is None or not str(msg.content).strip():
                continue
            formatted_msg = {
                "role": msg.role.value,
                "content": msg.content or ""
            }
            if msg.name:
                formatted_msg["name"] = msg.name
            formatted.append(formatted_msg)
        return formatted

    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """
        构建请求数据 - Kimi 建议尽量省略可选参数，使用模型默认值。

        Kimi 的部分模型对 temperature/top_p/penalties 等参数存在“不可修改/限定取值”的规则，
        为避免触发 invalid_request_error，这里默认只发送必填字段和 stream。
        """
        data = {
            "model": self.model,
            "messages": self._format_messages(request.messages),
            "stream": request.stream,
        }
        return {k: v for k, v in data.items() if v is not None}


class DeepSeekClient(BaseLLMClient):
    """DeepSeek客户端"""
    
    def __init__(self, config: LLMConfig):
        super().__init__(config)
        effective = effective_http_timeout(
            config.provider.value if hasattr(config.provider, "value") else str(config.provider),
            self.model,
            config.timeout,
        )
        if effective > config.timeout:
            self._timeout = httpx.Timeout(float(effective))
            api_logger.info(
                f"DeepSeek慢模型 {self.model} 超时已从 {config.timeout}s 提升至 {effective}s"
            )
        elif is_slow_llm_model("deepseek", self.model):
            api_logger.info(f"DeepSeek慢模型 {self.model} 使用超时时间: {effective}s")
        else:
            api_logger.info(f"DeepSeek标准模型 {self.model} 使用默认超时时间: {config.timeout}秒")
    
    def _get_api_url(self) -> str:
        base_url = self.config.api_base or "https://api.deepseek.com/v1"
        return f"{base_url}/chat/completions"
    
    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """构建请求数据 - DeepSeek特殊处理"""
        # max_tokens = request.max_tokens or self.config.max_tokens  # 暂时不需要
        
        # DeepSeek-Reasoner模型需要更多token：推理过程+最终答案
        # 推理过程通常需要较多token，建议至少增加2-3倍
        # if "reasoner" in self.model.lower():
        #     original_max_tokens = max_tokens
        #     max_tokens = max(max_tokens * 5, 3000)  # 至少3000 tokens
        #     api_logger.info(f"DeepSeek推理模型自动调整max_tokens: {original_max_tokens} -> {max_tokens}")
        
        data = {
            "model": self.model,
            "messages": self._format_messages(request.messages),
            "temperature": request.temperature or self.config.temperature,
            # "max_tokens": max_tokens,  # 暂时不需要
            "top_p": request.top_p or self.config.top_p,
            "frequency_penalty": request.frequency_penalty or self.config.frequency_penalty,
            "presence_penalty": request.presence_penalty or self.config.presence_penalty,
            "stream": request.stream
        }
        
        # 移除None值
        return {k: v for k, v in data.items() if v is not None}
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        # 调试日志：记录原始响应数据
        api_logger.debug(f"DeepSeek原始响应数据 ({request_id}): {json.dumps(response_data, ensure_ascii=False)}")
        
        # 检查响应结构
        if "choices" not in response_data:
            api_logger.error(f"DeepSeek响应缺少choices字段 ({request_id}): {response_data}")
            raise ValueError("响应数据格式错误: 缺少choices字段")
        
        choices = response_data["choices"]
        if not choices or len(choices) == 0:
            api_logger.error(f"DeepSeek响应choices为空 ({request_id}): {response_data}")
            raise ValueError("响应数据格式错误: choices为空")
        
        choice = choices[0]
        api_logger.debug(f"DeepSeek第一个choice ({request_id}): {json.dumps(choice, ensure_ascii=False)[:500]}...")
        
        # 检查message字段
        if "message" not in choice:
            api_logger.error(f"DeepSeek choice缺少message字段 ({request_id}): {choice}")
            raise ValueError("响应数据格式错误: choice缺少message字段")
        
        message = choice["message"]
        api_logger.debug(f"DeepSeek message内容 ({request_id}): {json.dumps(message, ensure_ascii=False)[:500]}...")
        
        # 提取content
        content = message.get("content", "")
        
        # DeepSeek-Reasoner模型会返回reasoning_content字段（推理过程）
        # 我们只使用最终的content，不包含推理过程
        reasoning_content = message.get("reasoning_content")
        if reasoning_content:
            api_logger.debug(f"DeepSeek推理内容长度 ({request_id}): {len(reasoning_content)}字符")
            api_logger.debug(f"DeepSeek推理过程 ({request_id}): {reasoning_content[:200]}...")
        
        if not content:
            api_logger.warning(f"DeepSeek返回的content为空 ({request_id})")
        else:
            api_logger.debug(f"DeepSeek最终content长度 ({request_id}): {len(content)}字符")
        
        usage_data = response_data.get("usage", {})
        api_logger.debug(f"DeepSeek usage数据 ({request_id}): {usage_data}")
        
        usage = ChatUsage(
            prompt_tokens=usage_data.get("prompt_tokens", 0),
            completion_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0)
        ) if usage_data else None
        
        result = ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
        
        api_logger.info(f"DeepSeek响应解析成功 ({request_id}): content长度={len(content)}, tokens={usage.total_tokens if usage else 0}, 响应时间={response_time:.2f}秒")
        return result
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        choices = chunk_data.get("choices", [])
        if not choices:
            return None
        
        choice = choices[0]
        delta = choice.get("delta", {})
        content = delta.get("content", "")
        finish_reason = choice.get("finish_reason")
        
        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now()
        )


# --- DashScope 通义千问：文本 / 多模态端点与消息格式 ---

_MARKDOWN_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_DATA_IMAGE_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+")


def qwen_model_is_vl_only(model: str) -> bool:
    m = (model or "").strip().lower()
    if m.startswith("qwen3-vl-"):
        return True
    if m.startswith("qwen-vl-max"):
        return True
    if m.startswith("qwen-vl-plus"):
        return True
    if m.startswith("qwen2.5-vl-"):
        return True
    if m.startswith("qvq-"):
        return True
    if m.startswith("qwen-audio-"):
        return True
    return False


def qwen_model_is_hybrid(model: str) -> bool:
    m = (model or "").strip().lower()
    if qwen_model_is_vl_only(m):
        return False
    return m.startswith("qwen3.6-") or m.startswith("qwen3.5-")


def qwen_content_has_image_signal(content: str) -> bool:
    if not content:
        return False
    if "data:image/" in content:
        return True
    if '"image":' in content or "'image':" in content:
        return True
    return _MARKDOWN_IMG_RE.search(content) is not None


def qwen_messages_have_image_signals(messages: List[ChatMessage]) -> bool:
    for msg in messages:
        if qwen_content_has_image_signal(msg.content):
            return True
    return False


def qwen_use_multimodal_endpoint(model: str, messages: List[ChatMessage]) -> bool:
    m = (model or "").strip().lower()
    if qwen_model_is_vl_only(m):
        return True
    if qwen_model_is_hybrid(m) and qwen_messages_have_image_signals(messages):
        return True
    return False


def _dashscope_api_v1_prefix(api_base: Optional[str]) -> str:
    raw = (api_base or "https://dashscope.aliyuncs.com/api/v1").strip().rstrip("/")
    idx = raw.find("/services/aigc/")
    if idx != -1:
        return raw[:idx]
    return raw


def _qwen_format_content_parts_for_multimodal(content: str) -> List[Dict[str, Any]]:
    """多模态 API：content 为 text/image 对象列表。"""
    if not content:
        return [{"text": ""}]
    if not qwen_content_has_image_signal(content):
        return [{"text": content}]
    images: List[str] = []
    rest = content

    def collect_md(m: re.Match) -> str:
        images.append(m.group(1).strip())
        return ""

    rest = _MARKDOWN_IMG_RE.sub(collect_md, rest)

    def collect_data(m: re.Match) -> str:
        images.append(m.group(0).strip())
        return ""

    rest = _DATA_IMAGE_RE.sub(collect_data, rest)
    rest = rest.strip()
    out: List[Dict[str, Any]] = []
    for url in images:
        if url:
            out.append({"image": url})
    if rest:
        out.append({"text": rest})
    if not out:
        out = [{"text": content}]
    return out


class QwenClient(BaseLLMClient):
    """通义千问客户端（DashScope：text-generation / multimodal-generation）"""
    
    def _get_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}"
        }
    
    def _get_api_url(self) -> str:
        prefix = _dashscope_api_v1_prefix(self.config.api_base)
        return f"{prefix}/services/aigc/text-generation/generation"

    def _get_api_url_for_request(self, request: ChatRequest) -> str:
        prefix = _dashscope_api_v1_prefix(self.config.api_base)
        use_mm = qwen_use_multimodal_endpoint(self.model, request.messages)
        path = (
            "/services/aigc/multimodal-generation/generation"
            if use_mm
            else "/services/aigc/text-generation/generation"
        )
        return f"{prefix}{path}"
    
    def _format_qwen_messages(
        self, messages: List[ChatMessage], multimodal: bool
    ) -> List[Dict[str, Any]]:
        formatted: List[Dict[str, Any]] = []
        for msg in messages:
            item: Dict[str, Any] = {"role": msg.role.value}
            if multimodal:
                item["content"] = _qwen_format_content_parts_for_multimodal(msg.content)
            else:
                item["content"] = msg.content
            if msg.name:
                item["name"] = msg.name
            formatted.append(item)
        return formatted

    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        use_mm = qwen_use_multimodal_endpoint(self.model, request.messages)
        if (
            qwen_messages_have_image_signals(request.messages)
            and not use_mm
            and not qwen_model_is_vl_only(self.model)
            and not qwen_model_is_hybrid(self.model)
        ):
            api_logger.warning(
                "通义千问：当前模型将使用文本生成端点；请求内容可能包含图像相关线索，"
                "该模型未配置为多模态路由（非 VL 专用或非 Qwen3.5/3.6 hybrid）。"
            )
        return {
            "model": self.model,
            "input": {
                "messages": self._format_qwen_messages(request.messages, use_mm)
            },
            "parameters": {
                "temperature": request.temperature or self.config.temperature,
                "top_p": request.top_p or self.config.top_p,
                "incremental_output": request.stream
            }
        }

    @staticmethod
    def _extract_qwen_output_text(output: Dict[str, Any]) -> str:
        if not output:
            return ""
        text = output.get("text")
        if text:
            return str(text)
        choices = output.get("choices") or []
        if choices:
            message = (choices[0] or {}).get("message") or {}
            c = message.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                parts: List[str] = []
                for item in c:
                    if isinstance(item, dict):
                        t = item.get("text")
                        if t:
                            parts.append(str(t))
                    elif isinstance(item, str):
                        parts.append(item)
                return "".join(parts)
        return ""

    @staticmethod
    def _chunk_finish_reason(output: Dict[str, Any]) -> Optional[str]:
        fr = output.get("finish_reason")
        if fr:
            return fr
        choices = output.get("choices") or []
        if choices:
            return (choices[0] or {}).get("finish_reason")
        return None

    @staticmethod
    def _usage_from_dashscope_payload(payload: Dict[str, Any]) -> Optional[ChatUsage]:
        usage_data = payload.get("usage") or {}
        if not usage_data:
            return None
        return ChatUsage(
            prompt_tokens=usage_data.get("input_tokens", 0),
            completion_tokens=usage_data.get("output_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0)
        )
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        output = response_data.get("output") or {}
        content = self._extract_qwen_output_text(output)
        
        content = self._clean_json_code_block(content)
        
        usage = self._usage_from_dashscope_payload(response_data)
        
        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    def _clean_json_code_block(self, content: str) -> str:
        """
        清理JSON代码块标记
        如果内容以```json开头并以```结尾，去除这些标记
        """
        if not content:
            return content
        
        # 去除前后空白以便检查
        stripped = content.strip()
        
        # 检查是否以```json或```开头，以```结尾
        if (stripped.startswith("```json") or stripped.startswith("```")) and stripped.endswith("```"):
            # 去除开头的```json或```
            if stripped.startswith("```json"):
                stripped = stripped[7:]  # 移除 ```json
            else:
                stripped = stripped[3:]   # 移除 ```
            
            # 去除结尾的```
            if stripped.endswith("```"):
                stripped = stripped[:-3]
            
            # 去除清理后的前后空白
            return stripped.strip()
        
        return content
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        output = chunk_data.get("output") or {}
        content = self._extract_qwen_output_text(output)
        finish_reason = self._chunk_finish_reason(output)
        usage = self._usage_from_dashscope_payload(chunk_data)
        
        if not content and finish_reason is None and not usage:
            return None
        
        return ChatStreamChunk(
            content=content or "",
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    async def chat_stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk, None]:
        """流式聊天请求 - 通义千问需要特殊的SSE header"""
        request_id = str(uuid.uuid4())
        
        # 估算输入Token数
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        
        try:
            # 检查限流
            self._check_rate_limit(estimated_tokens)
            
            # 构建请求数据
            request_data = self._build_request_data(request)
            request_data["parameters"]["incremental_output"] = True
            
            api_url = self._get_api_url_for_request(request)

            # 详细打印发送给大模型的内容（流式 - 通义千问）
            api_logger.info(f"========== LLM流式请求内容 [{request_id}] (通义千问) ==========")
            api_logger.info(f"请求参数: url={api_url}")
            if "input" in request_data and "messages" in request_data["input"]:
                messages = request_data["input"]["messages"]
                api_logger.info(f"消息列表 (共 {len(messages)} 条):")
                for idx, msg in enumerate(messages, 1):
                    api_logger.info(f"  [{idx}] Role: {msg.get('role', 'N/A')}")
                    api_logger.info(f"      Content: {msg.get('content', 'N/A')}")
                    if "name" in msg:
                        api_logger.info(f"      Name: {msg['name']}")
            api_logger.info(f"完整请求数据 (JSON):")
            try:
                formatted_json = json.dumps(request_data, ensure_ascii=False, indent=2)
                api_logger.info(formatted_json)
            except Exception as e:
                api_logger.warning(f"JSON格式化失败: {e}, 使用原始数据")
                api_logger.info(str(request_data))
            api_logger.info(f"===========================================")
            
            stream_headers = self._headers.copy()
            stream_headers["X-DashScope-SSE"] = "enable"
            
            async with httpx.AsyncClient(timeout=self._timeout, headers=stream_headers) as client:
                async with client.stream("POST", api_url, json=request_data) as response:
                    response.raise_for_status()
                    
                    async for line in response.aiter_lines():
                        if line.strip():
                            if line.startswith("data:"):
                                line = line[5:].strip()
                            
                            if line.strip() == "[DONE]":
                                break
                            
                            try:
                                chunk_data = json.loads(line)
                                chunk = self._parse_stream_chunk(chunk_data, request_id)
                                if chunk:
                                    yield chunk
                                    
                                    if chunk.finished and chunk.usage:
                                        self._record_token_usage(chunk.usage.total_tokens)
                                        
                            except json.JSONDecodeError:
                                continue
            
            api_logger.info(f"LLM流式响应完成: {request_id}")
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"LLM流式请求失败: {request_id}, 错误: {error_msg}")
            
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            
            raise LLMClientError(f"流式请求失败: {error_msg}", provider=self.provider.value)


class ZhipuClient(BaseLLMClient):
    """智谱AI客户端"""
    
    def _get_api_url(self) -> str:
        base_url = self.config.api_base or "https://open.bigmodel.cn/api/paas/v4"
        return f"{base_url}/chat/completions"
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        choice = response_data["choices"][0]
        content = choice["message"]["content"]
        
        usage_data = response_data.get("usage", {})
        usage = ChatUsage(
            prompt_tokens=usage_data.get("prompt_tokens", 0),
            completion_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0)
        ) if usage_data else None
        
        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        choices = chunk_data.get("choices", [])
        if not choices:
            return None
        
        choice = choices[0]
        delta = choice.get("delta", {})
        content = delta.get("content", "")
        finish_reason = choice.get("finish_reason")
        
        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now()
        )


class BailianClient(BaseLLMClient):
    """阿里云百炼客户端"""
    
    def __init__(self, config: LLMConfig):
        super().__init__(config)
        # 从api_base中提取app_id，格式：https://dashscope.aliyuncs.com/api/v2/apps/agent/{APP_ID}/compatible-mode/v1/responses
        # 或者api_base只包含app_id
        self.app_id = self._extract_app_id(config.api_base)
    
    def _extract_app_id(self, api_base: Optional[str]) -> Optional[str]:
        """从api_base中提取app_id"""
        if not api_base:
            return None
        
        # 如果api_base是完整URL，提取app_id
        # 格式：https://dashscope.aliyuncs.com/api/v2/apps/agent/{APP_ID}/compatible-mode/v1/responses
        if "/apps/agent/" in api_base:
            parts = api_base.split("/apps/agent/")
            if len(parts) > 1:
                app_id_part = parts[1].split("/")[0]
                return app_id_part
        
        # 如果api_base直接是app_id
        if api_base and not api_base.startswith("http"):
            return api_base
        
        return None
    
    def _get_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}"
        }
    
    def _get_api_url(self) -> str:
        """获取API URL - 阿里云百炼格式"""
        if self.app_id:
            base_url = "https://dashscope.aliyuncs.com/api/v2"
            return f"{base_url}/apps/agent/{self.app_id}/compatible-mode/v1/responses"
        else:
            # 如果api_base是完整URL，直接使用
            if self.config.api_base and self.config.api_base.startswith("http"):
                return self.config.api_base
            raise ValueError("阿里云百炼需要提供app_id或完整的api_base URL")
    
    def _format_messages(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        """格式化消息 - 阿里云百炼格式"""
        formatted = []
        for msg in messages:
            formatted_msg = {
                "role": msg.role.value,
                "content": [
                    {
                        "type": "input_text",
                        "text": msg.content
                    }
                ]
            }
            formatted.append(formatted_msg)
        return formatted
    
    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """构建请求数据 - 阿里云百炼格式"""
        data = {
            "input": self._format_messages(request.messages),
            "stream": request.stream if request.stream else False
        }
        
        # 可选参数
        if request.temperature is not None:
            data["temperature"] = request.temperature or self.config.temperature
        # if request.max_tokens is not None:  # 暂时不需要
        #     data["max_tokens"] = request.max_tokens or self.config.max_tokens
        if request.top_p is not None:
            data["top_p"] = request.top_p or self.config.top_p
        
        return data
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        """解析响应数据 - 阿里云百炼格式"""
        content = ""
        usage = None
        
        # 阿里云百炼的实际响应格式：output是一个数组
        if "output" in response_data:
            output = response_data["output"]
            
            # output可能是数组或对象
            if isinstance(output, list) and len(output) > 0:
                # 新格式：output数组包含多个元素，需要查找type="message"的元素
                message_item = None
                for item in output:
                    if isinstance(item, dict) and item.get("type") == "message":
                        message_item = item
                        break
                
                # 如果找到message类型的元素，从其中提取content
                if message_item:
                    content_list = message_item.get("content", [])
                    if isinstance(content_list, list):
                        # content是数组，提取type="output_text"的元素的text字段
                        for content_item in content_list:
                            if isinstance(content_item, dict):
                                # 只提取type="output_text"的元素的text字段
                                content_type = content_item.get("type", "")
                                if content_type == "output_text":
                                    text = content_item.get("text", "")
                                    if text:
                                        content += text
                                # 兼容：如果没有type字段，也尝试提取text
                                elif "type" not in content_item:
                                    text = content_item.get("text", "")
                                    if text:
                                        content += text
                            elif isinstance(content_item, str):
                                content += content_item
                    elif isinstance(content_list, str):
                        content = content_list
                    elif isinstance(content_list, dict):
                        # content是单个对象
                        content = content_list.get("text", "")
                else:
                    # 向后兼容：如果找不到message类型，使用原有逻辑（取第一个元素）
                    output_item = output[0]
                    
                    # 提取content字段
                    content_list = output_item.get("content", [])
                    if isinstance(content_list, list):
                        # content是数组，提取每个元素的text字段
                        for content_item in content_list:
                            if isinstance(content_item, dict):
                                text = content_item.get("text", "")
                                if text:
                                    content += text
                            elif isinstance(content_item, str):
                                content += content_item
                    elif isinstance(content_list, str):
                        content = content_list
                    elif isinstance(content_list, dict):
                        # content是单个对象
                        content = content_list.get("text", "")
            
            # 尝试提取usage信息（如果有）
            usage_data = response_data.get("usage", {})
            if usage_data:
                usage = ChatUsage(
                    prompt_tokens=usage_data.get("prompt_tokens", 0) or usage_data.get("input_tokens", 0),
                    completion_tokens=usage_data.get("completion_tokens", 0) or usage_data.get("output_tokens", 0),
                    total_tokens=usage_data.get("total_tokens", 0)
                )
        
        # 如果output格式解析失败，尝试OpenAI兼容格式
        elif "choices" in response_data and len(response_data["choices"]) > 0:
            # OpenAI兼容格式
            choice = response_data["choices"][0]
            message = choice.get("message", {})
            
            # 处理content字段，可能是字符串或数组
            content_raw = message.get("content", "")
            if isinstance(content_raw, list):
                # 如果是数组，提取text字段
                for item in content_raw:
                    if isinstance(item, dict) and "text" in item:
                        content += item["text"]
                    elif isinstance(item, str):
                        content += item
            else:
                content = str(content_raw) if content_raw else ""
            
            usage_data = response_data.get("usage", {})
            if usage_data:
                usage = ChatUsage(
                    prompt_tokens=usage_data.get("prompt_tokens", 0),
                    completion_tokens=usage_data.get("completion_tokens", 0),
                    total_tokens=usage_data.get("total_tokens", 0)
                )
        
        # 如果都没有，记录警告
        if not content:
            api_logger.warning(f"阿里云百炼响应解析：无法提取content，响应数据: {json.dumps(response_data, ensure_ascii=False)[:500]}")
        
        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        """解析流式响应块 - 阿里云百炼格式（OpenAI兼容）"""
        choices = chunk_data.get("choices", [])
        if not choices:
            return None
        
        choice = choices[0]
        delta = choice.get("delta", {})
        content = delta.get("content", "")
        finish_reason = choice.get("finish_reason")
        
        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    async def chat_stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk, None]:
        """流式聊天请求 - 阿里云百炼"""
        request_id = str(uuid.uuid4())
        
        # 估算输入Token数
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        
        try:
            # 检查限流
            self._check_rate_limit(estimated_tokens)
            
            # 构建请求数据
            request_data = self._build_request_data(request)
            request_data["stream"] = True
            
            # 详细打印发送给大模型的内容（流式 - 阿里云百炼）
            api_logger.info(f"========== LLM流式请求内容 [{request_id}] (阿里云百炼) ==========")
            api_logger.info(f"请求参数:")
            if "input" in request_data:
                messages = request_data["input"]
                api_logger.info(f"消息列表 (共 {len(messages)} 条):")
                for idx, msg in enumerate(messages, 1):
                    api_logger.info(f"  [{idx}] Role: {msg.get('role', 'N/A')}")
                    content_items = msg.get('content', [])
                    if content_items and len(content_items) > 0:
                        api_logger.info(f"      Content: {content_items[0].get('text', 'N/A')}")
            api_logger.info(f"完整请求数据 (JSON):")
            # 格式化JSON输出，确保中文字符正确显示
            try:
                formatted_json = json.dumps(request_data, ensure_ascii=False, indent=2)
                api_logger.info(formatted_json)
            except Exception as e:
                api_logger.warning(f"JSON格式化失败: {e}, 使用原始数据")
                api_logger.info(str(request_data))
            api_logger.info(f"===========================================")
            
            # 发送流式请求
            async with self._create_async_client().stream("POST", self._get_api_url(), json=request_data) as response:
                response.raise_for_status()
                
                async for line in response.aiter_lines():
                    if line.strip():
                        if line.startswith("data: "):
                            line = line[6:]  # 移除 "data: " 前缀
                        
                        if line.strip() == "[DONE]":
                            break
                        
                        try:
                            chunk_data = json.loads(line)
                            chunk = self._parse_stream_chunk(chunk_data, request_id)
                            if chunk:
                                yield chunk
                                
                                # 记录最后一块的Token使用
                                if chunk.finished and chunk.usage:
                                    self._record_token_usage(chunk.usage.total_tokens)
                                    
                        except json.JSONDecodeError:
                            continue
            
            api_logger.info(f"LLM流式响应完成: {request_id}")
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"LLM流式请求失败: {request_id}, 错误: {error_msg}")
            
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            
            raise LLMClientError(f"流式请求失败: {error_msg}", provider=self.provider.value)


class CozeClient(BaseLLMClient):
    """扣子客户端"""
    
    def __init__(self, config: LLMConfig):
        super().__init__(config)
        # 从api_base中提取bot_id（智能体ID）
        # api_base可以是纯bot_id，也可以是完整URL
        self.bot_id = self._extract_bot_id(config.api_base)
    
    def _extract_bot_id(self, api_base: Optional[str]) -> Optional[str]:
        """从api_base中提取bot_id（智能体ID）"""
        if not api_base:
            return None
        
        # 如果api_base是完整URL，尝试提取bot_id
        # 扣子平台URL格式：https://www.coze.cn/space/xxx/bot/{bot_id}
        if api_base.startswith("http"):
            # 优先从/bot/路径提取（扣子平台URL格式）
            if "/bot/" in api_base:
                parts = api_base.split("/bot/")
                if len(parts) > 1:
                    bot_id = parts[1].split("/")[0].split("?")[0]  # 移除查询参数和后续路径
                    return bot_id
            # 尝试从/chat/路径提取（API URL格式）
            elif "/chat/" in api_base:
                parts = api_base.split("/chat/")
                if len(parts) > 1:
                    bot_id = parts[1].split("/")[0].split("?")[0]
                    return bot_id
        
        # 如果api_base直接是bot_id（智能体ID）
        if api_base and not api_base.startswith("http"):
            return api_base
        
        return None
    
    def _get_headers(self) -> Dict[str, str]:
        """获取请求头 - 扣子API使用Bearer token"""
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}"
        }
    
    def _get_api_url(self) -> str:
        """获取API URL - 扣子格式"""
        # 扣子API的端点
        return "https://api.coze.cn/v3/chat"
    
    def _format_messages(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        """格式化消息 - 扣子API格式"""
        formatted = []
        for msg in messages:
            # 扣子API不支持system角色，过滤掉system消息
            # system消息通常可以通过bot的prompt设置，不需要在消息中传递
            if msg.role.value == "system":
                continue
            
            formatted_msg = {
                "role": msg.role.value,
                "content": msg.content,
                "content_type": "text"  # 扣子API要求指定content_type
            }
            if msg.name:
                formatted_msg["name"] = msg.name
            formatted.append(formatted_msg)
        return formatted
    
    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """构建请求数据 - 扣子API格式"""
        if not self.bot_id:
            raise ValueError("扣子需要提供bot_id（智能体ID）")
        
        # 格式化消息（过滤system消息）
        additional_messages = self._format_messages(request.messages)
        
        # 扣子API要求additional_messages至少包含一条user消息
        if not additional_messages:
            raise ValueError("扣子API需要至少一条用户消息")
        
        # 获取user_id，优先使用request中的user_id，否则使用默认值
        user_id = request.user_id if request.user_id else "default_user"
        
        data = {
            "bot_id": self.bot_id,  # 扣子API需要bot_id（智能体ID）作为请求参数
            "user_id": user_id,  # 必选字段
            "additional_messages": additional_messages,  # 使用additional_messages而不是messages
            "stream": request.stream if request.stream else False,
            "auto_save_history": True  # 默认保存历史记录
        }
        
        # 扣子API的可选参数（如果有对应字段的话）
        # 注意：扣子API的参数可能与标准LLM不同，需要根据实际API文档调整
        if request.temperature is not None:
            data["temperature"] = request.temperature or self.config.temperature
        
        return data
    
    async def _poll_conversation_status(self, conversation_id: str, chat_id: str, max_wait_time: int = 60) -> List[Dict[str, Any]]:
        """轮询对话状态，直到完成"""
        import asyncio
        
        start_time = time.time()
        poll_interval = 1.0  # 每秒轮询一次（扣子API建议最多每秒一次）
        
        while True:
            # 检查超时
            if time.time() - start_time > max_wait_time:
                raise LLMClientError(f"扣子API对话超时（{max_wait_time}秒）", error_code="timeout", provider=self.provider.value)
            
            # 查看对话详情
            # API端点：GET /v3/chat/retrieve?conversation_id={conversation_id}&chat_id={chat_id}
            url = "https://api.coze.cn/v3/chat/retrieve"
            params = {
                "conversation_id": conversation_id,
                "chat_id": chat_id
            }
            async with self._create_async_client() as client:
                response = await client.get(url, headers=self._get_headers(), params=params)
                response.raise_for_status()
                conv_data = response.json()
            
            # 检查错误
            if conv_data.get("code") != 0:
                error_msg = conv_data.get("msg", "未知错误")
                raise LLMClientError(f"扣子API错误: {error_msg}", error_code=str(conv_data.get("code", "")), provider=self.provider.value)
            
            data = conv_data.get("data", {})
            status = data.get("status", "")
            
            api_logger.debug(f"扣子对话状态轮询: conversation_id={conversation_id}, status={status}")
            
            # 检查状态
            if status == "completed":
                # 对话完成，获取消息详情
                return await self._get_conversation_messages(conversation_id, chat_id)
            elif status in ["required_action", "canceled", "failed"]:
                error_msg = data.get("last_error", {}).get("msg", f"对话状态为: {status}")
                raise LLMClientError(f"扣子API对话失败: {error_msg}", error_code=status, provider=self.provider.value)
            elif status == "in_progress":
                # 继续等待
                await asyncio.sleep(poll_interval)
                continue
            else:
                # 未知状态，继续等待
                await asyncio.sleep(poll_interval)
                continue
    
    async def _get_conversation_messages(self, conversation_id: str, chat_id: str) -> List[Dict[str, Any]]:
        """获取对话消息详情"""
        # API端点：GET /v3/chat/message/list?conversation_id={conversation_id}&chat_id={chat_id}
        url = "https://api.coze.cn/v3/chat/message/list"
        params = {
            "conversation_id": conversation_id,
            "chat_id": chat_id
        }
        
        async with self._create_async_client() as client:
            response = await client.get(url, headers=self._get_headers(), params=params)
            response.raise_for_status()
            messages_data = response.json()
        
        # 检查错误
        if messages_data.get("code") != 0:
            error_msg = messages_data.get("msg", "未知错误")
            raise LLMClientError(f"扣子API获取消息失败: {error_msg}", error_code=str(messages_data.get("code", "")), provider=self.provider.value)
        
        # 返回data字段（是一个数组）
        return messages_data.get("data", [])
    
    def _parse_messages_response(self, messages_data: List[Dict[str, Any]]) -> Tuple[str, Optional[ChatUsage]]:
        """解析消息详情响应，提取内容和usage"""
        content = ""
        usage = None
        
        # messages_data是一个列表，包含消息对象
        # 根据扣子API文档，查找type=answer的assistant消息（这是最终的回复）
        for msg in messages_data:
            if isinstance(msg, dict):
                role = msg.get("role", "")
                msg_type = msg.get("type", "")
                
                # 优先查找type=answer的assistant消息（这是最终的回复）
                if role == "assistant" and msg_type == "answer":
                    # 提取content
                    msg_content = msg.get("content", "")
                    if isinstance(msg_content, str):
                        content = msg_content  # 使用answer类型消息的内容
                        break  # 找到answer类型消息后直接返回
                    elif isinstance(msg_content, list):
                        # content可能是数组格式
                        for item in msg_content:
                            if isinstance(item, dict):
                                text = item.get("text", "")
                                if text:
                                    content += text
                            elif isinstance(item, str):
                                content += item
                        break
        
        # 如果没有找到answer类型消息，查找第一条assistant消息作为后备
        if not content:
            for msg in messages_data:
                if isinstance(msg, dict):
                    role = msg.get("role", "")
                    if role == "assistant":
                        msg_content = msg.get("content", "")
                        if isinstance(msg_content, str):
                            content += msg_content
                        elif isinstance(msg_content, list):
                            for item in msg_content:
                                if isinstance(item, dict):
                                    text = item.get("text", "")
                                    if text:
                                        content += text
                                elif isinstance(item, str):
                                    content += item
                        break  # 找到第一条assistant消息后返回
        
        return content, usage
    
    async def chat(self, request: ChatRequest) -> ChatResponse:
        """聊天请求 - 扣子API需要处理非流式响应的轮询"""
        request_id = str(uuid.uuid4())
        start_time = time.time()
        
        # 估算输入Token数
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        
        try:
            api_logger.info(f"开始扣子LLM请求: {request_id}, bot_id: {self.bot_id}")
            
            # 检查限流
            self._check_rate_limit(estimated_tokens)
            
            # 构建请求数据
            request_data = self._build_request_data(request)
            
            # 详细打印发送给大模型的内容
            api_logger.info(f"========== 扣子LLM请求内容 [{request_id}] ==========")
            api_logger.info(f"请求ID: {request_id}")
            api_logger.info(f"完整请求数据 (JSON):")
            try:
                formatted_json = json.dumps(request_data, ensure_ascii=False, indent=2)
                api_logger.info(formatted_json)
            except Exception as e:
                api_logger.warning(f"JSON格式化失败: {e}, 使用原始数据")
                api_logger.info(str(request_data))
            api_logger.info(f"===========================================")
            
            # 发送请求
            response = await self._make_request(request_data)
            
            # 检查响应格式
            data = response.get("data", {})
            status = data.get("status", "")
            conversation_id = data.get("conversation_id", "")
            chat_id = data.get("id", "")  # chat_id在响应中叫id
            
            api_logger.info(f"扣子初始响应: conversation_id={conversation_id}, chat_id={chat_id}, status={status}")
            
            # 如果status是in_progress，需要轮询
            if status == "in_progress":
                api_logger.info(f"扣子对话状态为in_progress，开始轮询: conversation_id={conversation_id}")
                messages_data = await self._poll_conversation_status(conversation_id, chat_id, max_wait_time=120)
                content, usage = self._parse_messages_response(messages_data)
            else:
                # 如果状态已经是终态，直接获取消息
                if status == "completed":
                    messages_data = await self._get_conversation_messages(conversation_id, chat_id)
                    content, usage = self._parse_messages_response(messages_data)
                else:
                    # 其他状态（failed, canceled等）
                    error_msg = data.get("last_error", {}).get("msg", f"对话状态为: {status}")
                    raise LLMClientError(f"扣子API对话失败: {error_msg}", error_code=status, provider=self.provider.value)
            
            response_time = time.time() - start_time
            
            # 记录Token使用
            if usage:
                self._record_token_usage(usage.total_tokens)
            
            api_logger.info(f"扣子LLM响应成功: {request_id}, 耗时: {response_time:.2f}s")
            
            return ChatResponse(
                content=content,
                model_used=self.model,
                provider_used=self.provider,
                usage=usage,
                response_time=response_time,
                request_id=request_id,
                timestamp=datetime.now()
            )
            
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"扣子LLM请求失败: {request_id}, 错误: {error_msg}")
            
            # 重新抛出已知异常
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            
            # 包装未知异常
            raise LLMClientError(f"扣子请求失败: {error_msg}", provider=self.provider.value)
    
    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        """解析响应数据 - 扣子API格式（类似OpenAI格式）"""
        # 检查错误响应（扣子API在HTTP 200时也可能返回错误）
        if "code" in response_data and response_data.get("code") != 0:
            error_msg = response_data.get("msg", "未知错误")
            error_code = str(response_data.get("code", ""))
            api_logger.error(f"扣子API错误响应: code={error_code}, msg={error_msg}")
            raise LLMClientError(f"扣子API错误: {error_msg}", error_code=error_code, provider=self.provider.value)
        
        content = ""
        usage = None
        
        # 扣子API通常使用OpenAI兼容格式
        if "choices" in response_data and len(response_data["choices"]) > 0:
            choice = response_data["choices"][0]
            message = choice.get("message", {})
            content = message.get("content", "")
            
            # 处理content字段，可能是字符串或数组
            if isinstance(content, list):
                # 如果是数组，提取text字段
                content_text = ""
                for item in content:
                    if isinstance(item, dict) and "text" in item:
                        content_text += item["text"]
                    elif isinstance(item, str):
                        content_text += item
                content = content_text
            else:
                content = str(content) if content else ""
            
            usage_data = response_data.get("usage", {})
            if usage_data:
                usage = ChatUsage(
                    prompt_tokens=usage_data.get("prompt_tokens", 0),
                    completion_tokens=usage_data.get("completion_tokens", 0),
                    total_tokens=usage_data.get("total_tokens", 0)
                )
        else:
            # 尝试其他格式
            api_logger.warning(f"扣子响应解析：未找到choices字段，响应数据: {json.dumps(response_data, ensure_ascii=False)[:500]}")
            # 尝试直接获取content字段
            if "content" in response_data:
                content = str(response_data["content"])
        
        if not content:
            api_logger.warning(f"扣子响应解析：无法提取content，响应数据: {json.dumps(response_data, ensure_ascii=False)[:500]}")
        
        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now()
        )
    
    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        """解析流式响应块 - 扣子API格式（类似OpenAI格式）"""
        choices = chunk_data.get("choices", [])
        if not choices:
            return None
        
        choice = choices[0]
        delta = choice.get("delta", {})
        content = delta.get("content", "")
        finish_reason = choice.get("finish_reason")
        
        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now()
        )


class GeminiClient(BaseLLMClient):
    """Google Gemini 客户端"""

    # 经代理访问 Google API 时 TLS 握手可能较慢，配置超时过短易导致 EndOfStream/CancelledError
    MIN_TIMEOUT = 180

    def __init__(self, config: LLMConfig):
        super().__init__(config)
        if config.timeout < self.MIN_TIMEOUT:
            self._timeout = httpx.Timeout(self.MIN_TIMEOUT)
            api_logger.info(
                f"Gemini 配置超时为 {config.timeout}s，已提升至 {self.MIN_TIMEOUT}s 以避免代理/TLS 握手超时"
            )

    def _get_stream_api_url(self) -> str:
        """流式请求使用 streamGenerateContent 端点"""
        base = (self.config.api_base or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        return f"{base}/models/{self.model}:streamGenerateContent"

    def _get_headers(self) -> Dict[str, str]:
        """Gemini 使用 x-goog-api-key，不用 Bearer"""
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.config.api_key,
        }

    def _get_api_url(self) -> str:
        base = (self.config.api_base or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        return f"{base}/models/{self.model}:generateContent"

    def _build_request_data(self, request: ChatRequest) -> Dict[str, Any]:
        """将 ChatRequest 转为 Gemini contents + generationConfig"""
        contents: List[Dict[str, Any]] = []
        system_instruction: Optional[Dict[str, Any]] = None

        for msg in request.messages:
            if msg.role == MessageRole.SYSTEM:
                system_instruction = {"parts": [{"text": msg.content}]}
            elif msg.role == MessageRole.USER:
                contents.append({"role": "user", "parts": [{"text": msg.content}]})
            elif msg.role == MessageRole.ASSISTANT:
                contents.append({"role": "model", "parts": [{"text": msg.content}]})

        # Gemini 要求 user/model 交替，且首条为 user；若仅有 system 无 user 则补一条空 user
        if not contents and system_instruction:
            contents.append({"role": "user", "parts": [{"text": ""}]})
        elif contents and contents[0].get("role") != "user":
            # 若第一条是 model，前面补一条 user（不应常见）
            contents.insert(0, {"role": "user", "parts": [{"text": ""}]})

        body: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature or self.config.temperature,
                "maxOutputTokens": request.max_tokens or self.config.max_tokens,
                "topP": request.top_p or self.config.top_p,
            },
        }
        if system_instruction is not None:
            body["systemInstruction"] = system_instruction

        return {k: v for k, v in body.items() if v is not None}

    def _parse_response(self, response_data: Dict[str, Any], request_id: str, response_time: float) -> ChatResponse:
        """解析 Gemini generateContent 响应：candidates[0].content.parts[0].text"""
        if "error" in response_data:
            err = response_data["error"]
            raise LLMClientError(
                err.get("message", "Unknown error"),
                error_code=str(err.get("code", "")),
                provider=self.provider.value,
            )

        candidates = response_data.get("candidates", [])
        if not candidates:
            prompt_feedback = response_data.get("promptFeedback", {})
            block_reason = prompt_feedback.get("blockReason")
            if block_reason:
                raise LLMClientError(
                    f"Gemini 拒绝生成: {block_reason}",
                    provider=self.provider.value,
                )
            raise ValueError("Gemini 响应无 candidates")

        c0 = candidates[0]
        content_obj = c0.get("content", {})
        parts = content_obj.get("parts", [])
        content = parts[0].get("text", "") if parts else ""

        usage_data = response_data.get("usageMetadata", {})
        usage = None
        if usage_data:
            usage = ChatUsage(
                prompt_tokens=usage_data.get("promptTokenCount", 0),
                completion_tokens=usage_data.get("candidatesTokenCount", 0),
                total_tokens=usage_data.get("totalTokenCount", 0),
            )

        return ChatResponse(
            content=content,
            model_used=self.model,
            provider_used=self.provider,
            usage=usage,
            response_time=response_time,
            request_id=request_id,
            timestamp=datetime.now(),
        )

    def _parse_stream_chunk(self, chunk_data: Dict[str, Any], request_id: str) -> Optional[ChatStreamChunk]:
        """解析 Gemini 流式块：candidates[0].content.parts[0].text, finishReason"""
        if "error" in chunk_data:
            err = chunk_data["error"]
            raise LLMClientError(
                err.get("message", "Unknown error"),
                error_code=str(err.get("code", "")),
                provider=self.provider.value,
            )

        candidates = chunk_data.get("candidates", [])
        content = ""
        finish_reason = None
        usage = None

        if candidates:
            c0 = candidates[0]
            finish_reason = c0.get("finishReason")
            content_obj = c0.get("content", {})
            parts = content_obj.get("parts", [])
            if parts and "text" in parts[0]:
                content = parts[0]["text"]

        usage_meta = chunk_data.get("usageMetadata", {})
        if usage_meta and finish_reason:
            usage = ChatUsage(
                prompt_tokens=usage_meta.get("promptTokenCount", 0),
                completion_tokens=usage_meta.get("candidatesTokenCount", 0),
                total_tokens=usage_meta.get("totalTokenCount", 0),
            )

        return ChatStreamChunk(
            content=content,
            finished=finish_reason is not None,
            model_used=self.model,
            provider_used=self.provider,
            request_id=request_id,
            timestamp=datetime.now(),
            usage=usage,
        )

    async def chat_stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk, None]:
        """Gemini 流式请求使用 streamGenerateContent 端点，请求体不含 stream 字段"""
        request_id = str(uuid.uuid4())
        estimated_tokens = sum(len(msg.content) // 4 for msg in request.messages)
        try:
            self._check_rate_limit(estimated_tokens)
            request_data = self._build_request_data(request)
            stream_url = self._get_stream_api_url()
            async with self._create_async_client().stream("POST", stream_url, json=request_data) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.strip():
                        if line.startswith("data: "):
                            line = line[6:]
                        if line.strip() == "[DONE]":
                            break
                        try:
                            chunk_data = json.loads(line)
                            chunk = self._parse_stream_chunk(chunk_data, request_id)
                            if chunk:
                                yield chunk
                                if chunk.finished and chunk.usage:
                                    self._record_token_usage(chunk.usage.total_tokens)
                        except json.JSONDecodeError:
                            continue
            api_logger.info(f"Gemini流式响应完成: {request_id}")
        except Exception as e:
            error_msg = str(e)
            api_logger.error(f"Gemini流式请求失败: {request_id}, 错误: {error_msg}")
            if isinstance(e, (RateLimitError, LLMClientError)):
                raise
            raise LLMClientError(f"流式请求失败: {error_msg}", provider=self.provider.value)


class LLMClientFactory:
    """LLM客户端工厂"""
    
    _client_map = {
        LLMProvider.OPENAI: OpenAIClient,
        LLMProvider.DEEPSEEK: DeepSeekClient,
        LLMProvider.KIMI: KimiClient,
        LLMProvider.QWEN: QwenClient,
        LLMProvider.ZHIPU: ZhipuClient,
        LLMProvider.BAICHUAN: OpenAIClient,  # 兼容OpenAI格式
        LLMProvider.BAILIAN: BailianClient,  # 阿里云百炼
        LLMProvider.COZE: CozeClient,  # 扣子
        LLMProvider.GOOGLE: GeminiClient,  # Google Gemini
        LLMProvider.CUSTOM: OpenAIClient,    # 默认使用OpenAI格式
    }
    
    @classmethod
    def create_client(cls, config: LLMConfig) -> BaseLLMClient:
        """创建LLM客户端"""
        client_class = cls._client_map.get(config.provider)
        if not client_class:
            raise ValueError(f"不支持的LLM服务商: {config.provider}")
        
        return client_class(config)
    
    @classmethod
    def get_supported_providers(cls) -> List[LLMProvider]:
        """获取支持的服务商列表"""
        return list(cls._client_map.keys())


# 全局客户端管理器
class LLMClientManager:
    """LLM客户端管理器"""
    
    def __init__(self):
        self._clients: Dict[int, BaseLLMClient] = {}
    
    def add_client(self, config_id: int, config: LLMConfig) -> BaseLLMClient:
        """添加客户端"""
        client = LLMClientFactory.create_client(config)
        self._clients[config_id] = client
        return client
    
    def get_client(self, config_id: int) -> Optional[BaseLLMClient]:
        """获取客户端"""
        return self._clients.get(config_id)
    
    def remove_client(self, config_id: int):
        """移除客户端"""
        client = self._clients.pop(config_id, None)
        if client:
            asyncio.create_task(client.close())
    
    async def close_all(self):
        """关闭所有客户端"""
        for client in self._clients.values():
            await client.close()
        self._clients.clear()
    
    def get_all_clients(self) -> Dict[int, BaseLLMClient]:
        """获取所有客户端"""
        return self._clients.copy()


# 全局实例
llm_client_manager = LLMClientManager()