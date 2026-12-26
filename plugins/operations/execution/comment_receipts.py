"""Recover an observed public comment only under the original one-shot grant."""
import json
import re
import time
from urllib.parse import urlsplit

from . import comment_conflicts

SCHEMA = comment_conflicts.SCHEMA + """
CREATE TABLE IF NOT EXISTS comment_checks(
 command_id TEXT PRIMARY KEY, attempt TEXT UNIQUE NOT NULL, note TEXT NOT NULL, seen TEXT NOT NULL,
 checking INTEGER, proof TEXT);
CREATE TRIGGER IF NOT EXISTS comment_checks_delete AFTER DELETE ON commands BEGIN
 DELETE FROM comment_checks WHERE command_id=OLD.id; END;
CREATE TABLE IF NOT EXISTS comment_prior_matches(command_id TEXT PRIMARY KEY, comment_id TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS comment_prior_delete AFTER DELETE ON commands BEGIN
 DELETE FROM comment_prior_matches WHERE command_id=OLD.id; END;
"""
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,80}")
INVALID = "评论回执与原账号、笔记或提交前记录不符，请人工核对"


def bind(db, command, attempt, baseline):
    payload = json.loads(command["payload"])
    target = payload.get("target")
    if (command["kind"] != "interact" or payload.get("kind") != "comment"
            or payload.get("platform", "xiaohongshu") != "xiaohongshu"
            or not isinstance(target, str) or not target.startswith("note:") or not IDENTIFIER.fullmatch(target[5:])
            or not isinstance(baseline, dict) or baseline.keys() != {"target", "ids"} or baseline["target"] != target):
        raise ValueError(INVALID)
    ids = baseline["ids"]
    if (not isinstance(ids, list) or len(ids) > 200
            or any(not isinstance(item, str) or not IDENTIFIER.fullmatch(item) for item in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("提交前的评论编号不完整或存在歧义")
    if not db.execute("INSERT OR IGNORE INTO comment_checks(command_id,attempt,note,seen) VALUES (?,?,?,?)",
                      (command["id"], attempt["id"], target[5:], json.dumps(ids))).rowcount:
        raise ValueError("同一评论已经领取许可，请核对原结果")


def _reference(row, result):
    comment = result.get("comment_id")
    if result.get("note_id") != row["note"] or result.get("account_id") != row["principal"]:
        raise ValueError(INVALID)
    if "matched_text" in result:
        if not row["expected_text"] or result["matched_text"] != row["expected_text"]:
            raise ValueError(INVALID)
        if comment is None:
            return None
    if not isinstance(comment, str) or not IDENTIFIER.fullmatch(comment) or comment in json.loads(row["seen"]):
        raise ValueError(INVALID)
    return comment


def _confirmed(row, result, *, readback=False):
    if "preexisting_comment" in result:
        raise ValueError(INVALID)
    comment = _reference(row, result)
    url = result.get("url")
    if (result.get("state") != "confirmed" or not isinstance(url, str)
            or len(url) > 4096 or re.search(r"[\s\\\x00-\x1f]", url)):
        raise ValueError(INVALID)
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "www.xiaohongshu.com"
            or parsed.path not in {f"/{kind}/{row['note']}{suffix}"
                                   for kind in ("search_result", "explore") for suffix in ("", "/")}):
        raise ValueError(INVALID)
    if not comment and row["preexisting_id"]:
        # A later layout without numbers cannot distinguish this attempt from
        # the already observed text. Preserve the hold even for older clients.
        if readback:
            return None
        raise ValueError(INVALID)
    return {"state": "confirmed", "note_id": row["note"], "account_id": row["principal"],
            **({"comment_id": comment} if comment else {}),
            **({"matched_text": result["matched_text"]} if "matched_text" in result else {}),
            "url": "https://www.xiaohongshu.com/explore/" + row["note"],
            "evidence": "原帖评论的账号和正文均一致" if "matched_text" in result else "已核对目标笔记下当前账号的新评论：" + comment}


def _check(db, command):
    return db.execute("""SELECT c.*,a.principal,m.action_id,m.worker,m.result,d.command_id IS NOT NULL AS disputed,
        json_extract(m.payload,'$.text') AS expected_text, prior.comment_id AS preexisting_id
        FROM comment_checks c JOIN commands m ON m.id=c.command_id
        LEFT JOIN comment_conflicts d ON d.command_id=c.command_id
        LEFT JOIN comment_prior_matches prior ON prior.command_id=c.command_id
        JOIN write_attempts a ON a.id=c.attempt AND a.command_id=c.command_id
        JOIN write_permits p ON p.attempt=a.id AND p.operation='comment.create'
        WHERE c.command_id=?""", (command,)).fetchone()


def _remember_prior(db, row, result):
    previous = result.get("preexisting_comment")
    if (not row or result.get("state") != "unknown" or result.get("error") or result.get("error_code")
            or "comment_candidate" in result or "matched_text" in result or "comment_id" in result
            or not isinstance(previous, dict) or set(previous) != {"account_id", "note_id", "comment_id"}
            or previous["account_id"] != row["principal"] or previous["note_id"] != row["note"]
            or previous["comment_id"] not in json.loads(row["seen"])):
        raise ValueError(INVALID)
    db.execute("INSERT OR IGNORE INTO comment_prior_matches VALUES (?,?)", (row["command_id"], previous["comment_id"]))
    return row["preexisting_id"] or previous["comment_id"]


def guard(store, db, attempt, armed, result):
    if not armed and result["state"] in ("confirmed", "published", "submitted"):
        raise ValueError("尚未取得评论许可，不能登记成功")
    row = _check(db, attempt["command_id"])
    if "preexisting_comment" in result:
        _remember_prior(db, row, result)
    if not row:
        return result
    if result["state"] in ("confirmed", "published"):
        proof = _confirmed(row, result)
        return None if comment_conflicts.quarantine(store, db, row, proof) else proof
    if row["disputed"]:
        return None
    if row["proof"]:
        return json.loads(row["proof"])
    return result


def _bound(db, action):
    latest = db.execute("SELECT id FROM commands WHERE action_id=? ORDER BY rowid DESC LIMIT 1",
                        (action["id"],)).fetchone()
    row = latest and _check(db, latest[0])
    if not row or row["disputed"]:
        return None
    data = json.loads(action["data"])
    if data.get("account_id") == row["principal"] and data.get("target") == "note:" + row["note"]:
        return row
    return None


def baseline(db, action):
    row = _bound(db, action)
    if not row:
        return None
    snapshot = {"target": "note:" + row["note"], "ids": json.loads(row["seen"])}
    if row["preexisting_id"]:
        snapshot["preexisting_id"] = row["preexisting_id"]
    if row["checking"] is not None:
        snapshot["after_submit"] = True
    return snapshot


def _readback(row, result):
    if result.get("state") == "confirmed":
        if (not row or row["checking"] is None or "matched_text" not in result
                or result.get("error") or result.get("error_code")):
            raise ValueError(INVALID)
        return _confirmed(row, result, readback=True)
    if result.get("state") in {"published", "submitted"}:
        raise ValueError("只读检查不能确认评论发送成功")
    return None


def _resolved(tracking):
    # Earlier observations remain on their commands. Only current, actionable
    # evidence belongs in the review projection after a fresh proof arrives.
    current = {k: v for k, v in tracking.items() if k not in ("preexisting_id", "comment_candidate")}
    return {**current, "state": "done", "command_id": None, "next_check_at": None, "reason": "confirmed"}


def review(db, action, tracking, result, at):
    """Only a read following the original submission can complete an account/text match."""
    from ..review_queue import save
    row = _bound(db, action)
    previous = row["preexisting_id"] if row else None
    if "preexisting_comment" in result:
        previous = _remember_prior(db, row, result)
    proof = _readback(row, result)
    if proof:
        proof.update(verified_at=at, verified_by="page")
        db.execute("UPDATE actions SET state='confirmed',result=? WHERE id=?", (json.dumps(proof), action["id"]))
        save(db, action["id"], {**_resolved(tracking), "attempts": tracking.get("attempts", 0) + 1,
                                "checked_at": at})
        return
    candidate = result.get("comment_candidate")
    if candidate is not None:
        if (not row or result.get("state") != "unknown" or result.get("error") or result.get("error_code")
                or not isinstance(candidate, dict) or set(candidate) != {"account_id", "note_id", "comment_id"}):
            raise ValueError(INVALID)
        _reference(row, candidate)
    reason = "preexisting_comment" if previous else "unconfirmed"
    save(db, action["id"], {**tracking, "state": "needs_attention", "next_check_at": None, "command_id": None,
                            "comment_candidate": candidate, "preexisting_id": previous,
                            "attempts": tracking.get("attempts", 0) + 1,
                            "checked_at": at, "reason": "comment_candidate" if candidate else reason})


def _current_action(db, command, *, expired=False):
    action = db.execute("SELECT state,result FROM actions WHERE id=? AND kind='comment'",
                        (command["action_id"],)).fetchone()
    if not action or json.loads(action["result"]).get("manual_verification"):
        return False
    states = {"executing"} if expired else {"unknown", "submitted"}
    if action["state"] not in states:
        return False
    latest = db.execute("SELECT id FROM commands WHERE action_id=? ORDER BY rowid DESC LIMIT 1",
                        (command["action_id"],)).fetchone()
    return latest and latest[0] == command["id"]


def _finish_tracking(db, action):
    from ..review_queue import load, save
    tracking = load(db, action)
    if tracking:
        db.execute("UPDATE commands SET state='cancelled' WHERE kind='verify' AND id=? AND state='queued'",
                   (tracking.get("command_id"),))
        save(db, action, _resolved(tracking))


def recover(db, identity, worker, result):
    """A legacy or unbound receipt must never resolve an older unknown submission."""
    if result.get("state") != "confirmed":
        return None
    check = _check(db, identity)
    if not check:
        return None
    row = db.execute("""SELECT * FROM commands WHERE id=? AND worker=? AND kind='interact'
        AND (state='unknown' OR (state='done' AND json_extract(result,'$.state') IN ('unknown','submitted')))""",
        (identity, worker)).fetchone()
    if not row or not _current_action(db, row):
        return None
    result.update(_confirmed(check, result), late_receipt=True)
    _finish_tracking(db, row["action_id"])
    return row


def settle(store, db, command):
    """A completed, authenticated verification can survive loss of the final /ack."""
    if command["kind"] != "interact":
        return False
    row = _check(db, command["id"])
    if not row or row["disputed"] or not row["proof"]:
        return False
    expired = command["state"] == "running" and command["expires"] <= time.time()
    if not expired and command["state"] not in ("unknown", "done"):
        return False
    if not _current_action(db, command, expired=expired):
        return False
    from ..store import encoded
    from ..workspace_execution import release_account, sync_actions
    from .writes import record_receipt
    proof = json.loads(row["proof"])
    record_receipt(db, row["attempt"], proof)
    receipt = encoded({**proof, "late_receipt": True})
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (receipt, command["id"]))
    db.execute("UPDATE actions SET state='confirmed',result=? WHERE id=?", (receipt, command["action_id"]))
    _finish_tracking(db, command["action_id"])
    release_account(store, db, command["id"], command["worker"])
    db.execute("DELETE FROM operator.submissions WHERE command=?", (command["id"],))
    sync_actions(store, db)
    return True


