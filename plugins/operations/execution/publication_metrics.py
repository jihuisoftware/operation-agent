"""A single operator-requested observation of an independently verified public post."""
from datetime import UTC, datetime, timedelta
import json
import re
import time
import uuid

from ..metric_samples import instant
from ..policy import local_day, now_iso
from ..worker_heartbeat import HEARTBEAT_SECONDS
from .xhs_account import account_problem

INVENTORY = "xiaohongshu_metrics"
SCHEMA = """
CREATE TABLE IF NOT EXISTS publication_samples(
 command_id TEXT PRIMARY KEY, action_id TEXT NOT NULL, note TEXT NOT NULL,
 requested TEXT NOT NULL, observed TEXT, received TEXT, counters TEXT, sample_day TEXT);
CREATE INDEX IF NOT EXISTS publication_sample_action ON publication_samples(action_id,note,requested DESC);
CREATE INDEX IF NOT EXISTS publication_sample_day ON publication_samples(sample_day) WHERE observed IS NOT NULL;
CREATE TRIGGER IF NOT EXISTS publication_samples_delete AFTER DELETE ON actions BEGIN
 DELETE FROM publication_samples WHERE action_id=OLD.id; END;
"""
INVALID = "无法核对原作品或账号，请刷新原发布记录"
MEASURES = {"likes": "点赞", "saves": "收藏", "comments": "评论"}


def _target(db, identity):
    row = db.execute("""SELECT a.data,a.result FROM actions a
        WHERE a.id=? AND a.kind='publish' AND a.state='published'
        AND EXISTS(SELECT 1 FROM commands c JOIN write_attempts w ON c.id=w.command_id
          JOIN write_permits p ON w.id=p.attempt AND p.operation='publish.post'
          WHERE c.action_id=a.id AND w.platform='xiaohongshu'
          AND w.principal=json_extract(a.data,'$.account_id'))""", (identity,)).fetchone()
    if not row:
        return None
    action, result = json.loads(row["data"]), json.loads(row["result"])
    note = result.get("note_id")
    if (not isinstance(note, str) or not re.fullmatch("[a-f0-9]{24}", note)
            or result.get("url") != "https://www.xiaohongshu.com/explore/" + note
            or result.get("verification_stale") or result.get("manual_verification") or not result.get("evidence")
            or result.get("publication") != {"execution": "verified", "platform": "published", "content": "matched"}):
        return None
    return note, action["account_id"]


def binding(store, db, identity, version, policy):
    from .. import business_run, execution_pause, phone_control, web_control
    if not store.workspace or not business_run.active(store, db):
        raise ValueError("请在运行中的原业务采样")
    target = _target(db, identity)
    if not target:
        raise ValueError(INVALID)
    if not policy["enabled"] or policy["paused"] or not policy["modules"].get("analytics"):
        raise ValueError("请开启运营计划与数据分析后再采样")
    note, account = target
    scope = store.scope
    problem = account_problem(db, scope["business_id"], {"scope": scope["account"], "identity": account},
                              policy["account_id"])
    paused = execution_pause.load(store, execution_pause.identity(store), db)
    if problem or web_control.block_reason(db) or execution_pause.dispatch_block(store, db) or (
            paused and paused["state"] == "paused"):
        raise ValueError(problem or "网页已暂停或正在接管，无法读取作品")
    return web_control.stamp(store, db, {"readonly_inventory": INVENTORY, "account_id": account, "note_id": note,
            "business_id": scope["business_id"], "topic_id": scope["id"], "account_slot": scope["account"],
            "run_epoch": scope["run_epoch"], "policy_version": version, "phone_revision": phone_control.revision(store, db)})


def _latest(db, identity, note):
    return db.execute("""SELECT c.id,c.state,c.expires,s.counters FROM publication_samples s
        JOIN commands c ON c.id=s.command_id WHERE s.action_id=? AND s.note=?
        ORDER BY s.rowid DESC LIMIT 1""", (identity, note)).fetchone()


def _pending(row):
    return row and row["state"] in {"queued", "running"} and row["expires"] > time.time()


