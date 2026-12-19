"""Investigate one public knowledge gap per topic and day using existing budgets."""

import base64
from contextlib import nullcontext
from datetime import date, timedelta
from io import BytesIO
import json
import re

from PIL import Image

from .business_run import active
from .learning.retrieval import ANGLES, Focus, previous_attempts
from .operator_memory import identity, records, save
from .policy import now_iso


def queue(store, day, gaps, source_ids, *, transaction=None):
    """Model suggestions select an approved research category. Search terms come from the topic."""
    if not isinstance(gaps, list):
        return
    business = store.scope["business_id"]
    with store.workspace.connection() if transaction is None else nullcontext(transaction) as db:
        if transaction is None:
            db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        for item in gaps[:3]:
            if not isinstance(item, dict):
                continue
            category = str(item.get("category"))
            question = item.get("question")
            if (
                category not in ANGLES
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
        categories = list(ANGLES)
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


def _research(store, policy, day, gap):
    from .learning.research import collect_public, public_sources, MAX_READS
    from .operator_evidence import passages

    focus = Focus(policy, gap)
    queries = focus.queries()
    limit = min(MAX_READS, (store.run_options or {}).get("read_limit", MAX_READS))
    stats = collect_public(store, policy, day, focus, queries, limit)
    sources = public_sources(store, policy, day, queries=queries)
    evidence = passages(sources, day, gap["question"], limit=6, relevance=focus.passage)
    counts = {
        "rounds": int(bool(evidence)),
        "searches": stats.get("searches", 0),
        "attempted": stats.get("attempted", 0),
        "candidates": stats.get("candidates", len(sources)),
        "reads": stats.get("succeeded", len(sources)),
        "relevant": len(evidence),
    }
    if evidence:
        return sources, evidence, counts, ""
    if sources:
        scope = "、".join(focus.platforms)
        reason = f"未找到与{scope}{gap['category']}问题相关的可引用正文"
    elif stats.get("search_errors") and not counts["candidates"]:
        reason = "检索出错，未取得候选资料"
    elif stats.get("failed"):
        reason = "未成功读取正文"
    elif stats.get("used", 0) >= policy["limits"]["source"]:
        reason = "当日读取额度已用完"
    else:
        reason = "未找到可引用的公开资料"
    return sources, evidence, counts, reason


MISSING_EVIDENCE = (
    "目标平台样本",
    "目标人群反馈",
    "可比数据",
    "原始出处",
    "可用图片",
    "本人记录",
    "人工确认",
)


INSTRUCTION = (
    "分别列明来自平台规则、站内样本和用户体验的依据，论坛个人体验不代表平台政策。"
    "根据资料研究问题，比较专业来源与从业者案例的条件和分歧。只从实际提供的图片分析构图、留白和色彩。"
    "切勿模仿原作或把他人经历当成品牌事实。返回 JSON，findings 每项含 statement、source_ids、"
    "conditions、counterexample、experiment。source_ids 只使用所给资料的完整 id。"
    "核对问题中的平台、人群与比较条件，不得把其他人群的观察当作目标群体结论。"
    "证据不足时返回 findings 空数组，并用 missing 字段说明主要缺口。"
    f"missing 只选一项（{'、'.join(MISSING_EVIDENCE)}），无法判断时留空。"
)


def learn(store, policy, day):
    from .learning.research import Research
    from .model_budget import remaining_calls

    gap = store.learning_gap
    calls = remaining_calls(store, policy, day)
    if calls <= 0:
        from .outcomes import StageSkipped

        raise StageSkipped("本轮没有可用模型额度")
    # The configured vision route accepts images. A sole call must be saved for synthesis.
    if gap["category"] == "视觉风格" or calls == 1:
        return _single_pass(store, policy, day, gap)
    research = Research(store, policy, day, gap)
    result, reason = research.run(INSTRUCTION)
    if result is None:
        return finish(store, policy, day, gap, [], reason, research.counts)
    return _conclude(
        store, policy, day, gap, result, research.evidence, research.counts
    )


def _single_pass(store, policy, day, gap):
    from .model import generate

    sources, evidence, counts, reason = _research(store, policy, day, gap)
    if not evidence:
        return finish(store, policy, day, gap, [], reason, counts)
    by_id = {r["id"]: r for r in evidence}
    pictures = (
        examples(store, [s for s in sources if s["id"] in by_id])
        if gap["category"] == "视觉风格"
        else []
    )
    result = generate(
        store,
        policy,
        day,
        INSTRUCTION,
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
    return _conclude(store, policy, day, gap, result, by_id, counts)


def _conclude(store, policy, day, gap, result, by_id, counts):
    if not isinstance(result.get("findings"), list):
        raise ValueError("研读结论格式无效")
    findings, reasons = validated_findings(result["findings"], by_id)
    if not result["findings"] and result.get("missing") in MISSING_EVIDENCE:
        reasons.add(f"缺少{result['missing']}，未形成可验证结论")
    return finish(
        store,
        policy,
        day,
        gap,
        findings,
        "、".join(sorted(reasons)) or "相关资料未形成可验证结论",
        counts,
        evidence=by_id,
    )


def validated_findings(rows, by_id):
    findings = []
    reasons = set()
    for row in rows[:4]:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("statement"), str)
            or not row["statement"].strip()
        ):
            reasons.add("结论格式无效")
            continue
        refs = row.get("source_ids")
        if (
            not isinstance(refs, list)
            or not refs
            or any(not isinstance(k, str) or k not in by_id for k in refs)
        ):
            reasons.add("引用缺失或不属于本次资料")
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
    return findings, reasons


def finish(store, policy, day, gap, findings, empty, counts, *, evidence=None):
    from .collection_ledger import check_persisted
    from .learning.research import unchanged
    from .store import encoded

    business = store.scope["business_id"]
    category = {"专业知识": "行业知识", "受众需求": "受众反馈"}.get(
        gap["category"], gap["category"]
    )
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            raise ValueError("业务已切换")
        check_persisted(db, policy)
        if findings and not unchanged(db, evidence, policy, day, gap):
            findings, empty = [], "研究资料已变更，未采用旧结论"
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
                "attempts": previous_attempts(gap) + 1,
            }
            save(db, business, "gap", gap)
        result = {
            **gap,
            "day": day,
            "count": len(findings),
            **counts,
            "reason": "" if findings else empty,
            "run_id": store.current_run_id,
        }
        db.execute(
            "INSERT OR IGNORE INTO objects VALUES (?,'learning_result',?,?)",
            ("learning:" + day, encoded(result), now_iso()),
        )
    if findings:
        return f"研读完成，留下 {len(findings)} 条可验证经验"
    detail = (
        f"候选 {counts['candidates']} 条，成功读取 {counts['reads']} 条，"
        f"相关资料 {counts['relevant']} 条。{empty}。"
    )
    if gap.get("retry_on"):
        detail += f"最早 {gap['retry_on']} 更换检索词再试。"
    return detail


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
