"""Single-comment consent, immutable targets and read-only reconciliation for public web replies."""

import json
import re
import time
from uuid import uuid4

from . import message_review, messages, scheduled_inboxes, web_control
from .business_run import active
from .lesson_privacy import sensitive
from .policy import local_day, stored_policy
from .session_authority import revision
from .web_automation import digest
from .workspace_execution import check_running

STALE = "原评论、账号或回复授权已变化，请重新核对"
UNKNOWN = "回复结果未确认，请只读核对原评论，勿重复发送"
CHECK_EXPIRED = "原评论、账号或网页授权已变化，本次核对已失效，请勿重复发送"
SOURCE = "site_reply"
ID = re.compile(r"[a-zA-Z0-9_.-]{1,128}")


def _reviewable(text, comment):
    # Both inbox adapters retain only the first 2,000 characters for review.
    return (isinstance(text, str) and isinstance(comment, str) and 1 <= len(comment.strip()) <= 2000
            and comment in text[:2000] and not sensitive(text[:2000], keyword=True)
            and not sensitive(comment.strip(), keyword=True))


def _current_target(item):
    candidate = item.get("reply_target")
    if isinstance(candidate, dict) and _reviewable(item.get("text"), candidate.get("comment")):
        return candidate
    return None


def target(item, site, source):
    """Only a native identifier and a distinct, full public comment can become a reply target."""
    if source != "reply" or not isinstance(item.get("native"), str) or not ID.fullmatch(item["native"]):
        return {}
    native = item["native"]
    comment, tab = item.get("comment"), item.get("tab", "")
    if not _reviewable(item.get("text"), comment):
        return {}
    if site in ("weibo", "bilibili"):
        expected = "评论" if site == "weibo" else "reply"
        if tab != expected or item["id"] != json.dumps([tab, native], ensure_ascii=False, separators=(",", ":")):
            return {}
    elif tab or item["id"] != native:
        return {}
    return {"reply_target": {"native": native, "comment": comment, "tab": tab}}


def can_send(row, review):
    item = json.loads(row["item"])
    return bool(row["status"] == "manual" and review.state == "reviewed" and review.policy["allowed"]["reply"]
                and _current_target(item) and not row["account"].startswith("web-"))


def _scope(store, db, row, *, writing):
    if not store.workspace or not active(store, db) or web_control.scope_account(store, db) != row["slot"]:
        raise messages.Conflict(STALE)
    site = row["kind"].partition(":")[0]
    slot = store.scope["account"]
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if (not policy["enabled"] or policy["paused"] or row["topic"] != store.scope["id"]
            or row["slot"] != slot or "reply" not in scheduled_inboxes.sources_for(policy, site)):
        raise messages.Conflict(STALE)
    if writing and (not policy["allowed"]["reply"] or
                    (policy["deadline"] and local_day(policy) > policy["deadline"][:10])):
        raise messages.Conflict("计划未授权回复或已经过期")
    check_running(store, web=True, db=db)
    bound = scheduled_inboxes.binding(store, db, site)
    item = json.loads(row["item"])
    if not _current_target(item) or row["account"] != bound["identity"] or row["account"].startswith("web-"):
        raise messages.Conflict(STALE)
    stamp = digest([
        bound["binding"], store.scope["run_epoch"], version, row["id"], row["target"], item["text"],
        item["reply_target"], revision(db, "binding", store.scope["business_id"]),
        revision(db, "scheduled_login", slot + ":" + site), revision(db, "inbox_selection", "manual"),
    ])
    return policy, {
        "platform": site, "account_id": row["account"], "message_id": row["id"], "target": row["target"],
        "policy_version": version, "origin": bound["origin"], "site_delivery": item["reply_target"],
        "approval_scope": stamp, "kind": "reply", "source": SOURCE,
    }


def _enqueue(store, db, row, *, review=None, original=None):
    verify = review is None
    text = original["proposal"]["reply"] if verify else review.draft["text"]
    policy, payload = _scope(store, db, row, writing=not verify)
    if original and any(original[k] != payload[k] for k in ("site_delivery", "platform", "account_id", "origin", "target")):
        raise messages.Conflict(STALE)
    if original and "reply_recovery" in original:
        payload["reply_recovery"] = original["reply_recovery"]
    return queue(store, db, row, policy, payload, text, review=review)


