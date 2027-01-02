"""Explicit read-only recovery of one permitted reply in its original topic."""
import json
from urllib.parse import urlsplit

from . import messages, site_delivery, web_control
from .execution_pause import ExecutionPaused
from .portable_site_replies import effect
from .web_automation import digest


def source_key(command, payload):
    return digest(["site-reply-source", command, payload["approval_scope"], payload["proposal"]["reply"]])


def _origin(url):
    # Blocking a potential duplicate treats www as an alias. Reading text
    # from the old approval requires the exact HTTPS origin instead.
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or 443


def _records(store, db, current):
    return db.execute("""SELECT m.*, c.payload AS original, c.id AS original_id
        FROM commands c JOIN write_attempts a ON a.command_id=c.id
        JOIN write_permits p ON p.attempt=a.id AND p.operation='reply'
        JOIN directory.inbound_messages m ON m.id=json_extract(c.payload,'$.message_id')
        WHERE c.kind='message_review' AND json_extract(c.payload,'$.source')='site_reply'
        AND json_extract(c.payload,'$.verify_only')=0
        AND json_extract(c.payload,'$.site_delivery.native')=? AND json_extract(c.payload,'$.account_id')=?
        AND c.state NOT IN ('queued','running') AND m.topic=? AND m.id!=?
        AND m.slot=a.account AND m.account=a.principal AND m.account=? AND m.kind=a.platform||':reply'
        AND m.status='review_verify' AND m.action_id=''""",
        (current["site_delivery"]["native"], current["account_id"], store.scope["id"],
         current["message_id"], current["account_id"]))


def _matches(db, row, old, current):
    from .site_reply import public_comment

    if (old["platform"] == current["platform"] or not old["platform"].startswith("manual-")
            or old["platform"] + ":reply" != row["kind"] or old["target"] != row["target"]
            or _origin(old["origin"]) != _origin(current["origin"])
            or old["site_delivery"] != current["site_delivery"]
            or site_delivery._current_target(json.loads(row["item"])) != old["site_delivery"]
            or not public_comment(old["proposal"]["reply"])):
        return False
    latest = site_delivery._latest(db, row)
    return bool(latest and latest["state"] not in ("queued", "running")
                and any(event.get("event") == "site_send" and event.get("command") == row["original_id"]
                        for event in json.loads(row["history"])))


def _find(store, db, current):
    match = None
    for row in _records(store, db, current):
        old = json.loads(row["original"])
        if not _matches(db, row, old, current):
            continue
        if match:
            return None
        match = (row, old, dict(source=source_key(row["original_id"], old), revision=row["revision"]))
    return match


def session(store, db, payload):
    from .site_answers import account

    _, actor, stamp = account(store, db, payload["platform"])
    if actor != payload["account_id"]:
        raise messages.Conflict(site_delivery.STALE)
    selected = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    return digest([stamp, selected[0] if selected else None, web_control.revision(store, db)])


def _proof(store, db, current, binding, review):
    return digest(["recover-reply", current["approval_scope"], binding, review.token, session(store, db, current)])


def offer(store, db, row, review):
    if row["status"] != "manual" or not site_delivery._current_target(json.loads(row["item"])):
        return None
    try:
        _, current = site_delivery._scope(store, db, row, writing=False)
        match = _find(store, db, current)
        if match:
            return dict(proof=_proof(store, db, current, match[2], review), reference=effect(current, "reply")[:16])
    except (ExecutionPaused, ValueError):
        return None
    return None


def start(store, db, review, proof):
    row = messages.lookup(store, db, review.ident, account_view=True)
    if (row["status"] != "manual" or review.state == "pending"
            or not review.book[2].startswith("manual-")):
        raise messages.Conflict(site_delivery.STALE)
    policy, current = site_delivery._scope(store, db, row, writing=False)
    match = _find(store, db, current)
    if not match or proof != _proof(store, db, current, match[2], review):
        raise messages.Conflict(site_delivery.STALE)
    _, old, binding = match
    current["reply_recovery"] = binding
    return site_delivery.queue(store, db, row, policy, current, old["proposal"]["reply"], review=None)


def verify(store, db, payload):
    match = _find(store, db, payload)
    if (not payload["verify_only"] or not match or match[2] != payload["reply_recovery"]
            or payload.get("recovery_session") != session(store, db, payload)
            or match[1]["proposal"]["reply"] != payload["proposal"]["reply"]):
        raise messages.Conflict(site_delivery.STALE)
    return match[0]


def settle(store, db, payload):
    from . import message_review

    old = verify(store, db, payload)
    db.execute("UPDATE directory.inbound_messages SET reply=? WHERE id=?",
               (payload["proposal"]["reply"], old["id"]))
    message_review.update(store, db, old, "handled", {"event": "site_receipt", "command": old["original_id"],
                          "recovered": True}, "重新添加网站后已只读核实本人回复")
