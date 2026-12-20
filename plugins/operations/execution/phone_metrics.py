"""User-shared counts are unverified observations, never receipts or analytical inputs."""
from datetime import UTC, datetime
import hashlib
import json
import re
import time
import uuid

from .. import phone_review
from ..policy import now_iso
from . import publication_metrics

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_metric_shares(
 id TEXT PRIMARY KEY, event TEXT NOT NULL UNIQUE, topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
 account TEXT NOT NULL, publication TEXT NOT NULL, note TEXT NOT NULL, device TEXT NOT NULL,
 phone INTEGER NOT NULL, binding TEXT NOT NULL, counts TEXT, observed_at TEXT, shared_at TEXT, received_at TEXT);
CREATE INDEX IF NOT EXISTS phone_metrics_by_publication ON phone_metric_shares(topic,account,publication,note);
"""
BASE = {"action", "account", "epoch", "note", "device", "event"}
SAMPLE = {"binding", "shared_ms", "age_ms", "observed_ms", "counts", "review"}
INVALID = "请核对原帖、当前账号和主题，再重新分享"
CLOCK = "手机时间偏差较大或分享已过期，请核对两端时间后重新分享"


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _time(value):
    return datetime.fromtimestamp(value / 1000, UTC).isoformat(timespec="milliseconds")


def _values(body):
    shared, age, observed = body["shared_ms"], body["age_ms"], body["observed_ms"]
    if (type(shared) is not int or not 10**12 <= shared < 10**13 or type(age) is not int or not 0 <= age <= 300000
            or abs(time.time() * 1000 - shared - age) > 30000):
        raise ValueError(CLOCK)
    if observed is not None and (type(observed) is not int or not 946684800000 <= observed <= shared):
        raise ValueError(CLOCK)
    counts = body["counts"]
    if (not isinstance(counts, dict) or not counts or counts.keys() - publication_metrics.MEASURES
            or any(type(value) is not int or not 0 <= value < 2**53 for value in counts.values())):
        raise ValueError("手机分享缺少可核对的精确计数")
    return json.dumps(counts, sort_keys=True), _time(observed) if observed else None, _time(shared)


def _prepare(store, db, body):
    from ..manual_platforms import selected_topic
    from ..session_authority import revision
    if not selected_topic(store, db):
        raise ValueError(INVALID)
    candidates = db.execute("""SELECT id FROM actions WHERE kind='publish' AND state='published'
        AND json_extract(result,'$.note_id')=? LIMIT 2""", (body["note"],)).fetchall()
    if len(candidates) != 1:
        raise ValueError("当前主题没有唯一已核对的原帖，请先在发布记录核对")
    identity = candidates[0][0]
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    payload = publication_metrics.binding(store, db, identity, version, json.loads(raw))
    stamp = [str(store.workspace.root), identity, payload, body["device"], body["event"],
             revision(db, "binding", store.scope["business_id"]), revision(db, "login", body["account"])]
    return identity, {"binding": _digest(json.dumps(stamp, sort_keys=True)),
                      "review": phone_review.stamp(store, db, "metrics", identity, body["device"], body["event"]),
                      "topic": store.scope["name"], "principal": payload["account_id"]}


def _share(store, db, body, identity, binding):
    if binding != body["binding"]:
        raise ValueError(INVALID)
    values = _values(body)
    event = _digest(body["event"])
    owner = store.scope["id"], body["account"], identity, body["note"]
    old = db.execute("SELECT * FROM directory.phone_metric_shares WHERE event=?", (event,)).fetchone()
    if old:
        if tuple(old[key] for key in ("topic", "account", "publication", "note")) != owner:
            raise ValueError(INVALID)
        if old["counts"] is None:
            return {"state": "withdrawn"}
        if old["binding"] != binding or (old["counts"], old["observed_at"], old["shared_at"]) != values:
            raise ValueError(INVALID)
        return {"state": "saved"}
    if body["action"] == "receipt":
        return {"state": "unknown"}
    total, slot, last = db.execute("""SELECT count(counts),max(CASE WHEN device=? THEN phone END),max(phone)
        FROM directory.phone_metric_shares WHERE topic=? AND account=? AND publication=? AND note=?""",
        (body["device"], *owner)).fetchone()
    if total >= 20:
        return {"state": "full"}
    db.execute("INSERT INTO directory.phone_metric_shares VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (uuid.uuid4().hex, event, *owner, body["device"], slot or (last or 0) + 1, binding, *values, now_iso()))
    return {"state": "saved"}


def handle(store, body):
    scope = store.scope
    if (not store.workspace or not scope or body.get("action") not in ("prepare", "receive", "receipt")
            or body.keys() != (BASE if body["action"] == "prepare" else BASE | SAMPLE)
            or type(body["epoch"]) is not int or body["epoch"] != scope["run_epoch"]
            or body["account"] != scope["account"]
            or any(not isinstance(body[key], str) or not re.fullmatch(pattern, body[key])
                   for key, pattern in (("device", "[a-f0-9]{64}"), ("event", "[a-f0-9-]{36}"), ("note", "[a-f0-9]{24}")))
            or str(uuid.UUID(body["event"], version=4)) != body["event"]):
        raise ValueError(INVALID)
    with store.connection() as db:
        db.execute("BEGIN" if body["action"] == "receipt" else "BEGIN IMMEDIATE")
        identity, review = _prepare(store, db, body)
        if body["action"] == "prepare":
            return review
        phone_review.require(body, review["review"])
        return _share(store, db, body, identity, review["binding"])


def view(store, db, identity, note):
    if not store.workspace:
        return []
    rows = db.execute("""SELECT id,phone,observed_at,shared_at,received_at,counts FROM directory.phone_metric_shares
        WHERE topic=? AND account=? AND publication=? AND note=? AND counts IS NOT NULL ORDER BY rowid DESC""",
        (store.scope["id"], store.scope["account"], identity, note))
    return [{**dict(row), "counts": json.loads(row["counts"]), "source": "share"} for row in rows]


def withdraw(store, identity, body):
    if not store.workspace or body.keys() != {"id"} or not isinstance(body["id"], str):
        raise ValueError(INVALID)
    with store.connection() as db:
        removed = db.execute("""UPDATE directory.phone_metric_shares SET device='',binding='',counts=NULL,
            shared_at=NULL,observed_at=NULL,received_at=NULL WHERE id=? AND topic=? AND account=? AND publication=?""",
            (body["id"], store.scope["id"], store.scope["account"], identity))
        if not removed.rowcount:
            raise ValueError(INVALID)
    return {"state": "withdrawn"}
