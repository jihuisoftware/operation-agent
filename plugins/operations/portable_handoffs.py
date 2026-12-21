"""Migrate manual pilot outcomes without transferring draft text or device authority."""
from datetime import date, datetime
import json
import math
import re
from time import time as now
from unicodedata import normalize

from .operator_memory import identity
from .policy import now_iso

TRIAL = "trial_handoff"
INVALID = "试运营交接记录不完整，请保留原数据并使用完整备份"
STALE = "业务或交接状态已变化，请刷新迁移记录后重新核对"
SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_trials(
 business TEXT NOT NULL,id TEXT NOT NULL,platform TEXT NOT NULL,handed REAL NOT NULL,
 PRIMARY KEY(business,id),FOREIGN KEY(business,id) REFERENCES transfer_effects(business,id) ON DELETE CASCADE);
"""


def fingerprint(draft):
    # A new enrollment may generate a different local ID, even for the exact same text.
    return identity(TRIAL, draft["platform"], *(normalize("NFC", draft[key].strip()) for key in ("title", "body")))


def block(store, db, draft):
    row = db.execute("""SELECT state FROM directory.transfer_effects WHERE business=? AND effect=?
                      AND operation='trial_handoff' AND state IN ('pending','applied')
                      ORDER BY state LIMIT 1""", (store.scope["business_id"], fingerprint(draft))).fetchone()
    return row[0] if row else None


def _reported(key, draft, raw):
    from .metric_basis import publication_key
    from .manual_platforms import private_link
    from .policy import public_url

    receipt = json.loads(raw)
    try:
        url = public_url(receipt["url"])
        reported = receipt["reported_at"]
        day = receipt["day"]
        account = receipt["account_id"]
        valid = (receipt["after_handoff"] is True and receipt["origin"] == "operator"
                 and receipt["content_id"] == key and receipt["candidate_id"] == draft["candidate_id"]
                 and receipt["platform"] == draft["platform"]
                 and isinstance(account, str) and bool(account.strip()) and account != "人工发布"
                 and not private_link(url) and publication_key(url) == receipt["publication_key"]
                 and date.fromisoformat(day).isoformat() == day and day >= draft["day"]
                 and datetime.fromisoformat(reported).tzinfo is not None)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(INVALID) from exc
    if not valid:
        raise ValueError(INVALID)
    return reported


def _local(db):
    from .phone_drafts import public_text
    from .portable_effects import _record

    rows = db.execute("""SELECT h.data,d.id,d.data,r.data FROM objects h
            LEFT JOIN objects d ON d.kind='platform_draft' AND h.id='trial-handoff:'||d.id
            LEFT JOIN objects r ON r.kind='platform_receipt' AND r.id='receipt:'||d.id
            WHERE h.kind='trial_handoff' AND json_extract(h.data,'$.held')=1""")
    for raw, key, saved, receipt in rows:
        if not saved:
            raise ValueError(INVALID)
        mark, draft = json.loads(raw), json.loads(saved)
        if (draft.get("debug_id") or draft.get("content_id") or draft.get("account") != "人工发布"
                or draft.get("visibility", "public") != "public"):
            raise ValueError(INVALID)
        title, _, _ = public_text(draft)
        digest = fingerprint(draft)
        if (mark.get("effect", digest) != digest
                or key != f"trial:{draft.get('candidate_id')}:{draft.get('day')}"):
            raise ValueError(INVALID)
        reviewed = _reported(key, draft, receipt) if receipt is not None else ""
        row = _record(key, {}, TRIAL, "applied" if reviewed else "pending", draft["day"])
        row.update(effect=digest, title=title[:120], reviewed=reviewed)
        yield row, draft["platform"], mark["at"]


def _detail(scope, row, platform, handed):
    info = dict(id=row["id"], platform=platform, handed=handed)
    info["check"] = identity(scope["business_id"], scope["id"], row, info)
    return info


def capture(directory, db, scope, effects):
    details = []
    for row in effects:
        if row["operation"] == TRIAL:
            old = directory.execute("SELECT platform,handed FROM transfer_trials WHERE business=? AND id=?",
                                    (scope["business_id"], row["id"])).fetchone()
            if not old:
                raise ValueError(INVALID)
            details.append(_detail(scope, row, *old))
    for row, platform, handed in _local(db):
        effects.append(row)
        details.append(_detail(scope, row, platform, handed))
    return {"trial_transfers": details} if details else {}


def _valid(detail, row, scope):
    if not isinstance(detail, dict) or set(detail) != {"id", "platform", "handed", "check"}:
        return False
    platform, at = detail["platform"], detail["handed"]
    return (isinstance(platform, str) and re.fullmatch("[a-zA-Z0-9.-]{1,160}", platform)
            and type(at) in (int, float) and 0 < at < 253402300800 and math.isfinite(at)
            and row["title"].isprintable() and bool(row["title"].strip())
            and date.fromisoformat(row["day"]).isoformat() == row["day"]
            and (not row["reviewed"] or datetime.fromisoformat(row["reviewed"]).tzinfo is not None)
            and detail == _detail(scope, row, platform, at))


def verify(business, topic, schema):
    remaining = {r["id"]: r for r in topic["effects"] if r["operation"] == TRIAL}
    details = topic.get("trial_transfers", [])
    if not isinstance(details, list) or (schema < 5 and (remaining or details)):
        raise ValueError(INVALID)
    scope = {"business_id": business, "id": topic["id"]}
    for detail in details:
        key = detail.get("id") if isinstance(detail, dict) else None
        row = remaining.pop(key, None) if isinstance(key, str) else None
        if not row or not _valid(detail, row, scope):
            raise ValueError(INVALID)
    if remaining:
        raise ValueError(INVALID)


def install(db, business, topic):
    db.executemany("INSERT INTO transfer_trials VALUES (?,?,?,?)",
                   [(business, t["id"], t["platform"], t["handed"]) for t in topic.get("trial_transfers", [])])


def check_directory(db):
    columns = {row[1] for row in db.execute("PRAGMA main.table_info(transfer_trials)")}
    if not {"business", "id", "platform", "handed"} <= columns:
        raise ValueError(INVALID)
    total, joined = db.execute("""SELECT count(*),count(t.id) FROM transfer_effects e
                               LEFT JOIN transfer_trials t ON t.business=e.business AND t.id=e.id
                               WHERE e.operation='trial_handoff'""").fetchone()
    if not total or joined != total or db.execute("SELECT count(*) FROM transfer_trials").fetchone()[0] != total:
        raise ValueError(INVALID)


def status(directory, db, business, epoch, row):
    from .execution.phone_scope import last_revision
    from .session_authority import revision

    info = db.execute("""SELECT t.platform,t.handed,b.account FROM transfer_trials t
                       JOIN businesses b ON b.id=t.business AND b.archived=0
                       WHERE t.business=? AND t.id=?""", (business, row["id"])).fetchone()
    if not info:
        raise ValueError(INVALID)
    platform, handed, account = info
    can_clear = now() >= handed + 120
    selection = db.execute("SELECT data FROM preferences WHERE id='lesson-selection'").fetchone()
    token = identity(str(directory.root), business, epoch, account, row["owner_topic"], row["id"],
                     row["reference"], row["day"], row["title"], platform, handed, can_clear, selection[0] if selection else None,
                     revision(db, "binding", business, ""), revision(db, "login", account, ""),
                     revision(db, "topic_review", row["owner_topic"], ""), last_revision(db, account, ""))
    return {"platform": platform, "can_clear": can_clear, "review": token}


def confirm(directory, body):
    from .business_run import check_revision

    if (set(body) != {"action", "id", "business", "review", "epoch", "outcome"}
            or type(body["epoch"]) is not int or body["outcome"] not in ("applied", "absent")
            or not all(isinstance(body[k], str) and body[k] for k in ("business", "id", "review"))):
        raise ValueError(STALE)
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        check_revision(db, body["epoch"])
        business, key = body["business"], body["id"]
        row = db.execute("""SELECT id,topic AS owner_topic,reference,title,day FROM transfer_effects
                          WHERE business=? AND id=? AND operation='trial_handoff' AND state='pending'""",
                         (business, key)).fetchone()
        if not row:
            raise ValueError(STALE)
        live = status(directory, db, business, body["epoch"], row)
        if live["review"] != body["review"] or (body["outcome"] == "absent" and not live["can_clear"]):
            raise ValueError(STALE)
        db.execute("UPDATE transfer_effects SET state=?,reviewed=? WHERE business=? AND id=?",
                   (body["outcome"], now_iso(), business, key))
