"""User-facing failures after the shared model runtime exhausts its retry/fallback ladder."""
import httpx
from openai import APIConnectionError, APITimeoutError


class ModelServiceUnavailable(RuntimeError):
    """Partial business results remain usable while the provider is unavailable."""

    def __init__(self, message, *, kind="service"):
        super().__init__(message)
        self.kind = kind


class ModelOutputError(ValueError):
    """A received model response cannot be decoded into the requested JSON object."""

    def __init__(self, message, *, diagnostics=None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}


class ModelInputTooLong(ValueError):
    """The assembled request was rejected before dispatch."""


class CoverPluginError(ValueError):
    """The configured designer is unavailable or failed its request contract."""


TECHNICAL_ERRORS = (ModelInputTooLong, ModelOutputError, ModelServiceUnavailable, CoverPluginError,
                    TimeoutError, ConnectionError)


def service_failure(error, *, slept=False):
    status = getattr(error, 'status_code', None)
    messages = {
        408: '模型请求超时（408）',
        429: '模型服务限流或额度不足（429）',
        500: '模型服务内部错误（500）',
        502: '模型服务网关异常（502）',
        503: '模型服务繁忙（503）',
        504: '模型服务响应超时（504）',
    }
    message = messages.get(status)
    kind = "timeout" if status in (408, 504) else "service"
    if status is None and isinstance(error, (APIConnectionError, httpx.TransportError, TimeoutError, ConnectionError)):
        if slept:
            kind, message = "sleep", "模型请求期间系统进入睡眠，连接中断"
        elif isinstance(error, (APITimeoutError, httpx.TimeoutException, TimeoutError)):
            kind, message = "timeout", "模型请求超时"
        else:
            kind, message = "network", "模型服务连接失败"
    if not message:
        return None
    hint = {
        "sleep": "请保持电脑唤醒。",
        "network": "请检查网络或模型服务地址。",
        "timeout": "请稍后重试或切换模型。",
    }.get(kind, "请稍后重试，或在设置中检查/切换模型。")
    return ModelServiceUnavailable(message + '；当前调用未成功，已保留完成的结果。' + hint, kind=kind)