def request(store, identity, body):
    """Never accept a URL, command, or account supplied by a caller."""
    from ..store import encoded
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        payload = binding(store, db, identity, version, json.loads(raw))
        if body != {"note_id": payload["note_id"]}:
            raise ValueError(INVALID)
        latest = _latest(db, identity, payload["note_id"])
        if _pending(latest):
            return {"status": latest["state"]}
        now = time.time()
        if not db.execute("""SELECT 1 FROM directory.read_endpoints WHERE business=? AND account=? AND epoch=?
                            AND ready=1 AND seen>? AND seen<=?""", (payload["business_id"], payload["account_slot"],
                            payload["run_epoch"], now - HEARTBEAT_SECONDS, now)).fetchone():
            raise ValueError("请连接当前账号的运营窗口后再采样")
        command = uuid.uuid4().hex
        db.execute("INSERT INTO commands VALUES (?,NULL,'account',?,'queued',NULL,?,'{}')",
                   (command, encoded(payload), now + 60))
        db.execute("INSERT INTO publication_samples(command_id,action_id,note,requested) VALUES (?,?,?,?)",
                   (command, identity, payload["note_id"], now_iso()))
        return {"status": "queued"}


def validate(store, db, command, payload, version, policy):
    row = db.execute("SELECT action_id,note FROM publication_samples WHERE command_id=?", (command,)).fetchone()
    if (not row or row["note"] != payload.get("note_id")
            or payload != binding(store, db, row["action_id"], version, policy)):
        raise ValueError(INVALID)


def accept(db, command, payload, result):
    counts = result.get("counts")
    if (result.keys() != {"state", "account_id", "note_id", "observed_at", "counts"}
            or result.get("state") != "measured" or result["account_id"] != payload["account_id"]
            or result["note_id"] != payload["note_id"] or not isinstance(counts, dict) or not counts
            or counts.keys() - MEASURES or any(type(v) is not int or not 0 <= v < 2**53 for v in counts.values())):
        raise ValueError("网页读数与原作品不匹配或没有精确计数")
    requested = db.execute("SELECT requested FROM publication_samples WHERE command_id=?", (command,)).fetchone()[0]
    observed, received = instant(result["observed_at"]), datetime.now(UTC)
    if not observed or not datetime.fromisoformat(requested) - timedelta(milliseconds=1) <= observed <= received + timedelta(seconds=2):
        raise ValueError("采样时刻不在本次读取期间，请检查设备时钟")
    policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
    db.execute("""UPDATE publication_samples SET observed=?,received=?,counters=?,sample_day=?
                  WHERE command_id=? AND observed IS NULL""",
               (observed.isoformat(), received.isoformat(), json.dumps(counts), local_day(policy, observed), command))


def readings(store, start, end):
    """Show one snapshot per post. Missing counters never borrow older observations."""
    with store.connection() as db:
        rows = db.execute("""SELECT note,observed,sample_day,counters FROM (
            SELECT note,observed,sample_day,counters,row_number() OVER (
                PARTITION BY note ORDER BY observed DESC,rowid DESC) AS rank
            FROM publication_samples WHERE observed IS NOT NULL AND sample_day BETWEEN ? AND ?
        ) WHERE rank=1 ORDER BY observed DESC,note""", (start, end)).fetchall()
    result = []
    for row in rows:
        counts = json.loads(row["counters"])
        for key, label in MEASURES.items():
            value = counts.get(key)
            result.append({"id": f"sample:{row['note']}:{key}", "name": f"作品 {row['note'][-8:]} · 累计{label}",
                           "source": "小红书原帖只读采样", "surface": "web", "observed_at": row["observed"],
                           "day": row["sample_day"], "unit": "次", "value": value, "samples": int(value is not None),
                           "missing": int(value is None), "visibility": "internal", "model_allowed": False,
                           "definition": f"小红书网页截至 {row['observed']} 的累计显示值，未读取到的值留空。"})
    return result


def view(store, db, identity):
    from . import phone_metrics
    target = _target(db, identity)
    if not target:
        return None
    note, _ = target
    latest = _latest(db, identity, note)
    status = "idle"
    if _pending(latest):
        status = latest["state"]
    elif latest:
        status = "measured" if latest["counters"] else "unavailable"
    rows = db.execute("""SELECT observed,received,counters FROM publication_samples
        WHERE action_id=? AND note=? AND observed IS NOT NULL ORDER BY rowid DESC LIMIT 2""", (identity, note))
    return {"note_id": note, "status": status, "phone_shares": phone_metrics.view(store, db, identity, note), "samples": [
        {"surface": "web", "note_id": note, "observed_at": row["observed"], "received_at": row["received"],
         "counts": json.loads(row["counters"])} for row in rows]}
