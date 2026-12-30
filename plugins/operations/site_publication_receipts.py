"""Match author, stable public address, manuscript and ordered media before recording a post."""

import json
from datetime import timedelta
import re
from urllib.parse import urlsplit

from .metric_basis import publication_key
from .policy import local_day, now_iso, stored_policy
from .store import encoded
from .web_automation import digest

COUNTS = {
    "views": "浏览量",
    "likes": "点赞数",
    "comments": "评论数",
    "shares": "分享数",
    "favorites": "收藏数",
}
UNKNOWN = "提交结果尚未核实，请打开原作品只读核对，勿重复发布"


def _address(post, payload):
    key, url = post.get("id"), post.get("url")
    if (
        not isinstance(key, str)
        or not re.fullmatch(r"[\w-]{1,128}", key)
        or not isinstance(url, str)
    ):
        return False
    if (
        not url.startswith(payload["origin"] + "/")
        or len(url) > 2048
        or not re.fullmatch(r"https://[^/?#\\\s]+/[\w./-]+", url)
    ):
        return False
    path = urlsplit(url).path
    return (
        key in path.strip("/").split("/")
        and ".." not in path
        and (not payload.get("url") or url == payload["url"])
    )


def _verified(payload, result):
    post = result.get("post")
    if not isinstance(post, dict) or not _address(post, payload):
        return None
    if (
        post.get("account") != payload["account_id"]
        or post.get("title") != payload["title"]
        or post.get("body") != payload["body"]
        or post.get("media") != payload["media"]
    ):
        return None
    counts = post.get("counts")
    clean = (
        {
            k: v
            for k, v in counts.items()
            if k in COUNTS and type(v) is int and 0 <= v <= 10**12
        }
        if isinstance(counts, dict)
        else {}
    )
    return dict(id=post["id"], url=post["url"], counts=clean)


def normalize(db, command, payload, result):
    from .site_publications import _permit

    committed = _permit(db, command, "site.publish")
    if result.get("state") == "confirmed" and (payload["verify_only"] or committed):
        proof = _verified(payload, result)
        if proof:
            return {"state": "confirmed", "evidence": proof}
    if payload["verify_only"] or committed or result.get("submitted"):
        return {
            "state": "unknown",
            "error": UNKNOWN,
            "submitted": not payload["verify_only"],
        }
    return {
        "state": "failed",
        "submitted": False,
        "error": str(result.get("error") or "网页未确认发布条件")[:250],
    }


def readback(store, db, command, result):
    from .execution_pause import ExecutionPaused
    from .site_publications import verify

    payload = json.loads(command["payload"])
    if payload["verify_only"]:
        try:
            verify(store, db, command, payload)
        except (ExecutionPaused, ValueError):
            return {
                "state": "cancelled",
                "error": "只读核对权限已变化",
                "submitted": False,
            }
    return normalize(db, command["id"], payload, result)


def _sample(store, db, row, evidence, window):
    from .site_tracking import next_sample
    from .metric_samples import instant

    policy = stored_policy(
        json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
    )
    at, day = now_iso(), local_day(policy)
    if not row.get("first_seen"):
        row["first_seen"] = at
        next_sample(row, instant(at))
    elapsed = (instant(at) - instant(row["first_seen"])).total_seconds()
    if window and not 3600 * window <= elapsed <= 3600 * window + 1800:
        window = None
    row.update(
        url=evidence["url"],
        post_id=evidence["id"],
        checked_at=at,
        counts=evidence["counts"],
    )
    for key, value in evidence["counts"].items():
        data = dict(
            platform=row["site"],
            account_id=row["account_id"],
            topic_id=store.scope["id"],
            content_id=row["content_id"],
            source=row["url"],
            publication_key=publication_key(row["url"]),
            day=day,
            name=COUNTS[key],
            definition="作品页公开累计" + COUNTS[key],
            unit="次",
            value=value,
            surface="web",
            observed_at=at,
            origin="site_publication",
            window_hours=window,
        )
        ident = "metric:" + digest([row["id"], day, key, value, window])
        if db.execute(
            "INSERT OR IGNORE INTO objects VALUES (?,'metric',?,?)",
            (ident, encoded(data), at),
        ).rowcount:
            from .metric_corrections import retire_advice

            retire_advice(store, db, data, ident)


def accept(store, db, command, result):
    from .site_publications import load, save, release_clip, _permit

    payload = json.loads(command["payload"])
    row = load(db, payload["site_release"])
    if row.get("command") != command["id"]:
        return
    del row["command"]
    if row["checking"] or result.get("state") == "confirmed":
        from .site_tracking import stop_recheck

        stop_recheck(row)
    if hours := payload.get("sampling"):
        from .site_tracking import next_sample
        from .metric_samples import instant

        next_sample(row, instant(now_iso()), completed=hours)
    if result.get("state") == "confirmed" and isinstance(result.get("evidence"), dict):
        _sample(store, db, row, result["evidence"], payload.get("sampling"))
        row.update(state="published", detail="公开作品、账号和稿件已核对")
    elif row.get("url"):
        row.update(state="published", detail="本次未核实新数据，保留上次记录")
    elif (
        row["checking"]
        or _permit(db, command["id"], "site.publish")
        or result.get("submitted")
    ):
        row.update(state="unknown", detail=UNKNOWN)
        if row.get("auto_check") and _permit(db, command["id"], "site.publish"):
            from .metric_samples import instant

            row["reconcile_at"] = (
                instant(now_iso()) + timedelta(minutes=1)
            ).isoformat()
            row["detail"] = "未收到完整回执，约一分钟后只读核对一次，勿重发"
    else:
        row.update(
            state="blocked", detail=result.get("error") or "未提交，请核对原任务"
        )
    save(db, row)
    release_clip(db, row)
    from .operator_notices import enqueue

    # A distribution has no XHS review action. Use an acknowledged, topic-scoped
    # reminder and keep the manuscript and any page-provided detail out of it.
    status = {
        "published": "已核实发布" if not row["checking"] else "已更新核对记录",
        "unknown": "结果待核对，请勿重发",
        "blocked": "未提交，请检查发布页",
    }[row["state"]]
    enqueue(store, db, "distribution", command["id"], f"跨平台分发 · {row['name']} · {status}")
