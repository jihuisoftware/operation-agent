"""Business-wide scheduling backed by attributable, comparable observations."""

from collections import defaultdict
import logging
import sqlite3
from datetime import date, timedelta
import json
from statistics import mean

from .business_run import current
from .operator_memory import identity, save
from .planning import reviews
from .policy import local_day, now_iso

DIMENSIONS = {
    "持续关注": ("回访", "复访", "老用户", "关注", "粉丝"),
    "内容价值": ("完读", "读完", "阅读时长"),
    "专业认可": ("引用", "专业提及"),
    "信任与口碑": ("收藏", "分享", "转发", "推荐"),
    "有效互动": ("讨论", "评论", "交流", "互动"),
    "业务结果": ("咨询", "预约", "转化", "成交", "到店"),
    "触达": ("曝光", "阅读", "播放", "浏览", "触达"),
}
FLEXIBLE = {
    "topics",
    "content",
    "industry",
    "analytics",
    "trial",
    "browse",
    "platform_study",
    "learn",
}


def changes(db, day):
    """One latest reading per manuscript per week, matched on definition, unit and platform."""
    start = date.fromisoformat(day)
    previous = (start - timedelta(days=13)).isoformat()
    boundary = (start - timedelta(days=6)).isoformat()
    series = defaultdict(lambda: ({}, {}))
    for row in db.execute(
        """WITH readings AS (
        SELECT id,data,row_number() OVER (
            PARTITION BY json_extract(data,'$.day')>=?,
            json_extract(data,'$.name'),json_extract(data,'$.definition'),
            coalesce(json_extract(data,'$.account_id'),''),
            json_extract(data,'$.platform'),coalesce(json_extract(data,'$.unit'),''),
            json_extract(data,'$.content_id')
            ORDER BY json_extract(data,'$.day') DESC, coalesce(julianday(json_extract(data,'$.observed_at')),julianday(created)) DESC,created DESC,rowid DESC
        ) AS n FROM objects WHERE kind='metric' AND json_extract(data,'$.day') BETWEEN ? AND ?
        AND json_type(data,'$.value') IN ('real','integer')
        AND coalesce(json_extract(data,'$.debug_id'),'') IN ('',0)
        AND abs(json_extract(data,'$.value')*1.0) <= 1.7976931348623157e308
        AND (json_type(data,'$.visibility') IS NULL OR json_extract(data,'$.visibility')='public'))
        SELECT id,data FROM readings WHERE n=1 ORDER BY json_extract(data,'$.day') DESC,id""",
        (boundary, previous, day),
    ):
        item = json.loads(row["data"])
        name = item.get("name")
        if (
            not isinstance(name, str)
            or not item.get("definition")
            or not item.get("content_id")
            or not item.get("platform")
        ):
            continue
        if (
            type(item.get("value")) not in (float, int)
            or item.get("debug_id")
            or item.get("visibility", "public") != "public"
        ):
            continue
        dimension = next(
            (k for k, terms in DIMENSIONS.items() if any(t in name for t in terms)),
            None,
        )
        if not dimension:
            continue
        key = (
            dimension,
            name,
            str(item["definition"]),
            str(item.get("unit") or ""),
            str(item.get("platform") or ""),
            str(item.get("account_id") or ""),
        )
        group = series[key][int(item["day"] >= boundary)]
        group.setdefault(str(item["content_id"]), (item["value"], row["id"]))
    result = []
    for (dimension, name, definition, unit, platform, account), (old, new) in series.items():
        if not new:
            continue
        result.append(
            {
                "dimension": dimension,
                "account_id":account,
                "windows":[previous,boundary,day],
                "name": name,
                "definition": definition,
                "unit": unit,
                "platform": platform,
                "previous": round(mean(v for v, _ in old.values()), 3) if old else None,
                "value": round(mean(v for v, _ in new.values()), 3),
                "samples": [len(old), len(new)],
                "metric_ids": [key for _, key in (*old.values(), *new.values())][:12],
            }
        )
    return result


def direction(signals):
    comparable = [
        s for s in signals if s["previous"] is not None and min(s["samples"]) >= 2
    ]
    weak = {s["dimension"] for s in comparable if s["value"] < s["previous"]}
    if "持续关注" in weak and any(s["dimension"]=="触达" and s["value"]>s["previous"] for s in comparable):
        return "触达上升但持续关注下降，尝试系列内容并观察回访"
    if "业务结果" in weak or "有效互动" in weak:
        return "优先解决反复出现的实际问题，跟踪有效讨论和咨询"
    if "内容价值" in weak or "专业认可" in weak:
        return "补充可靠出处和可操作的示例，观察完读与专业引用"
    if "持续关注" in weak:
        return "延续已受关注的主题，尝试系列内容并观察回访"
    if "信任与口碑" in weak:
        return "补充可复用的专业案例和操作细节，观察收藏与分享"
    if "触达" in weak:
        return "在原有排期内改进标题与封面辨识度，同时观察回访"
    if not comparable:
        return "可比样本不足，先补齐证据并保留现有安排"
    return "延续当前方向，继续观察不同人群的反馈"


