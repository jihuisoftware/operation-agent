"""Bounded correction of manuscript outlines and text review results."""
import json

from .model_budget import remaining_calls
from .model_diagnostics import text_evidence
from .model_errors import ModelOutputError, TECHNICAL_ERRORS
from .model_trace import redact


def _validate(store, stage, attempt, request, reason, validate):
    previous = getattr(store, "last_budget_id", None)
    value = request(reason)
    identity = getattr(store, "last_budget_id", None)
    try:
        return validate(value)
    except ModelOutputError as exc:
        # Decode failures already have raw model diagnostics. Here JSON was valid
        # but the returned fields violated the current stage's contract.
        safe = redact({k: v for k, v in value.items() if k not in ("reasoning", "reasoning_content", "thinking")})
        evidence = text_evidence(json.dumps(safe, ensure_ascii=False))
        if identity and identity != previous:
            evidence["budget_id"] = identity
        store.event("writing_output_error", {"stage": stage, "attempt": attempt, "error": str(exc), **evidence})
        raise


def checked(store, policy, day, stage, request, validate, *, allow_retry=True):
    try:
        return _validate(store, stage, 1, request, None, validate)
    except ModelOutputError as exc:
        from .review_quality import diagnose
        diagnose(store, stage, 1, exc)
        if not allow_retry or remaining_calls(store, policy, day) < 1:
            raise
        reason = str(exc)
    label = "策划提纲" if stage == "writing_outline" else "文本审核"
    store.progress(f"{label}返回格式异常，正在重新请求一次", {"stage": stage, "error": reason})
    try:
        return _validate(store, stage, 2, request, reason, validate)
    except TECHNICAL_ERRORS as exc:
        # A daily review already spent its single retry, including transport errors.
        if isinstance(exc, ModelOutputError):
            diagnose(store, stage, 2, exc)
        exc.writing_retry_used = True
        raise


def review_result(result):
    if type(result.get("pass")) is not bool:
        raise ModelOutputError("质量检查没有返回明确的通过或不通过结论")
    issues = result.get("issues", [])
    if not isinstance(issues, list) or any(not isinstance(issue, dict) for issue in issues):
        raise ModelOutputError("质量检查的问题列表格式无效，保留草稿等待复检")
    if issues:
        result["pass"] = False
    return result
