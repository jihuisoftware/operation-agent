"""Offline lab only. A fixed card has one delivery per demo login across all local transports."""
import time
import uuid

from . import endpoints, writes
from ..workspace_execution import claim_account, release_account

SCHEMA = """
CREATE TABLE IF NOT EXISTS lesson_board(
 login TEXT NOT NULL, card TEXT NOT NULL, topic TEXT NOT NULL, account TEXT NOT NULL,
 site TEXT NOT NULL, device TEXT NOT NULL, surface TEXT NOT NULL, command_id TEXT UNIQUE NOT NULL,
 attempt TEXT UNIQUE NOT NULL, nonce TEXT UNIQUE NOT NULL, saved REAL,
 PRIMARY KEY(login,card));
CREATE TABLE IF NOT EXISTS cancelled_lesson_cards(
 nonce TEXT PRIMARY KEY, login TEXT NOT NULL, card TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS cancelled_lesson_target ON cancelled_lesson_cards(login,card);
CREATE TRIGGER IF NOT EXISTS reject_cancelled_card BEFORE INSERT ON lesson_board
WHEN EXISTS(SELECT 1 FROM cancelled_lesson_cards WHERE nonce=NEW.nonce) BEGIN
 SELECT RAISE(ABORT,'本次领取已取消，请重新在手机上允许存卡');
END;
"""

ACTIONS = {"boardWeb": {"revision", "app", "sample"}, "boardPhone": {"revision", "app", "sample"},
           "boardGuard": {"revision", "app", "sample"},
           "boardReceipt": {"revision", "app", "sample"}}
LAB = "org.operations.lessonlab"
BUSY = "同一演示账号的这张练习卡已领取，只能核对原结果"


def _row(db, lesson):
    return db.execute("SELECT * FROM directory.lesson_board WHERE login=? AND card=?",
                      (lesson["login"], lesson["test"])).fetchone()


def _owner(row, key):
    return tuple(row[k] for k in ("topic", "account", "site", "device")) == key


def generation(db, lesson):
    if lesson.get("stage") != "verified":
        return 0
    return db.execute("SELECT count(*) FROM directory.cancelled_lesson_cards WHERE login=? AND card=?",
                      (lesson["login"], lesson["test"])).fetchone()[0]


def unissued(db, key, lesson):
    # Absence of a permit alone is not evidence. Require the original owner's
    # positive pre-grant marker and the matching attempt in this topic ledger.
    if not lesson.get("unissued"):
        return False
    return bool(db.execute("""
        SELECT 1 FROM directory.lesson_board b
        JOIN write_attempts a ON a.id=b.attempt AND a.command_id=b.command_id AND a.account=b.account
        WHERE b.topic=? AND b.account=? AND b.site=? AND b.device=? AND b.surface='phone' AND b.saved IS NULL
          AND b.attempt=? AND b.login=? AND b.card=? AND a.platform=? AND a.principal=b.login
          AND NOT EXISTS (SELECT 1 FROM write_permits WHERE attempt=b.attempt)
          AND NOT EXISTS (SELECT 1 FROM write_receipts WHERE attempt=b.attempt)
          AND NOT EXISTS (SELECT 1 FROM operator.submissions WHERE command=b.command_id)
        """, (*key, lesson["unissued"], lesson["login"], lesson["test"], LAB)).fetchone())


def cancel(store, db, key, lesson, app):
    if (lesson.get("stage") != "verified" or lesson.get("app") != app or not unissued(db, key, lesson)):
        raise ValueError("无法确认领取尚未授权，请刷新并核对原结果")
    row = _row(db, lesson)
    db.execute("INSERT INTO directory.cancelled_lesson_cards VALUES (?,?,?)",
               (row["nonce"], row["login"], row["card"]))
    release_account(store, db, row["command_id"], "lab-" + row["command_id"])
    db.execute("DELETE FROM directory.lesson_board WHERE attempt=?", (row["attempt"],))
    return {k: v for k, v in lesson.items() if k not in ("claim_review", "unissued")}


def view(db, key, lesson, *, inspect=False):
    if (lesson.get("stage") != "verified" or lesson.get("mode") not in ("title", "summary")
            or lesson["app"]["package"] != LAB or lesson["app"]["version"] != "2"):
        return {}
    row = _row(db, lesson)
    if not row:
        return {"board": {"state": "ready", "card": lesson["test"]}}
    board = {"state": "saved" if row["saved"] else "pending", "card": lesson["test"],
             "surface": row["surface"], "owner": _owner(row, key)}
    if inspect and board["owner"] and unissued(db, key, lesson):
        board["can_cancel"] = True
    return {"board": board}


