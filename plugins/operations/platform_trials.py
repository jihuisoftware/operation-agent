"""Connect operator-reported platform releases to the original draft and observations."""

from datetime import date
import json
from math import isfinite
from urllib.parse import urlsplit

from .business_run import active
from .operator_memory import identity
from .policy import now_iso, local_day, public_url
from .store import encoded


def drafts(store, day=None):
    with store.connection() as db:
        rows = db.execute(
            """SELECT d.id,d.data,r.data AS receipt FROM objects d
            LEFT JOIN objects r ON r.kind='platform_receipt' AND r.id='receipt:'||d.id
            WHERE d.kind='platform_draft' AND (? IS NULL OR json_extract(d.data,'$.day')=?)
            AND json_extract(d.data,'$.debug_id') IS NULL
            ORDER BY d.created DESC LIMIT 30""",
            (day, day),
        ).fetchall()
    for raw in rows:
        row = json.loads(raw["data"])
        receipt = json.loads(raw["receipt"]) if raw["receipt"] else {}
        yield {
            **row,
            "id": raw["id"],
            "topic_id": store.scope["id"],
            "revision": receipt.get("revision", 0),
            "publication_url": receipt.get("url", ""),
            "measurements": receipt.get("measurements", []),
        }


def target(store, db, key, body):
    if body.get("epoch") != store.scope["run_epoch"] or not active(store, db):
        raise ValueError("运营业务已切换，请刷新")
    row = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='platform_draft'", (key,)
    ).fetchone()
    if not row:
        raise ValueError("未找到原始试运营稿")
    draft = json.loads(row[0])
    if draft.get("content_id") or draft.get("debug_id"):
        raise ValueError("该稿件不能登记人工发布")
    saved = db.execute(
        "SELECT data FROM directory.resources WHERE kind='candidate' AND business_id=? AND id=?",
        (store.scope["business_id"], draft["candidate_id"]),
    ).fetchone()
    candidate = json.loads(saved[0]) if saved else {}
    if (
        candidate.get("status") != "trial"
        or candidate.get("account") != draft["account"]
        or candidate["topic_id"] != store.scope["id"]
        or candidate["platform"] != draft["platform"]
        or candidate.get("started") != draft.get("trial_started")
    ):
        raise ValueError("试运营状态或账号发生变化，请核对平台")
    return draft, candidate


def measurement(body, day, receipt):
    fields = {k: str(body.get(k) or "").strip() for k in ("name", "definition", "unit")}
    if (
        not fields["name"]
        or not fields["definition"]
        or any(len(v) > 200 for v in fields.values())
    ):
        raise ValueError("请填写指标名称与统计口径，每项不超过 200 字")
    observed = date.fromisoformat(body["day"]).isoformat()
    if not receipt["day"] <= observed <= day:
        raise ValueError("请填写登记发布日至今天之间的观察日期")
    value = float(body["value"])
    if not isfinite(value) or isinstance(body["value"], bool):
        raise ValueError("指标必须是有效数值")
    return {**fields, "value": value, "day": observed}


def record(store, key, body):
    day = local_day(store.policy()[1])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        draft, candidate = target(store, db, key, body)
        old = db.execute(
            "SELECT data FROM objects WHERE kind='platform_receipt' AND id=?",
            ("receipt:" + key,),
        ).fetchone()
        receipt = json.loads(old[0]) if old else {"revision": 0, "measurements": []}
        if receipt["revision"] != body.get("revision"):
            raise ValueError("登记记录已变化，请刷新")
        if body.get("action") == "release" and not old:
            url = public_url(body["url"].strip())
            host = urlsplit(url).hostname
            domain = urlsplit(candidate["url"]).hostname.removeprefix("www.")
            from .platform_discovery import KNOWN

            domain = next(
                (k for k, v in KNOWN.items() if v[0] == draft["platform"]), domain
            )
            if len(url) > 1200 or not (host == domain or host.endswith("." + domain)):
                raise ValueError("请填写试运营平台上的公开作品链接")
            receipt.update(
                url=url,
                day=day,
                platform=draft["platform"],
                candidate_id=draft["candidate_id"],
                content_id=key,
                origin="operator",
                reported_at=now_iso(),
            )
        elif body.get("action") == "measure" and old:
            sample = measurement(body, day, receipt)
            ident = "metric:" + identity(
                key, sample["day"], sample["name"], sample["definition"], sample["unit"]
            )
            metric = {
                **sample,
                "source": receipt["url"],
                "platform": draft["platform"],
                "content_id": key,
                "candidate_id": draft["candidate_id"],
                "account_id":draft.get("account",""),
                "topic_id": store.scope["id"],
                "origin": "operator",
            }
            if not db.execute(
                "INSERT OR IGNORE INTO objects VALUES (?,'metric',?,?)",
                (ident, encoded(metric), now_iso()),
            ).rowcount:
                raise ValueError("同一稿件当天已有该口径的记录")
            receipt["measurements"].append({**sample, "id": ident})
        else:
            raise ValueError("请先登记人工发布，再记录观察指标")
        receipt["revision"] += 1
        db.execute(
            "INSERT INTO objects VALUES (?,'platform_receipt',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            ("receipt:" + key, encoded(receipt), now_iso()),
        )
    return receipt


def subjects(store, candidate):
    with store.connection() as db:
        return [
            r[0]
            for r in db.execute(
                """SELECT coalesce(json_extract(d.data,'$.content_id'), d.id)
            FROM objects d LEFT JOIN objects r ON r.id='receipt:'||d.id AND r.kind='platform_receipt'
            WHERE d.kind='platform_draft' AND json_extract(d.data,'$.candidate_id')=?
            AND json_extract(d.data,'$.trial_started')=?
            AND (r.id IS NOT NULL OR json_extract(d.data,'$.content_id') IS NOT NULL)""",
                (candidate["id"], candidate.get("started")),
            )
        ]
