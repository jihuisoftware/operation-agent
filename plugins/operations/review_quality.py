"""Bounded visual correction and stage-aware outcomes. Neither authorizes a release."""
import re

from .cover_assessment import COSMETIC, risky
from .model_errors import CoverPluginError, ModelOutputError, TECHNICAL_ERRORS

CORRECT = "上次没有取得有效审核结果。请重看同一实图，按原标准仅返回完整 JSON，简短说明依据，检查字段和引号。"
CLARIFY = "上次把非阻断建议列入必须修复项。请重新核对同一实图，保留所有实质问题。仅审美建议放 suggestions，明确给出 pass 和 issues。"


def generate(store, policy, day, instruction, data, **options):
    from functools import partial
    from agent.auxiliary_client import call_llm
    from . import model
    # The auxiliary client handles providers that reject JSON mode.
    send = partial(call_llm, extra_body={"response_format": {"type": "json_object"}})
    return model.generate(store, policy, day, instruction, data, completion=send, **options)


def contradictory(raw, checked):
    issues = checked.get("issues") or []
    if not issues or checked.get("unrelated_pages") or raw.get("blocked") or raw.get("blockers"):
        return False
    if any(row.get("present") and row.get("severity") == "critical" for row in raw.get("findings", [])):
        return False
    reason = str(raw.get("reason", ""))
    return (not risky(reason) and bool(re.search("非阻断|不影响使用|可选优化|不影响通过", reason))
            and all(COSMETIC.search(issue) and not risky(issue) for issue in issues))


def diagnose(store, stage, attempt, error):
    diagnostic = getattr(error, "diagnostics", {})
    data = {"stage": stage, "attempt": attempt, "type": type(error).__name__}
    if diagnostic.get("finish_reason") == "length":
        data["truncated"] = True
    position = diagnostic.get("parse_error") or {}
    for key in ("raw_line", "raw_column"):
        if type(position.get(key)) is int:
            data[key] = position[key]
    store.event("review_format_error", data)


def verified_visual(store, policy, day, stage, request, validate):
    from .model_budget import remaining_calls
    note = ""
    for attempt in (1, 2):
        try:
            raw = request(note)
            result = validate(raw)
        except (ModelOutputError, CoverPluginError) as exc:
            if isinstance(exc, CoverPluginError) and not re.search("JSON|格式|未返回明确结论", str(exc), re.IGNORECASE):
                raise
            diagnose(store, stage, attempt, exc)
            exc.review_attempts = attempt
            if attempt == 2 or remaining_calls(store, policy, day) < 1:
                raise
            note = CORRECT
        else:
            if attempt == 2 or not contradictory(raw, result) or remaining_calls(store, policy, day) < 1:
                return {**result, "attempts": attempt} if attempt > 1 else result
            note = CLARIFY
        store.event("review_correction", {"stage": stage, "kind": "format" if note == CORRECT else "clarify"})


def assessment(text, visual, settings):
    from .review_scores import score
    if type(text.get("pass")) is not bool:
        return "text", "incomplete"
    issues = text.get("issues") or []
    visual_only = bool(issues) and all(isinstance(i, dict) and i.get("code") == "visual" for i in issues)
    revise = (not text["pass"] or bool(issues)) and not visual_only
    if type(visual.get("pass")) is not bool:
        return "visual", "incomplete"
    image = visual_only or not visual["pass"] or bool(visual.get("issues") or visual.get("unrelated_pages"))
    if settings["mode"] == "score":
        for kind, review in (("text", text), ("visual", visual)):
            number = score(review, kind)
            if number is None and not (revise or image):
                return kind, "incomplete"
            if number is not None and number < settings["threshold"]:
                if kind == "text":
                    revise = True
                else:
                    image = True
    if revise or image:
        return ("combined" if revise and image else "text" if revise else "visual"), "revise"
    return "approval", "manual"


def describe(value, draft, text, visual, settings, stage, error):
    if value["approved"]:
        value.update(stage="approval", outcome="approved")
        return
    if text.get("preflight") and not isinstance(error, TECHNICAL_ERRORS):
        value.update(stage="text", outcome="revise", reason="正文未通过预检，待修订后再制作封面")
        return
    if error is None:
        stage, outcome = assessment(text, visual, settings)
    elif (stage == "cover" and draft.get("cover_error") and not draft.get("cover_technical")
          and not isinstance(error, TECHNICAL_ERRORS)):
        outcome = "revise"
    else:
        outcome = "incomplete"
    value.update(stage=stage, outcome=outcome)
    if stage == "visual":
        value["attempts"] = visual.get("attempts", 1)
        if outcome == "incomplete":
            value["reason"] = "图片检查未完成，暂不发布：" + str(visual.get("reason") or value["reason"])[:300]
    if error:
        value["attempts"] = getattr(error, "review_attempts", 2 if getattr(error, "writing_retry_used", False) else 1)
