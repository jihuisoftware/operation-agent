"""Decode one design proposal. A review must contain only its decision."""
import json
import re


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("封面回复包含重复字段")
        result[key] = value
    return result


def decode_object(raw, *, design=False):
    if not isinstance(raw, str):
        raise ValueError("没有返回文本")
    text = raw.strip().lstrip("\ufeff").strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence[1].strip()
    decoder = json.JSONDecoder(object_pairs_hook=unique_fields)
    start = text.find("{") if design else 0
    if start < 0:
        raise ValueError("缺少设计对象")
    value, end = decoder.raw_decode(text, start)
    # Ignore prose around a proposal, never pick one object out of competing answers.
    extra = text[:start] + text[end:]
    if not isinstance(value, dict) or (extra and (not design or re.search(r'[{}\[\]"]', extra))):
        raise ValueError("需要唯一完整的 JSON 对象")
    return value


def design_response(raw):
    try:
        return decode_object(raw, design=True)
    except ValueError as exc:
        raise ValueError("封面设计回复格式无效，未采用本轮方案") from exc


def final_design_text(result):
    if result.get("error"):
        raise ValueError(str(result["error"]))
    if result.get("failed") or result.get("interrupted"):
        raise ValueError("封面设计任务已中断")
    if result.get("completed") is False:
        # The runtime may return a summary after the one-call turn ran out of budget.
        raise ValueError("封面设计未完成，未采用本轮摘要")
    return result.get("final_response") or ""
