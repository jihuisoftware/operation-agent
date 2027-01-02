"""Short, evidence-linked advice for the platform card, separate from trial outcomes."""

import re

STYLE = (
    "summary 用两三句简体中文、约 60 至 100 字，直接说这个平台对当前主题值不值得尝试、"
    "依据是什么、下一步具体做什么。像跟店主聊天，少用术语，不写标题、列表、链接、字段名或来源编号。"
    "只依据给出的公开资料，不把个别例子当成普遍趋势，不猜测流量、转化或官方规则。"
    "拿不准就说清缺什么、先核实什么，不替用户决定入驻或发布。不要输出 analytics、trial_subjects 等内部名称。"
)

REVIEW = (
    "每次都要复核该平台的总结。previous_summary 是旧总结，previous_findings 和 previous_unknowns "
    "是过去的观察和疑问，仅供比较。根据本轮 sources 判断受众、内容方向、风险或下一步有没有实质变化。"
    "若旧总结仍然适用，返回 summary_action 为 keep，不要同义改写。"
    "没有旧总结或判断需调整时，返回 summary_action 为 update、完整新总结 summary、"
    "以及 summary_source_ids 数组（引用本轮 findings 中支持总结的 1 到 3 个 source_id）。"
    "若没有可用证据则返回 summary_action 为 insufficient，不编造结论。"
    "summary_action、summary、summary_source_ids 与 findings 同级，放在返回对象的最外层。"
    + STYLE
)


def select_evidence(related, day, query, run_id):
    """Give fresh pages room even when older titles rank higher for the topic."""
    from .operator_evidence import passages

    def fresh(source):
        return source.get("run_id") == run_id if run_id else source.get("day") == day

    new = passages([s for s in related if fresh(s)], day, query, limit=4)
    included = {item["id"] for item in new}
    return new + passages(
        [s for s in related if s["id"] not in included], day, query, limit=8 - len(new)
    )


def context(row, evidence):
    visible = {source["id"] for source in evidence}
    prior = [
        {key: item[key] for key in ("type", "text", "day", "source_id")}
        for item in row.get("findings", [])
        if item["source_id"] in visible
    ]
    return {
        "previous_summary": row.get("summary", ""),
        "previous_findings": prior[:8],
        "previous_unknowns": row.get("unknowns", [])[:6],
    }


def summary_fields(raw, day, sources):
    if not isinstance(raw, str):
        return {}
    text = " ".join(raw.split())
    if not re.search(r"[一-鿿]", text) or len(text) > 140:
        return {}
    if re.search(
        r"https?://|[a-zA-Z]+_[a-zA-Z]+|[a-fA-F0-9]{32,}|[{}]|analytics",
        text,
        re.IGNORECASE,
    ):
        return {}
    return {
        "summary": text,
        "summary_updated": day,
        "summary_reviewed": day,
        "summary_source_ids": list(sources),
        "summary_urls": list(dict.fromkeys(url for url in sources.values() if url)),
    }


def review(row, result, findings, day):
    previous = row.get("summary")
    action = result.get("summary_action")
    if action == "keep" and previous:
        return {"summary_reviewed": day}
    if action != "update":
        return {}
    ids = result.get("summary_source_ids")
    allowed = {item["source_id"]: item["url"] for item in findings}
    if not isinstance(ids, list) or not 1 <= len(ids) <= 3:
        return {}
    if not all(isinstance(key, str) and key in allowed for key in ids):
        return {}
    fields = summary_fields(
        result.get("summary"), day, {key: allowed[key] for key in ids}
    )
    if previous and fields.get("summary") == previous:
        fields["summary_updated"] = row["summary_updated"]
    return fields


def saved_findings(store, policy, row, day):
    """Keep the original platform's citations, excluding withdrawn or unavailable sources."""
    from .source_library import available_sources

    sources = available_sources(store, policy, day, include_history=True)
    return supported_findings(sources, policy, row, day)


def supported_findings(sources, policy, row, day):
    from .operator_evidence import passages

    findings = row.get("findings", [])
    ids = {item["source_id"] for item in findings}
    sources = [s for s in sources if s["id"] in ids]
    public = {
        s["id"]: s["url"]
        for s in passages(sources, day, policy["topic"], limit=len(ids))
    }
    return [item for item in findings if public.get(item["source_id"]) == item["url"]]


def summarize_findings(store, policy, row, findings, day):
    """One short, budgeted repair. Resolve numeric references locally, never guess a citation."""
    from .model import generate
    from .model_budget import remaining_calls
    from .model_errors import ModelOutputError, ModelServiceUnavailable

    if not findings or remaining_calls(store, policy, day) <= 0:
        return {}
    observations = [
        {"number": n, "type": f["type"], "text": f["text"], "day": f["day"]}
        for n, f in enumerate(findings[:12], 1)
    ]
    try:
        result = generate(
            store,
            policy,
            day,
            "只根据本平台已核验来源的观察写平台总结。返回 JSON 对象，只含 summary 字符串和 references 数组。"
            "references 填一至三个支持总结的观察编号（数字，从 1 开始）。资料不足时两项留空。"
            + STYLE,
            {
                "platform": row["platform"],
                "platform_name": row["name"],
                "topic": policy["topic"],
                "goal": policy["goal"],
                "observations": observations,
            },
        )
    except (ModelOutputError, ModelServiceUnavailable) as exc:
        store.event(
            "platform_summary_unavailable",
            {"day": day, "platform": row["platform"], "reason": type(exc).__name__},
        )
        return {}
    refs = result.get("references")
    if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
        return {}
    if not all(type(n) is int and 1 <= n <= len(observations) for n in refs):
        return {}
    cited = [findings[n - 1] for n in refs]
    return summary_fields(
        result.get("summary"), day, {f["source_id"]: f["url"] for f in cited}
    )