def queue(store, db, row, policy, payload, text, *, review):
    verify = review is None
    payload.update(verify_only=verify, previously_verified={}, proposal={"actions": ["reply"], "reply": text})
    if "reply_recovery" in payload:
        from .site_reply_recovery import session, verify as verify_source
        payload["recovery_session"] = session(store, db, payload)
        verify_source(store, db, payload)
    command = message_review.enqueue(store, db, row, payload, policy, uuid4().hex)
    event = {"event": "site_verify" if verify else "site_send", "command": command}
    if not verify:
        from . import site_reply_receipts

        event["approval_proof"] = site_reply_receipts.proof(
            store, row, site_reply_receipts.handle(review), command, payload
        )
    message_review.update(store, db, row, "review_queued", event,
                          "等待只读核对" if verify else "已批准单条回复，等待网页执行")
    return {"ok": True}


def send(store, db, review, body):
    row = messages.lookup(store, db, review.ident, account_view=True)
    if body["confirmed"] is not True or not can_send(row, review):
        raise messages.Conflict(STALE)
    return _enqueue(store, db, row, review=review)


def _latest(db, row):
    event = json.loads(row["history"])[-1]
    if event.get("event") not in ("site_verify", "site_send", "site_receipt"):
        return None
    return db.execute("SELECT * FROM commands WHERE kind='message_review' AND id=? "
                      "AND json_extract(payload,'$.source')=? AND json_extract(payload,'$.message_id')=?",
                      (event["command"], SOURCE, row["id"])).fetchone()


def status(db, row):
    if row["status"] not in ("review_queued", "review_verify", "handled") or not json.loads(row["history"]):
        return None
    cmd = _latest(db, row)
    if not cmd:
        return None
    return _progress(row, cmd)


def _progress(row, cmd):
    payload = json.loads(cmd["payload"])
    pending = cmd["state"] in ("queued", "running")
    expired = pending and cmd["expires"] <= time.time()
    unclaimed = cmd["worker"] is None and not payload["verify_only"]
    if row["status"] == "handled":
        state = "confirmed"
    elif unclaimed and (cmd["state"] == "cancelled" or (expired and cmd["state"] == "queued")):
        state = "cancelled"
    elif pending and not expired:
        state = "checking" if payload["verify_only"] else "queued"
    else:
        state = "unknown"
    view = {"state": state, "reply": payload["proposal"]["reply"]}
    if state in ("unknown", "confirmed", "checking"):
        from .portable_site_replies import effect
        if key := effect(payload, "reply"):
            view["transfer_reference"] = key[:16]
    error = json.loads(cmd["result"]).get("error_code")
    if expired or error == "COMMAND_EXPIRED":
        view["timeout"] = "check" if payload["verify_only"] else "pickup" if unclaimed else "send"
    if state == "unknown":
        if _current_target(json.loads(row["item"])) != payload["site_delivery"]:
            view["target_changed"] = True
        elif error == "SITE_CHECK_EXPIRED":
            view["check_expired"] = True
    return view


def _recover(store, db, ident, body, expected):
    from .command_interruptions import expire

    row = messages.lookup(store, db, ident, account_view=True)
    if (not active(store, db) or row["topic"] != store.scope["id"]
            or messages.present(row)["revision"] != body["revision"]
            or (status(db, row) or {}).get("state") != expected):
        raise messages.Conflict(STALE)
    command = _latest(db, row)
    if expected == "cancelled" and _armed(db, command):
        raise messages.Conflict(STALE)
    if command["state"] in ("queued", "running"):
        # No worker has swept this timeout. Validate the version the user saw
        # before expiry appends its receipt, under the same write reservation.
        expire(store, db, command_id=command["id"])
        current = messages.lookup(store, db, ident, account_view=True)
        event = json.loads(current["history"])[-1]
        if (current["revision"] != row["revision"] + 1 or event.get("event") != "site_receipt"
                or event.get("command") != command["id"]
                or current["status"] != ("manual" if expected == "cancelled" else "review_verify")):
            raise messages.Conflict(STALE)
        row = current
    return row, json.loads(command["payload"])


