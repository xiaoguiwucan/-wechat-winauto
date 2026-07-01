"""
企业微信图片消息：OpenAI 兼容 chat/completions 多模态识别（不修改 ChatMessage schema）。

通义千问（provider=qwen）使用百炼 Compatible with OpenAI 基址（默认北京
https://dashscope.aliyuncs.com/compatible-mode/v1），与对话用的原生 .../api/v1 不同；
识图请在后台选用 VL 等支持视觉的 model。
"""
from __future__ import annotations

import base64
import json
import re
import logging
from typing import Any, Dict, Optional, Tuple

import httpx

from models.llm_config import LLMConfig
from schemas.llm import LLMProvider

logger = logging.getLogger(__name__)

# 使用 /v1/chat/completions 的提供商（与 utils.llm_client 一致）
_OPENAI_STYLE_PROVIDERS = frozenset(
    {
        LLMProvider.OPENAI,
        LLMProvider.DEEPSEEK,
        LLMProvider.KIMI,
        LLMProvider.QWEN,
        LLMProvider.BAICHUAN,
        LLMProvider.CUSTOM,
    }
)

# 百炼 OpenAI 兼容模式基址（企微识图仅 HTTP，与原生 api/v1 不同）
_QWEN_COMPAT_BASE_BEIJING = "https://dashscope.aliyuncs.com/compatible-mode/v1"
_QWEN_COMPAT_BASE_INTL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
_QWEN_COMPAT_BASE_US = "https://dashscope-us.aliyuncs.com/compatible-mode/v1"


def _chat_completions_url(config: LLMConfig) -> Optional[str]:
    try:
        prov = LLMProvider(str(config.provider or "").lower())
    except ValueError:
        logger.warning("[wecom_image_llm] 未知 provider: %s", config.provider)
        return None
    if prov not in _OPENAI_STYLE_PROVIDERS:
        return None
    raw_base = (config.api_base or "").strip().rstrip("/")
    if prov == LLMProvider.OPENAI:
        base = raw_base or "https://api.openai.com/v1"
    elif prov == LLMProvider.DEEPSEEK:
        base = raw_base or "https://api.deepseek.com/v1"
    elif prov == LLMProvider.KIMI:
        base = raw_base or "https://api.moonshot.cn/v1"
    elif prov == LLMProvider.QWEN:
        # VL 识图须走 compatible-mode；配置为原生 .../api/v1 时改用北京兼容基址（可再按 host 推断新加坡/美东）
        if not raw_base:
            base = _QWEN_COMPAT_BASE_BEIJING
        elif raw_base.endswith("/chat/completions"):
            return raw_base
        elif "/compatible-mode/v1" in raw_base:
            idx = raw_base.index("/compatible-mode/v1") + len("/compatible-mode/v1")
            base = raw_base[:idx]
        elif "dashscope-intl" in raw_base:
            base = _QWEN_COMPAT_BASE_INTL
        elif "dashscope-us" in raw_base:
            base = _QWEN_COMPAT_BASE_US
        else:
            base = _QWEN_COMPAT_BASE_BEIJING
    else:
        # baichuan / custom 必须配置 api_base
        if not raw_base:
            return None
        base = raw_base
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _mime_from_relative_path(relative_path: str) -> str:
    lower = relative_path.lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".jpg") or lower.endswith(".jpeg"):
        return "image/jpeg"
    return "image/png"


def strip_json_fences(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return s
    m = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", s, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return s


def parse_model_json_text_description(raw: str) -> Optional[Tuple[str, str]]:
    """解析模型输出为 (text, description)，失败返回 None。"""
    s = strip_json_fences(raw)
    if not s:
        return None
    try:
        obj = json.loads(s)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    text = obj.get("text", "")
    desc = obj.get("description", "")
    if not isinstance(text, str):
        text = str(text) if text is not None else ""
    if not isinstance(desc, str):
        desc = str(desc) if desc is not None else ""
    return text, desc


def format_wecom_image_content(relative_path: str, text: str, description: str) -> str:
    payload = json.dumps(
        {"text": text, "description": description},
        ensure_ascii=False,
    )
    return f"{relative_path.strip()}\n{payload}"


def parse_wecom_image_recognized_content(content: str) -> Optional[Tuple[str, str, str]]:
    """
    解析「路径\\n{json}」格式。
    返回 (relative_path, text, description) 或 None。
    """
    if not content or not isinstance(content, str):
        return None
    s = content.strip()
    if "\n" not in s:
        return None
    first, rest = s.split("\n", 1)
    first = first.strip()
    rest = rest.strip()
    if not first or not rest:
        return None
    parsed = parse_model_json_text_description(rest)
    if not parsed:
        return None
    text, description = parsed
    return first, text, description


def is_wecom_image_recognized_for_auto_reply(msg_type: int, content: str) -> bool:
    """是否已完成图片识别，可对应用 image_ok 触发自动回复。"""
    if msg_type not in (7, 14, 101, 29, 104):
        return False
    if not content or content.strip() == "[图片]":
        return False
    return parse_wecom_image_recognized_content(content) is not None


def recognize_image_with_openai_compatible_vision(
    config: LLMConfig,
    image_bytes: bytes,
    mime_type: str,
) -> Optional[Tuple[str, str]]:
    """
    同步 HTTP 调用 chat/completions，返回 (text, description) 或 None。
    """
    url = _chat_completions_url(config)
    if not url:
        logger.warning(
            "[wecom_image_llm] 当前 LLM provider 不支持 OpenAI 兼容视觉接口: %s",
            config.provider,
        )
        return None
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    data_url = f"data:{mime_type};base64,{b64}"
    system_prompt = (
        "你是图像理解助手。请根据用户上传的图片完成两项任务：\n"
        "1) 提取图片中出现的所有可读文字（OCR），按阅读顺序输出；若无文字则 text 为空字符串。\n"
        "2) 用中文简要描述图片内容（场景、主体、用途等）。\n"
        "只输出一个 JSON 对象，不要其它说明或 markdown，格式严格为："
        '{"text":"...","description":"..."}'
    )
    user_text = "请分析这张图片并按要求只输出 JSON。"
    body: Dict[str, Any] = {
        "model": config.model,
        "temperature": float(config.temperature or 0.3),
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    },
                ],
            },
        ],
    }
    timeout = float(config.timeout or 120)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {config.api_key}",
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        logger.error("[wecom_image_llm] 请求失败: %s", e, exc_info=True)
        return None
    try:
        choices = data.get("choices") or []
        if not choices:
            logger.warning("[wecom_image_llm] 响应无 choices: %s", data)
            return None
        msg = choices[0].get("message") or {}
        raw_content = msg.get("content")
        if not isinstance(raw_content, str):
            logger.warning("[wecom_image_llm] 非字符串 content: %r", raw_content)
            return None
        parsed = parse_model_json_text_description(raw_content)
        if not parsed:
            logger.warning("[wecom_image_llm] 无法解析 JSON: %s", raw_content[:500])
            return None
        return parsed
    except Exception as e:
        logger.error("[wecom_image_llm] 解析响应失败: %s", e, exc_info=True)
        return None
