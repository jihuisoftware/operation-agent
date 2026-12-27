"""Manual website attempts stay fenced until an operator records a conclusion."""

import json
from uuid import uuid4

from . import messages, site_answers
from .policy import now_iso
from .web_automation import digest

OPERATIONS = {"site_attempt": {"confirmed"}, "site_conclude": {"result", "note", "confirmed"}}
RESULTS = {
    "replied": "人工核对已回复",
    "not_sent": "人工确认未发出，需重新复核草稿",
    "stop": "结果未确认，已结束处理且不再回复",
}
PENDING = "已登记在网站尝试回复，结果待核对，请勿重发"
KIND = "site_reply_result"


def _transition(db, review, status, reason, event, at):
    # The shared timeline has no draft, site identifiers or private notes.
    item = {"event": event, "actor": "operator", "at": at, "text": reason}
    db.execute(
        """UPDATE directory.inbound_messages
               SET status=?, reason=?, updated=?, revision=revision+1,
                   history=json_insert(history,'$[#]',json(?)) WHERE id=?""",
        (status, reason, at, json.dumps(item, ensure_ascii=False), review.ident),
    )


def _begin(store, db, review):
    from . import site_reply

    if review.state != "reviewed":
        raise messages.Conflict(site_reply.STALE)
    at = now_iso()
    site_reply.save(
        store,
        db,
        review,
        "checking",
        text=review.draft["text"],
        reviewed_at=review.draft.get("reviewed_at"),
        reported_at=at,
        attempt=uuid4().hex,
    )
    _transition(db, review, "site_checking", PENDING, "site_attempt", at)


def _conclude(store, db, review, body):
    from . import site_reply
    from .collection_ledger import write

    if review.state != "checking":
        raise messages.Conflict(site_reply.STALE)
    result = body["result"]
    if not isinstance(result, str) or result not in RESULTS:
        raise ValueError("请明确选择核对结论")
    note = site_reply.safe_text(body["note"], 300)
    original = review.draft
    if original["state"] == "observed" and result == "not_sent":
        raise messages.Conflict("网页已有本人回复的线索，不能退回重发。请核对后办结或停止处理。")
    at = now_iso()
    record = {
        "result": result,
        "note": note,
        "at": at,
        "reported_at": original["reported_at"],
        "principal": review.book[-1],
        "observation": original.get("observation"),
    }
    write(store, db, KIND, "site-result:" + review.ident + ":" + original["attempt"], record)
    if result == "not_sent":
        # Reopening a confirmed non-send does not reapprove the old text.
        site_reply.save(store, db, review, "suggested", text=original["text"])
        status = "working"
    else:
        db.execute(
            "DELETE FROM objects WHERE kind=? AND id=?", (site_reply.KIND, site_reply.key(review.ident))
        )
        status = "handled"
    _transition(db, review, status, RESULTS[result], "site_conclude", at)


def change(store, db, review, body):
    if body["confirmed"] is not True:
        raise ValueError("请确认实际操作与本地登记一致")
    if body["operation"] == "site_attempt":
        _begin(store, db, review)
    else:
        _conclude(store, db, review, body)
    return {"ok": True}


def history(store, db, row):
    try:
        book, account, _ = site_answers.account(store, db, row["kind"].partition(":")[0])
    except ValueError:
        return []
    if account != row["account"] or row["slot"] != book[1] or row["topic"] != book[0]:
        return []
    items = db.execute(
        """SELECT data FROM objects WHERE kind=? AND id GLOB ?
                        AND json_extract(data,'$.principal')=? ORDER BY rowid DESC""",
        (KIND, "site-result:" + row["id"] + ":*", digest(account)),
    )
    return [
        {key: data.get(key) for key in ("result", "note", "at", "reported_at", "observation")}
        for data in (json.loads(item[0]) for item in items)
    ]