def observe(store, db, command, data, body):
    from .writes import STALE, _matches

    if data["name"] != "verify_interaction" or command["kind"] != "interact":
        raise ValueError(STALE)
    attempt = db.execute("SELECT * FROM write_attempts WHERE command_id=?", (command["id"],)).fetchone()
    if not attempt or not _matches(attempt, body["write_attempt"]):
        raise ValueError(STALE)
    row = _check(db, command["id"])
    if not row:
        raise ValueError(STALE)
    if data["phase"] == "started":
        if row["checking"] is not None:
            raise ValueError(STALE)
        db.execute("UPDATE comment_checks SET checking=? WHERE attempt=?", (data["sequence"], row["attempt"]))
    elif data["phase"] == "failed" and isinstance(body.get("result"), dict) and "preexisting_comment" in body["result"]:
        if data["sequence"] != row["checking"]:
            raise ValueError(STALE)
        _remember_prior(db, row, body["result"])
    elif data["phase"] == "completed":
        if data["sequence"] != row["checking"] or not isinstance(body.get("result"), dict):
            raise ValueError(STALE)
        proof = _confirmed(row, body["result"])
        data["result"] = proof
        if comment_conflicts.quarantine(store, db, row, proof):
            return
        db.execute("UPDATE comment_checks SET proof=? WHERE attempt=?", (json.dumps(proof), row["attempt"]))
        settle(store, db, command)
