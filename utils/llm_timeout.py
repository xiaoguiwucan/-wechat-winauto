"""LLM 请求超时推荐值（慢模型需更长等待）。"""

DEFAULT_LLM_TIMEOUT = 30
SLOW_MODEL_MIN_TIMEOUT = 300

# DeepSeek：推理 / V4 Pro 等生成较慢的模型
_SLOW_DEEPSEEK_MARKERS = ("reasoner", "v4-pro", "v4_pro", "deepseek-r1", "-r1")

# Kimi：thinking 系列
_SLOW_KIMI_MARKERS = ("thinking",)


def is_slow_llm_model(provider: str, model: str) -> bool:
    """判断是否为需要更长 HTTP 超时的慢模型。"""
    p = (provider or "").lower()
    m = (model or "").lower()
    if p == "deepseek":
        return any(marker in m for marker in _SLOW_DEEPSEEK_MARKERS)
    if p == "kimi":
        return any(marker in m for marker in _SLOW_KIMI_MARKERS)
    return False


def recommended_timeout(provider: str, model: str, configured: int | None = None) -> int:
    """返回推荐超时（秒）。慢模型在仍为默认值时提升至 SLOW_MODEL_MIN_TIMEOUT。"""
    base = configured if configured is not None else DEFAULT_LLM_TIMEOUT
    if is_slow_llm_model(provider, model) and base <= DEFAULT_LLM_TIMEOUT:
        return SLOW_MODEL_MIN_TIMEOUT
    return base


def effective_http_timeout(provider: str, model: str, configured: int) -> int:
    """运行时实际使用的 HTTP 超时（慢模型不低于 SLOW_MODEL_MIN_TIMEOUT）。"""
    if is_slow_llm_model(provider, model):
        return max(configured, SLOW_MODEL_MIN_TIMEOUT)
    return configured