def release_cancelled(store, ident, body):
    """Only unclaimed, cancelled requests can return directly to a reviewed draft."""
    if set(body) != {"operation", "revision"}:
        raise ValueError(STALE)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row, _ = _recover(store, db, ident, body, "cancelled")
        if row["status"] != "manual":
            message_review.update(store, db, row, "manual", {"event": "site_cancelled"}, "网页未领取，请重新复核")
    return {"ok": True}


def recheck(store, ident, body):
    if set(body) != {"operation", "revision"}:
        raise ValueError(STALE)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row, prior = _recover(store, db, ident, body, "unknown")
        return _enqueue(store, db, row, original=prior)


def verify_command(store, db, command, payload):
    if not message_review.current_request(store, db, command, payload) or web_control.interruption(store, db, payload):
        raise messages.Conflict(STALE)
    row = messages.lookup(store, db, payload["message_id"], account_view=True)
    _, live = _scope(store, db, row, writing=not payload["verify_only"])
    if any(payload.get(k) != value for k, value in live.items()):
        raise messages.Conflict(STALE)
    if "reply_recovery" in payload:
        from .site_reply_recovery import verify
        verify(store, db, payload)


def _confirmed(result, payload):
    proof = result.get("evidence")
    if result.get("state") != "confirmed" or not isinstance(proof, dict):
        return False
    ident = proof.get("reply_id")
    return bool(result.get("account_id", payload["account_id"]) == payload["account_id"]
                and isinstance(ident, str) and ID.fullmatch(ident)
                and ident != payload["site_delivery"]["native"]
                and proof.get("native") == payload["site_delivery"]["native"]
                and proof.get("author") == payload["account_id"]
                and proof.get("text") == payload["proposal"]["reply"])


def readback(store, db, command, payload, result):
    from .execution_pause import ExecutionPaused

    # A read can finish after a handover or account switch. This check must
    # not discard evidence of an already permitted write.
    if payload["verify_only"]:
        try:
            verify_command(store, db, command["id"], payload)
        except (ExecutionPaused, ValueError, KeyError):
            return {"state": "unknown", "error_code": "SITE_CHECK_EXPIRED",
                    "error": CHECK_EXPIRED, "submitted": False}
    return normalize_receipt(db, command, payload, result)


def normalize_receipt(db, command, payload, result):
    if result.get("state") != "confirmed" and not result.get("verified"):
        return result
    if _confirmed(result, payload) and (payload["verify_only"] or _armed(db, command)):
        return {**result, "verified": {"reply": "原评论已确认"}}
    return {"state": "unknown", "error": UNKNOWN, "submitted": not payload["verify_only"]}


def _armed(db, command):
    return db.execute("""SELECT 1 FROM write_permits p JOIN write_attempts a ON a.id=p.attempt
                          WHERE a.command_id=? AND p.operation='reply'""", (command["id"],)).fetchone()


def accept(store, db, command, payload, result):
    if not message_review.current_request(store, db, command["id"], payload):
        return
    row = messages.lookup(store, db, payload["message_id"])
    armed = _armed(db, command)
    verified = _confirmed(result, payload) and (armed or payload["verify_only"])
    if verified:
        state, reason = "handled", "已在原评论核实本人回复"
        if "reply_recovery" in payload:
            from .site_reply_recovery import settle
            settle(store, db, payload)
        db.execute("UPDATE directory.inbound_messages SET reply=? WHERE id=?",
                   (payload["proposal"]["reply"], row["id"]))
    elif not armed and not payload["verify_only"] and not result.get("submitted"):
        state, reason = "manual", "未发放发送许可，需重新核对原评论"
    elif payload["verify_only"] and result.get("error_code") == "SITE_CHECK_EXPIRED":
        state, reason = "review_verify", CHECK_EXPIRED
    else:
        state, reason = "review_verify", UNKNOWN
    message_review.update(store, db, row, state, {"event": "site_receipt", "command": command["id"],
                                                 "text": reason}, reason)
