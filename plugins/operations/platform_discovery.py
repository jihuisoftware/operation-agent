"""Discover platform candidates from collected evidence; enrollment remains explicit."""

import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import platform_evidence
from .business_run import active
from .login_status import PLATFORMS
from .operator_memory import identity, records, save
from .platform_summary import (
    REVIEW,
    context,
    review,
    select_evidence,
    supported_findings,
    summarize_findings,
    summary_fields,
)
from .policy import local_day, now_iso

KNOWN = {
    urlsplit(url).hostname.removeprefix("www."): (key, name)
    for key, name, url in PLATFORMS
}


def transition(row, action, day):
    if (
        action == "renew"
        and row["status"] == "trial"
        and (row.get("awaiting_renewal") or row["review_on"] <= day)
    ):
        row.update(
            awaiting_renewal=False,
            review_on=(date.fromisoformat(day) + timedelta(days=7)).isoformat(),
        )
        return
    if (
        action == "manual"
        and row["status"] == "awaiting_login"
        and "收件" not in row["capabilities"]
    ):
        row.update(
            status="trial",
            account="人工发布",
            awaiting_renewal=False,
            started=now_iso(),
            review_on=(date.fromisoformat(day) + timedelta(days=7)).isoformat(),
        )
        return
    if action == "research" and row["status"] in (
        "candidate",
        "awaiting_login",
        "trial",
    ):
        row["research_requested"] = True
        return
    allowed = {
        ("candidate", "enroll"): "awaiting_login",
        ("account_changed", "enroll"): "awaiting_login",
        ("account_changed", "stop"): "ended",
        ("candidate", "ignore"): "ignored",
        ("ignored", "restore"): "candidate",
        ("trial", "stop"): "ended",
        ("awaiting_login", "stop"): "ended",
        ("ended", "restore"): "candidate",
    }
    state = allowed.get((row["status"], action))
    if not state:
        raise ValueError("当前平台状态不允许此操作")
    row["status"] = state


def discover(store, day, findings, sources):
    if not store.workspace:
        return
    by_id = {s["id"]: s for s in sources}
    policy = store.policy()[1]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        for item in findings[:5]:
            if not isinstance(item, dict):
                continue
            source = by_id.get(str(item.get("source_id")))
            url = item.get("url")
            if (
                not source
                or not isinstance(url, str)
                or not re.fullmatch(r"https://[\w.-]+(?:/[^\s]*)?", url)
            ):
                continue
            if url not in [
                source.get("url"),
                *re.findall(
                    r"https://[a-zA-Z0-9./_%?=&-]+", str(source.get("text", ""))
                ),
            ]:
                continue
            host = urlsplit(url).hostname.removeprefix("www.")
            platform, name = next(
                (v for k, v in KNOWN.items() if host == k or host.endswith("." + k)),
                (host, host),
            )
            key = identity("platform", platform)
            existing = db.execute(
                "SELECT 1 FROM resources WHERE business_id=? AND kind='candidate' AND id=?",
                (store.scope["business_id"], key),
            ).fetchone()
            if (
                existing
                or not isinstance(item.get("reason"), str)
                or not item["reason"].strip()
            ):
                continue
            origin = platform_evidence.edition(db, policy, day, source["id"])
            if "organization_id" in source and (not origin or source["organization_id"] != origin.signature):
                continue
            summary = summary_fields(item.get("summary"), day, {source["id"]: source.get("url")})
            if summary and origin:
                summary["summary_editions"] = {source["id"]: origin.stamp}
            save(
                db,
                store.scope["business_id"],
                "candidate",
                {
                    "id": key,
                    "platform": platform,
                    "name": name,
                    "url": url,
                    "reason": item["reason"][:600],
                    **summary,
                    **({"discovery_edition": origin.stamp} if origin else {}),
                    "trial_task": str(item.get("trial_task") or "准备一篇平台样稿")[
                        :400
                    ],
                    "audience": str(item.get("audience") or "待验证")[:250],
                    "metric": str(item.get("metric") or "优先观察有效互动和回访")[:250],
                    "replaces": str(item.get("replaces") or "使用当天原有写稿额度")[
                        :250
                    ],
                    "effort": str(item.get("effort") or "准备一篇样稿")[:250],
                    "source_id": source["id"],
                    "source_url": source.get("url"),
                    "topic_id": store.scope["id"],
                    "status": "candidate",
                    "revision": 1,
                    "discovered": day,
                    "capabilities": capabilities(platform),
                },
            )