def _save(store, db, row, permit):
    if not db.execute("""SELECT 1 FROM write_permits WHERE attempt=? AND permit=? AND operation='lesson_card'""",
                      (row["attempt"], permit)).fetchone():
        raise ValueError("练习回执与原许可不符")
    if writes.record_receipt(db, row["attempt"], {"state": "saved", "card": row["card"], "permit": permit}):
        db.execute("UPDATE directory.lesson_board SET saved=? WHERE attempt=?", (time.time(), row["attempt"]))
        release_account(store, db, row["command_id"], "lab-" + row["command_id"])
        db.execute("DELETE FROM operator.submissions WHERE command=?", (row["command_id"],))


def _claim(store, db, key, lesson, sample, surface):
    # No commands row: neither a production worker nor the publication reconciler can claim this card.
    command = {"id": uuid.uuid4().hex, "kind": "lesson_card", "expires": time.time() + 10,
               "payload": {"platform": LAB, "account_id": lesson["login"]}}
    worker = "lab-" + command["id"]
    if not claim_account(store, db, command, worker):
        raise ValueError("当前账号有其他任务在执行，请稍后再试")
    endpoint = endpoints.register(db, key[1], worker, store.scope["business_id"], store.scope["run_epoch"], ready=True)
    writes.issue(store, db, worker, command, {**endpoint, "write_protocol": 1})
    attempt = command["write_attempt"]
    db.execute("INSERT INTO directory.lesson_board VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
               (lesson["login"], lesson["test"], *key, surface, command["id"], attempt["id"], sample["nonce"]))
    if surface == "web":
        permit = writes.grant(db, attempt, "lesson_card", command["expires"])
        _save(store, db, _row(db, lesson), permit["id"])
        return {}
    return {"claim": attempt["id"]}


def _guard(store, db, row, claim):
    if claim != row["attempt"] or row["saved"]:
        raise ValueError(writes.STALE)
    attempt = db.execute("""SELECT a.*,l.expires FROM write_attempts a
                          JOIN directory.principal_leases l ON l.fence=a.fence
                          WHERE a.id=? AND a.platform=? AND a.principal=? AND a.command_id=?""",
                         (claim, LAB, row["login"], row["command_id"])).fetchone()
    if not attempt:
        raise ValueError(writes.STALE)
    writes.require_current(store, db, "lab-" + row["command_id"], attempt)
    permit = writes.grant(db, attempt, "lesson_card", attempt["expires"])
    db.execute("INSERT INTO operator.submissions VALUES (?,?,?)",
               (row["command_id"], store.scope["run_epoch"], permit["expires"]))
    return {"permit": permit}


def apply(store, db, key, lesson, body):
    from ..phone_lessons import _sample, _verify

    if not view(db, key, lesson):
        raise ValueError("请先在新版离线教学场完成填稿验证")
    saved = body["action"] == "boardReceipt"
    guard = body["action"] == "boardGuard"
    if not isinstance(body["sample"], dict):
        raise ValueError("练习卡信息不完整")
    sample = dict(body["sample"])
    claim = sample.pop("claim", None) if guard else None
    permit = sample.pop("permit", None) if saved else None
    mode = _sample(sample, "saved" if saved else "ready")
    _verify(body, lesson)
    if sample["query"] != lesson["test"] or mode != lesson["mode"]:
        raise ValueError("请核对练习素材和已验证的填稿方式")
    row = _row(db, lesson)
    if saved or guard:
        if (not row or row["surface"] != "phone" or not _owner(row, key)
                or sample["nonce"] != row["nonce"]):
            raise ValueError("请在原设备上核对原练习卡")
        if guard:
            if lesson.get("claim_review") != body["review"]:
                raise ValueError(writes.STALE)
            permit = _guard(store, db, row, claim)
            db.execute("""UPDATE directory.phone_lessons SET data=json_remove(data,'$.unissued')
                          WHERE topic=? AND account=? AND site=? AND device=?""", key)
            return permit
        if not isinstance(permit, str):
            raise ValueError("缺少原练习回执")
        _save(store, db, row, permit)
        return {}
    if row or db.execute("SELECT 1 FROM directory.lesson_board WHERE nonce=?", (sample["nonce"],)).fetchone():
        raise ValueError(BUSY)
    if db.execute("SELECT 1 FROM directory.cancelled_lesson_cards WHERE nonce=?", (sample["nonce"],)).fetchone():
        raise ValueError("本次领取已取消，请重新在手机上允许存卡")
    if body["action"] == "boardWeb":
        return _claim(store, db, key, lesson, sample, "web")
    # A new status read after switching back must not refresh an outstanding claim.
    result = _claim(store, db, key, lesson, sample, "phone")
    db.execute("""UPDATE directory.phone_lessons SET data=json_set(data,'$.claim_review',?,'$.unissued',?)
                  WHERE topic=? AND account=? AND site=? AND device=?""", (body["review"], result["claim"], *key))
    return result
