"""Investigate one public knowledge gap per topic and day using existing budgets."""

import base64
from datetime import date, timedelta
from io import BytesIO
import json
import re

from PIL import Image

from .business_run import active
from .operator_memory import identity, records, save
from .policy import now_iso

RESEARCH = {
    "专业知识": ("专业指南 研究报告 标准", "资深从业者 访谈 案例复盘"),
    "受众需求": ("用户体验 论坛 常见问题", "行业服务案例 顾客反馈"),
    "视觉风格": ("摄影师 构图 自然光 作品解析", "设计师 平面设计 字体 色彩 案例"),
    "平台特点": ("创作者规则 运营案例", "内容社区 创作者 真实使用体验"),
}


def queue(store, day, gaps, source_ids):
    """Model suggestions select an approved research category. Search terms come from the topic."""
    if not isinstance(gaps, list):
        return
    business = store.scope["business_id"]
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        for item in gaps[:3]:
            if not isinstance(item, dict):
                continue
            category = str(item.get("category"))
            question = item.get("question")
            if (
                category not in RESEARCH
                or not isinstance(question, str)
                or not question.strip()
            ):
                continue
            source = str(item.get("source_id"))
            if source not in source_ids:
                continue
            key = identity("gap", store.scope["id"], category, source)
            if db.execute(
                "SELECT 1 FROM resources WHERE business_id=? AND kind='gap' AND id=?",
                (business, key),
            ).fetchone():
                continue
            save(
                db,
                business,
                "gap",
                {
                    "id": key,
                    "day": day,
                    "topic_id": store.scope["id"],
                    "category": category,
                    "question": question.strip()[:240],
                    "source_id": source,
                    "status": "pending",
                },
            )


def choose(store, policy, day):
    from .collection_ledger import budget
    from .model_budget import remaining_calls

    with store.connection() as db:
        if db.execute(
            "SELECT 1 FROM runs WHERE day=? AND stage='learn'", (day,)
        ).fetchone():
            return None
        prior = db.execute(
            "SELECT data FROM objects WHERE kind='learning_result' ORDER BY created DESC LIMIT 1"
        ).fetchone()
    if (
        budget(store, day) >= policy["limits"]["source"]
        or remaining_calls(store, policy, day) <= 0
    ):
        return None
    with store.workspace.connection() as db:
        gaps = records(db, store.scope["business_id"], "gap")
    for gap in reversed(gaps):
        if (
            gap["topic_id"] == store.scope["id"]
            and gap["status"] == "pending"
            and gap.get("retry_on", "") <= day
        ):
            return gap
    # Cold starts and sparse evidence should also get a chance to learn.
    if prior:
        prior = json.loads(prior[0])
        if (date.fromisoformat(day) - date.fromisoformat(prior["day"])).days < 3:
            return None
        categories = list(RESEARCH)
        category = categories[
            (categories.index(prior["category"]) + 1) % len(categories)
        ]
    else:
        category = "专业知识"
    return {
        "id": identity(store.scope["id"], day, category),
        "category": category,
        "question": f"关于{policy['topic']}，哪些{category}经验值得验证？",
    }


def examples(store, sources):
    from .source_media import directory

    parts = []
    for source in sources:
        for entry in source.get("images", []):
            key = entry.get("id", "")
            if entry.get("state") != "saved" or not re.fullmatch("[a-f0-9]{64}", key):
                continue
            path = directory(store) / key
            if not path.is_file() or path.is_symlink():
                continue
            try:
                with Image.open(path) as picture:
                    picture.thumbnail((480, 640))
                    output = BytesIO()
                    picture.convert("RGB").save(output, format="JPEG", quality=85)
            except (ValueError, OSError, Image.DecompressionBombError):
                continue
            uri = (
                "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()
            )
            parts.extend(
                [
                    {"type": "text", "text": "参考图来源 " + source["id"]},
                    {"type": "image_url", "image_url": {"url": uri}},
                ]
            )
            break
        if len(parts) >= 4:
            break
    return parts