def login_ready(store, platform, account):
    if not store.workspace or not account:
        return
    day = local_day(store.policy()[1])
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        for row in records(db, store.scope["business_id"], "candidate"):
            if row["platform"] != platform:
                continue
            if row["status"] == "trial" and row["account"] not in (account, "人工发布"):
                row.update(status="account_changed", revision=row["revision"] + 1)
                save(db, store.scope["business_id"], "candidate", row)
            elif row["status"] == "awaiting_login":
                row.update(
                    status="trial",
                    account=account,
                    awaiting_renewal=False,
                    started=now_iso(),
                    revision=row["revision"] + 1,
                    review_on=(date.fromisoformat(day) + timedelta(days=7)).isoformat(),
                )
                save(db, store.scope["business_id"], "candidate", row)


def capabilities(platform):
    if platform == "weibo":
        return ["手动收件", "定时收件需授权"]
    return [
        "研究",
        "拟稿",
        *{
            "xiaohongshu": ["收件", "回复", "评论", "发布", "私信需逐条确认并核对会话"],
            "zhihu": ["收件", "回复"],
        }.get(platform, ["手动收件", "定时收件需授权"]),
    ]


def research_slot(store, day):
    from .collection_ledger import budget

    if budget(store, day) >= store.policy()[1]["limits"]["source"]:
        return None
    with store.connection() as db:
        if db.execute(
            "SELECT 1 FROM runs WHERE day=? AND stage='platform_study'", (day,)
        ).fetchone():
            return None
        # A failed or skipped backfill also consumes its one automatic attempt.
        attempted = {
            r[0]
            for r in db.execute(
                "SELECT slot FROM runs WHERE stage='platform_study' AND slot LIKE 'operator:platform_study:summary:%'"
            )
        }
    with store.workspace.connection() as db:
        rows = records(db, store.scope["business_id"], "candidate")
    backfill = None
    for row in sorted(
        rows, key=lambda r: (not r.get("research_requested"), r["discovered"])
    ):
        if row["topic_id"] != store.scope["id"] or row["status"] not in (
            "candidate",
            "awaiting_login",
            "trial",
        ):
            continue
        stale = (
            row["status"] == "trial"
            and row.get("researched", "")
            <= (date.fromisoformat(day) - timedelta(days=7)).isoformat()
        )
        if row.get("research_requested") or not row.get("researched") or stale:
            return (day, "platform_study", "operator:platform_study:" + row["id"])
        if not backfill and not row.get("summary") and not row.get("summary_status"):
            slot = "operator:platform_study:summary:" + row["id"]
            if slot not in attempted:
                backfill = (day, "platform_study", slot)
    return backfill


def _study_inputs(store, policy, row, day, host=None):
    from .source_library import available_sources

    proof = platform_evidence.Review(policy, day)
    with store.connection() as db:
        db.execute("BEGIN")
        _check_research(store, db, row, proof)
        row = platform_evidence.project(db, policy, day, row, internal=True)
        sources = available_sources(store, policy, day, include_history=True, db=db)
        if host is None:
            findings = supported_findings(sources, policy, row, day)
            for item in findings[:12]:
                proof.include(db, item["source_id"])
            return row, findings, proof
        related = [
            s for s in sources
            if host in (s.get("url") or "")
            or row["name"] in s.get("text", "")
            or any(host in origin.get("query", "") for origin in s.get("origins", []))
        ]
        evidence = select_evidence(related, day, policy["topic"] + " " + row["name"], store.current_run_id)
        proof.shown = {s["id"] for s in evidence}
        for key in proof.shown.union(row.get("summary_source_ids", []), row.get("question_editions", {})):
            proof.include(db, key)
        return row, evidence, proof