def topic_context(store, policy, now, version):
    from .daily_tasks import period, manuscripts

    day = local_day(policy, now)
    _, opened = period(policy, now)
    from .operator_feedback import summary
    from .evaluation.outcomes import evaluate, describe

    with store.connection() as db:
        due_reviews = reviews.count(store, db, day)
        signals = changes(db, day)
        corrections = evaluate(store, db, day)
        deadline = db.execute(
            "SELECT min(json_extract(data,'$.publish_at')) FROM objects WHERE kind='content_release' "
            "AND json_extract(data,'$.state')='scheduled'"
        ).fetchone()[0]
        pending = 0
        if db.execute(
            "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
        ).fetchone():
            pending = db.execute(
                "SELECT count(*) FROM directory.inbound_messages WHERE topic=? AND "
                "kind IN ('reply','zhihu:reply') AND status IN ('follow_up','needs_answer')",
                (store.scope["id"],),
            ).fetchone()[0]
        manual = db.execute(
            "SELECT 1 FROM directory.requests WHERE topic_id=? AND state IN ('pending','running')",
            (store.scope["id"],),
        ).fetchone()
    remaining = (
        max(
            0,
            policy["draft_goal"]
            - len(manuscripts(store, day)[0])
            - sum(
                1
                for draft in store.objects("platform_draft", day)
                if not draft.get("content_id")
            ),
        )
        if policy["modules"]["content"]
        else 0
    )
    return {
        "topic_id": store.scope["id"],
        "topic": store.scope["name"],
        "priority": policy["priority"],
        "version": version,
        "day": day,
        "opened": opened,
        "goal": policy["goal"][:300],
        "followups": pending,
        "reviews": due_reviews,
        "publish_at": deadline,
        "manual": bool(manual),
        "remaining": remaining,
        "feedback": summary(corrections) if corrections["total"] else "",
        "quality": describe(corrections),
        "caution": corrections["caution"],
        "signals": signals[:12],
        "direction": direction(signals),
    }


def rank(context, now):
    from datetime import datetime

    release = context["publish_at"]
    if release and datetime.fromisoformat(release).timestamp() <= now.timestamp():
        return 0, "已到发布时段，优先核对排期"
    if context["manual"]:
        return 1, "运营人员已安排本轮工作"
    if not context["opened"]:
        return 6, "等待运营时段"
    if context["followups"]:
        return 2, f"有 {context['followups']} 项沟通待跟进"
    if context["reviews"]:
        return 3, f"有 {context['reviews']} 项经验到期复盘"
    if context["remaining"]:
        return 4, f"今日还需准备 {context['remaining']} 篇稿件"
    return 5, "按既有目标推进研究与资料整理"


def coordinate(directory, catalog, topics, now, *, stores=None):
    """Choose the next work across the owning business, keeping equal priorities rotating."""
    from .workspaces import bind_scope

    business = catalog["current_business_id"]
    epoch = catalog["run_epoch"]
    summaries = {}
    for topic in topics:
        try:
            with bind_scope(business, topic["id"]):
                store = directory.store(business, topic["id"])
                if stores is not None:
                    stores[topic["id"]] = store
                version, policy = store.policy()
                if (
                    not policy["enabled"]
                    or policy["paused"]
                    or directory.blocked(store.scope)
                ):
                    continue
                row = topic_context(store, policy, now, version)
                row["rank"], row["reason"] = rank(row, now)
                summaries[topic["id"]] = row
        except (ValueError, sqlite3.Error, OSError):
            logging.getLogger(__name__).exception(
                "无法读取主题的经营数据 %s", topic["id"]
            )
    if not summaries:
        return {}
    topics.sort(
        key=lambda t: (
            summaries.get(t["id"], {}).get("rank", 7),
            -summaries.get(t["id"], {}).get("priority", 0),
        )
    )
    ordered = [summaries[t["id"]] for t in topics if t["id"] in summaries]
    day = min(t["day"] for t in ordered)
    key = identity(business, day, epoch)
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if current(directory, db) != (business, epoch):
            return {}
        old = db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind='strategy' AND id=?",
            (business, key),
        ).fetchone()
        prior = json.loads(old[0]) if old else {}
        focus = next((row for row in ordered if row["opened"]), ordered[0])
        if prior.get("focus") in summaries:
            previous = summaries[prior["focus"]]
            if (previous["rank"], previous["priority"]) == (
                focus["rank"],
                focus["priority"],
            ):
                focus = previous
        overview = {
            "id": key,
            "day": day,
            "epoch": epoch,
            "focus": focus["topic_id"],
            "topics": sorted(
                ordered, key=lambda t: (t["rank"], -t["priority"], t["topic_id"])
            ),
        }
        if any(prior.get(k) != v for k, v in overview.items()):
            overview["updated"] = now_iso()
            overview["revision"] = prior.get("revision", 0) + 1
            save(db, business, "strategy", overview)
        else:
            overview = prior
    return overview


def context(store, day):
    if not store.workspace:
        return {}
    with store.workspace.connection() as db:
        row = db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind='strategy' "
            "AND json_extract(data,'$.epoch')=? AND EXISTS (SELECT 1 FROM json_each(resources.data,'$.topics') "
            "WHERE json_extract(value,'$.day')=?) ORDER BY created DESC LIMIT 1",
            (store.scope["business_id"], store.scope["run_epoch"], day),
        ).fetchone()
    if not row:
        return {}
    plan = json.loads(row[0])
    topics = [t for t in plan["topics"] if t["day"] == day]
    return {"focus": plan["focus"], "topics": topics} if topics else {}
