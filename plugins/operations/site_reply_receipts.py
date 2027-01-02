"""Read back a local comment approval without issuing a new grant or querying a website."""
import json

from . import messages, platform_checks, web_control
from .business_run import active
from .web_automation import DIGEST, digest

STALE = "请在原业务和办理主题核对本次回复批准"


def handle(review):
    # A receipt selector is not the review token used for sending.
    return digest(["site-send-receipt", review.ident, review.message, review.token])


def proof(store, row, receipt, command, payload):
    scope = store.scope
    item = json.loads(row["item"])
    return digest([
        "site-send-v1", receipt, scope["business_id"], scope["id"], scope["run_epoch"],
        row["slot"], row["account"], row["kind"], row["id"], row["created"], row["target"],
        item.get("text"), item.get("reply_target"), command, payload["approval_scope"],
        payload["site_delivery"], payload["origin"], payload["proposal"],
    ])


def _matches(store, db, row, event, receipt):
    from .site_delivery import SOURCE, _current_target

    command = event["command"]
    saved = db.execute("SELECT payload FROM commands WHERE id=? AND kind='message_review'",
                       (command,)).fetchone()
    if not saved:
        return False
    payload = json.loads(saved[0])
    target = _current_target(json.loads(row["item"]))
    if (not target or payload.get("site_delivery") != target or payload.get("source") != SOURCE
            or payload.get("verify_only") is not False or payload.get("kind") != "reply"
            or payload.get("message_id") != row["id"] or payload.get("account_id") != row["account"]
            or payload.get("target") != row["target"] or payload.get("platform") != row["kind"].partition(":")[0]):
        return False
    if not platform_checks.binding(store, db, payload["platform"], payload):
        return False
    return proof(store, row, receipt, command, payload) == event["approval_proof"]


def status(store, ident, receipt):
    if not store.workspace or not isinstance(receipt, str) or not DIGEST.fullmatch(receipt):
        raise ValueError(STALE)
    with store.connection() as db:
        db.execute("BEGIN")
        row = messages.lookup(store, db, ident, account_view=True)
        if (row["read_only"] or not active(store, db) or row["topic"] != store.scope["id"]
                or row["slot"] != store.scope["account"] or web_control.scope_account(store, db) != row["slot"]):
            raise ValueError(STALE)
        # A follow-up read has a different command. A later explicit send
        # replaces the approval we can safely associate with the open view.
        history = json.loads(row["history"])
        event = next((entry for entry in reversed(history) if entry.get("event") == "site_send"), None)
        if not event or not event.get("approval_proof"):
            return {"state": "unconfirmed"}
        return {"state": "recorded" if _matches(store, db, row, event, receipt) else "conflict"}