def research(store, policy, day):
    from .collection import collect
    from .model import generate
    from .outcomes import StageSkipped

    key = store.daily_slot.split(":")[-1]
    business = store.scope["business_id"]
    with store.workspace.connection() as db:
        row = next(
            (r for r in records(db, business, "candidate") if r["id"] == key), None
        )
    if (
        not row
        or row["status"] not in ("candidate", "awaiting_login", "trial")
        or row["topic_id"] != store.scope["id"]
    ):
        raise StageSkipped("候选平台已变化")
    if store.daily_slot.startswith("operator:platform_study:summary:") and row.get(
        "findings"
    ):
        if row.get("summary") or row.get("research_requested"):
            raise StageSkipped("平台总结或研究请求已变化")
        row, findings, proof = _study_inputs(store, policy, row, day)
        if not findings:
            raise StageSkipped("未取得仍可引用的平台资料，未生成总结")
        summary = summarize_findings(store, policy, row, findings, day)
        _save_research(store, row, proof, summary)
        if not summary:
            raise StageSkipped("已有研究发现，本次未取得有效总结")
        return f"已根据已有研究发现补充{row['name']}总结"
    host = urlsplit(row["url"]).hostname.removeprefix("www.")
    previous = store.run_options
    store.run_options = {
        **(previous or {}),
        "research_platform": host,
        "read_limit": 4,
        "query_limit": 4,
    }
    try:
        collect(store, policy, day)
    finally:
        store.run_options = previous
    row, evidence, proof = _study_inputs(store, policy, row, day, host)
    if not evidence:
        raise StageSkipped("本轮未取得可引用的平台资料，保留原有判断")
    result = generate(
        store,
        policy,
        day,
        "针对候选平台归纳目标人群、内容形式、互动习惯和规则。只引用提供的来源。"
        "返回 findings 数组，每条含 type（平台规则、实际内容、专业复盘、用户体验）、source_id、text。"
        "平台规则只允许引用官方域名，缺少证据的项目写入 unknowns 字符串数组。"
        f"{REVIEW}",
        {
            "platform": row["platform"],
            "platform_name": row["name"],
            "topic": policy["topic"],
            "goal": policy["goal"],
            "sources": evidence,
            **context(row, evidence),
        },
    )
    findings = _validated_findings(result, evidence, host, day)
    summary = review(row, result, findings, day)
    if (
        not summary
        and not row.get("summary")
        and result.get("summary_action") != "insufficient"
    ):
        with store.connection() as db:
            db.execute("BEGIN")
            _check_research(store, db, row, proof)
        summary = summarize_findings(store, policy, row, findings, day)
    _save_research(store, row, proof, summary, findings, result)
    detail = f"完成{row['name']}研读，整理了 {len(findings)} 条带出处的观察"
    return detail if summary else detail + "，本轮未取得有效总结"


def _check_research(store, db, row, proof):
    from .outcomes import StageSkipped

    current = db.execute("""SELECT json_extract(data,'$.revision') FROM directory.resources
                          WHERE business_id=? AND kind='candidate' AND id=?""",
                         (store.scope["business_id"], row["id"])).fetchone()
    if not active(store, db) or not current or current[0] != row["revision"]:
        raise StageSkipped("研读期间业务或平台决定已变化")
    proof.check(db)


def _save_research(store, row, proof, summary, findings=None, result=None):
    day = proof.day
    business = store.scope["business_id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        _check_research(store, db, row, proof)
        row.pop("research_stale", None)
        if result is not None:
            combined = {}
            for entry in [*findings, *row.get("findings", [])]:
                combined.setdefault((entry["type"], entry["source_id"]), entry)
            row.update(
                researched=day,
                research_requested=False,
                findings=list(combined.values())[:20],
                unknowns=[
                    s[:200]
                    for s in result.get("unknowns", [])[:6]
                    if isinstance(s, str)
                ],
            )
        proof.bind(row, summary, findings)
        row.update(
            revision=row["revision"] + 1,
            summary_attempted=day,
            summary_status="reviewed" if summary else "unavailable",
            **summary,
        )
        save(db, business, "candidate", row)


def _validated_findings(result, evidence, host, day):
    by_id = {s["id"]: s for s in evidence}
    findings = []
    if not isinstance(result.get("findings"), list) or not isinstance(
        result.get("unknowns", []), list
    ):
        raise ValueError("平台研读结果格式无效")
    for finding in result["findings"][:12]:
        if not isinstance(finding, dict):
            continue
        source = by_id.get(str(finding.get("source_id")))
        kind = finding.get("type")
        text = finding.get("text")
        if (
            not source
            or kind not in ("平台规则", "实际内容", "专业复盘", "用户体验")
            or not isinstance(text, str)
            or not text.strip()
        ):
            continue
        if (
            kind == "平台规则"
            and (urlsplit(source["url"]).hostname or "").removeprefix("www.") != host
        ):
            continue
        findings.append(
            {
                "type": kind,
                "source_id": source["id"],
                "url": source["url"],
                "text": text[:400],
                "day": day,
            }
        )
    return findings