def learn(store, policy, day):
    from .collection import collect
    from .operator_evidence import passages
    from .model import generate
    from .source_library import available_sources

    gap = store.learning_gap
    previous = store.run_options
    from .learning.evidence import query_terms

    focus = query_terms(policy, gap["question"])
    queries = [focus + " " + term for term in RESEARCH[gap["category"]]]
    store.run_options = {
        **(previous or {}),
        "learning_queries": queries,
        "query_limit": 2,
        "read_limit": 3,
    }
    try:
        collect(store, policy, day)
    finally:
        store.run_options = previous
    sources = [
        s
        for s in available_sources(store, policy, day, include_history=True)
        if s.get("visibility", "public") == "public"
        and not s.get("debug_id")
        and any(o.get("query") in queries for o in s.get("origins", []))
    ]
    evidence = passages(sources, day, gap["question"], limit=6)
    by_id = {r["id"]: r for r in evidence}
    if not evidence:
        return finish(store, day, gap, [], "未找到可引用的公开资料，保留问题")
    pictures = (
        examples(store, [s for s in sources if s["id"] in by_id])
        if gap["category"] == "视觉风格"
        else []
    )
    result = generate(
        store,
        policy,
        day,
        "分别列明来自平台规则、站内样本和用户体验的依据，论坛个人体验不代表平台政策。"
        "根据资料研究问题，比较专业来源与从业者案例的条件和分歧。只从实际提供的图片分析构图、留白和色彩。"
        "切勿模仿原作或把他人经历当成品牌事实。返回 JSON，findings 每项含 statement、source_ids、"
        "conditions、counterexample、experiment。证据不足返回空数组。",
        {
            "question": gap["question"],
            "sources": evidence,
            "reference_passages": [
                {k: r[k] for k in ("id", "title", "section")} for r in evidence
            ],
            "goal": policy["goal"],
            "category": gap["category"],
        },
        image_parts=pictures,
    )
    if not isinstance(result.get("findings"), list):
        raise ValueError("研读结论格式无效")
    findings = []
    for row in result.get("findings", [])[:4]:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("statement"), str)
            or not row["statement"].strip()
        ):
            continue
        refs = row.get("source_ids")
        if (
            not isinstance(refs, list)
            or not refs
            or any(not isinstance(k, str) or k not in by_id for k in refs)
        ):
            continue
        findings.append(
            {
                "statement": row["statement"][:600],
                "evidence": [
                    {k: by_id[key][k] for k in ("id", "title", "url", "section", "day")}
                    for key in refs[:4]
                ],
                **{
                    k: str(row.get(k) or "")[:300]
                    for k in ("conditions", "counterexample", "experiment")
                },
            }
        )
    return finish(store, day, gap, findings, "证据不足，继续观察")


def finish(store, day, gap, findings, empty):
    from .store import encoded

    business = store.scope["business_id"]
    category = {"专业知识": "行业知识", "受众需求": "受众反馈"}.get(
        gap["category"], gap["category"]
    )
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            raise ValueError("业务已切换")
        for finding in findings:
            key = identity("learn", store.scope["id"], finding["statement"])
            data = {
                **finding,
                "id": key,
                "topic_id": store.scope["id"],
                "platform": "",
                "assets": [],
                "revision": 1,
                "category": category,
                "status": "observing",
                "created": now_iso(),
                "question_origin": gap["question"],
                "suggested_experiment": finding["experiment"],
            }
            data.pop("experiment")
            inserted = db.execute(
                "INSERT OR IGNORE INTO directory.resources VALUES (?,'experience',?,?,?)",
                (business, key, encoded(data), now_iso()),
            )
            if inserted.rowcount:
                from .learning.evidence import request_review

                request_review(store, db, day, data)
        if findings:
            db.execute(
                "UPDATE directory.resources SET data=json_set(data,'$.status','studied') "
                "WHERE business_id=? AND kind='gap' AND id=?",
                (business, gap["id"]),
            )
        elif gap.get("status") == "pending":
            gap = {
                **gap,
                "retry_on": (date.fromisoformat(day) + timedelta(days=3)).isoformat(),
            }
            save(db, business, "gap", gap)
        result = {
            **gap,
            "day": day,
            "count": len(findings),
            "run_id": store.current_run_id,
        }
        db.execute(
            "INSERT OR IGNORE INTO objects VALUES (?,'learning_result',?,?)",
            ("learning:" + day, encoded(result), now_iso()),
        )
    return f"研读完成，留下 {len(findings)} 条可验证经验" if findings else empty


def allocate_reads(store, policy, day, entries):
    """Keep ordinary collection first and leave a bounded share for approved investigations."""
    from .collection_ledger import budget

    store.read_allocations = {}
    stages = {stage for when, stage, _ in entries if when == day}
    remaining = max(0, policy["limits"]["source"] - budget(store, day))
    if "research" not in stages or remaining < 2:
        return
    caps = {"platform_study": 4, "learn": 3, "browse": 2}
    reserve = min(
        remaining // 2, sum(value for key, value in caps.items() if key in stages)
    )
    if not reserve:
        return
    store.read_allocations["research"] = remaining - reserve
    for stage, cap in caps.items():
        if stage in stages:
            amount = min(cap, reserve)
            store.read_allocations[stage] = amount
            reserve -= amount
