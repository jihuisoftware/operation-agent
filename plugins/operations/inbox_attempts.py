"""Durable, anonymous drafting slots for one public inbox run."""
from collections import Counter

from . import messages
from .web_automation import digest

LIMIT = 3
STALE = "本轮收件已结束或拟稿名额已使用，请核对执行回执"


def _key(review, run):
    return digest(["draft-attempt", run, review.request["scheduled_read"][0], review.ident])


def reserve(db, review, run):
    # This insert shares the immediate transaction with the pending draft
    # and the rotation update. A failed model turn cannot free a slot.
    key = _key(review, run)
    site = digest(["draft-site", run, review.request["platform"]])
    inserted = db.execute("""INSERT INTO inbox_draft_attempts(run_id,reservation,site,outcome)
        SELECT ?,?,?,'pending' WHERE
        (SELECT count(*) FROM inbox_draft_attempts WHERE run_id IS ?) < ?
        AND NOT EXISTS (SELECT 1 FROM inbox_draft_attempts WHERE run_id IS ? AND reservation=?)""",
        (run, key, site, run, LIMIT, run, key))
    if not inserted.rowcount:
        raise messages.Conflict(STALE)


def finish(db, review, run, outcome):
    changed = db.execute("""UPDATE inbox_draft_attempts SET outcome=?
                            WHERE run_id IS ? AND reservation=? AND outcome='pending'""",
                         (outcome, run, _key(review, run)))
    if not changed.rowcount:
        raise messages.Conflict(STALE)


def summary(db, anchor):
    rows = db.execute("SELECT site,outcome FROM inbox_draft_attempts WHERE run_id=?", (anchor["id"],)).fetchall()
    if not rows:
        return None
    counts = Counter(outcome for _, outcome in rows)
    pending = counts["pending"] if anchor["state"] == "running" else 0
    return dict(reserved=len(rows), limit=LIMIT, sites=len({site for site, _ in rows}),
                suggested=counts["suggested"], question=counts["question"],
                pending=pending, incomplete=counts["pending"] - pending)
