"""Connect operator-reported platform releases to the original draft and observations."""

from datetime import date
import json
from math import isfinite

from . import portable_handoffs, trial_attribution, trial_basis, trial_handoffs, trial_reports, trial_web_check
from . import trial_byline, trial_publication
from .business_run import active
from .metric_basis import duration, publication_key
from .metric_samples import fields as sample_fields
from .operator_memory import identity
from .policy import now_iso, local_day
from .store import encoded


def drafts(store, day=None):
    with store.connection() as db:
        db.execute("BEGIN")
        rows = db.execute(
            """SELECT d.id,d.data,r.data AS receipt,h.data AS handoff,c.data AS candidate,b.data AS basis FROM objects d
            LEFT JOIN objects b ON b.kind='trial_basis' AND b.id='trial-basis:'||d.id
            LEFT JOIN objects r ON r.kind='platform_receipt' AND r.id='receipt:'||d.id
            LEFT JOIN objects h ON h.kind='trial_handoff' AND h.id='trial-handoff:'||d.id
            LEFT JOIN directory.resources c ON c.business_id=? AND c.kind='candidate'
                AND c.id=json_extract(d.data,'$.candidate_id')
            WHERE d.kind='platform_draft' AND (? IS NULL OR json_extract(d.data,'$.day')=?)
            AND json_extract(d.data,'$.debug_id') IS NULL
            ORDER BY (r.id IS NULL AND coalesce(json_extract(h.data,'$.held'),0)=1) DESC,d.created DESC LIMIT 30""",
            (store.scope["business_id"], day, day),
        ).fetchall()
        if not rows:
            return
        pending, flags = {}, {}
        effects = trial_handoffs.snapshot(db)
        basis = trial_basis.Reader(store, db)
        for raw in rows:
            key, draft = raw["id"], json.loads(raw["data"])
            platform = trial_handoffs.scoped(store, draft, raw["candidate"])
            flags[key] = {}
            if not draft.get("content_id") and not draft.get("restored_trial"):
                flags[key]["basis"] = basis.describe(key, draft, raw["basis"])
                if not trial_handoffs.live(draft, platform):
                    flags[key]["inactive_trial"] = True
            if raw["receipt"]:
                continue
            mark = json.loads(raw["handoff"]) if raw["handoff"] else {}
            if mark.get("held"):
                if trial_handoffs.permit(key, draft, platform, mark, "release"):
                    pending[key] = trial_reports.confirmation(store, db, key, draft, mark["generation"], platform)
                else:
                    flags[key]["unverified_handoff"] = True
            elif duplicate := trial_handoffs.duplicate(effects, key, draft):
                flags[key]["duplicate_handoff"] = duplicate
            elif not draft.get("content_id") and not draft.get("restored_trial") and not flags[key].get("inactive_trial"):
                if draft.get("account") == "人工发布" and (status := portable_handoffs.block(store, db, draft)):
                    flags[key]["transfer_block"] = status
                elif draft.get("trial_started"):
                    flags[key]["reporting"] = trial_publication.review(
                        store, db, key, draft, platform, mark, basis.day, basis.policy["timezone"])
    for raw in rows:
        row = json.loads(raw["data"])
        receipt = json.loads(raw["receipt"]) if raw["receipt"] else {}
        yield {
            **row,
            **flags[raw["id"]],
            "id": raw["id"],
            "topic_id": store.scope["id"],
            "revision": receipt.get("revision", 0),
            "publication_url": receipt.get("url", ""),
            "publication_account": receipt.get("account_id", ""),
            "publication_day": receipt.get("day"),
            "publication_timezone": trial_byline.declared_zone(receipt),
            "after_handoff": receipt.get("after_handoff", False),
            "web_check": trial_web_check.display(row, receipt),
            "handoff": pending.get(raw["id"]),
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
    if draft.get("restored_trial"):
        raise ValueError("迁移的试运营历史仅供复核，不能重新交接或登记")
    if draft.get("content_id") or draft.get("debug_id"):
        raise ValueError("该稿件不能登记人工发布")
    candidate = trial_handoffs.candidate(store, db, draft)
    if not trial_handoffs.permit(key, draft, candidate, trial_reports.mark(db, key), body.get("action")):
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
    return {**fields, **sample_fields(body), "value": value, "day": observed,
            "window_hours": duration(body.get("window_hours"))}


def _account(draft, receipt, body):
    # “人工发布” indicates how a post was published, never which account did it.
    bound = draft.get("account")
    if bound == "人工发布":
        bound = receipt.get("account_id")
    supplied = body.get("account_id")
    if supplied is None:
        return bound or ""
    if (not isinstance(supplied, str) or not 1 <= len(supplied.strip()) <= 128
            or not supplied.isprintable() or supplied.strip() == "人工发布"):
        raise ValueError("请填写实际发布账号的稳定标识")
    if bound and supplied.strip() != bound:
        raise ValueError("发布账号与原记录不一致")
    return supplied.strip()


def record(store, key, body):
    if body.get("action") == "report_status":
        return trial_publication.status(store, key, body)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
        day = local_day(policy)
        draft, candidate = target(store, db, key, body)
        old = db.execute(
            "SELECT data FROM objects WHERE kind='platform_receipt' AND id=?",
            ("receipt:" + key,),
        ).fetchone()
        receipt = json.loads(old[0]) if old else {"revision": 0, "measurements": []}
        if receipt["revision"] != body.get("revision"):
            raise ValueError("登记记录已变化，请刷新")
        receipt["account_id"] = _account(draft, receipt, body)
        if body.get("action") in ("release", "report") and not old:
            receipt.update(trial_reports.release(store, db, key, draft, candidate, body, day, receipt["account_id"],
                                                 zone=policy["timezone"]))
            if receipt["after_handoff"] or body["action"] == "report":
                receipt["publication_timezone"] = policy["timezone"]
            if body["action"] == "report":
                receipt["desktop_report"] = trial_publication.digest(store, key, draft, receipt, body)
        elif body.get("action") == "measure" and old:
            sample = measurement(body, day, receipt)
            dimensions = [key, sample["day"], sample["name"], sample["definition"], sample["unit"]]
            if sample["window_hours"] is not None:
                dimensions.append(sample["window_hours"])
            if sample.get("observed_at"):
                dimensions.extend([sample.get("surface"), sample["observed_at"]])
            ident = "metric:" + identity(*dimensions)
            metric = {
                **sample,
                "source": receipt["url"],
                "publication_key": publication_key(receipt["url"]),
                "platform": draft["platform"],
                "content_id": key,
                "candidate_id": draft["candidate_id"],
                "account_id": receipt["account_id"],
                "topic_id": store.scope["id"],
                "origin": "operator",
            }
            if not db.execute(
                "INSERT OR IGNORE INTO objects VALUES (?,'metric',?,?)",
                (ident, encoded(metric), now_iso()),
            ).rowcount:
                raise ValueError("同一稿件已有该口径、时长和采样时刻的记录")
            from .metric_corrections import retire_advice

            retire_advice(store, db, metric, ident)
            receipt["measurements"].append({**sample, "id": ident})
        else:
            raise ValueError("请先登记人工发布，再记录观察指标")
        receipt["revision"] += 1
        db.execute(
            "INSERT INTO objects VALUES (?,'platform_receipt',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            ("receipt:" + key, encoded(receipt), now_iso()),
        )
    return {k: v for k, v in receipt.items() if k != "desktop_report"}


def subject_accounts(store, candidate):
    with store.connection() as db:
        return {
            r[0]: r[1]
            for r in db.execute(
            """SELECT coalesce(json_extract(d.data,'$.content_id'), d.id),
                coalesce(json_extract(r.data,'$.account_id'),nullif(json_extract(d.data,'$.account'),'人工发布')),
                json_extract(r.data,'$.web_check')
            FROM objects d LEFT JOIN objects r ON r.id='receipt:'||d.id AND r.kind='platform_receipt'
            WHERE d.kind='platform_draft' AND json_extract(d.data,'$.candidate_id')=?
            AND json_extract(d.data,'$.trial_started')=?
            AND (r.id IS NOT NULL OR json_extract(d.data,'$.content_id') IS NOT NULL)""",
                (candidate["id"], candidate.get("started")),
            )
            if not r[2] or not trial_attribution.issues(json.loads(r[2]))
        }


def subjects(store, candidate):
    return list(subject_accounts(store, candidate))
