"""Reconstruct charge attribution from the owning topic, never from today's slot login."""
from contextlib import closing
import json
import sqlite3

from . import principals, site_reply_holds, site_reply_quota


def _read(db, charge):
    prefix = charge["topic_id"] + ":"
    if charge["id"].startswith(prefix):
        identity = charge["id"][len(prefix):]
        row = db.execute("SELECT data FROM actions WHERE kind=? AND id=?", (charge["kind"], identity)).fetchone()
    else:
        identity = charge["id"]
        row = db.execute("SELECT payload FROM commands WHERE kind='message_review' AND id=?", (identity,)).fetchone()
    if not row:
        return None
    payload = json.loads(row[0])
    if (not payload.get("target") or not payload.get("account_id")
            or payload.get("kind", payload.get("source")) != charge["kind"] or payload.get("verify_only")):
        return None
    return identity, payload


def _restore(root, db, topic):
    path = (root / topic["file"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("账号历史文件不属于当前配置")
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as ledger:
        ledger.execute("BEGIN")
        if not ledger.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ownership'").fetchone():
            return
        owner = ledger.execute("SELECT business_id,topic_id FROM ownership").fetchone()
        if owner != (topic["business_id"], topic["id"]):
            raise ValueError("账号历史与主题归属不匹配")
        site_reply_holds.restore(db, ledger)
        for charge in db.execute("SELECT * FROM charges WHERE topic_id=? AND account_id!=''", (topic["id"],)):
            source = _read(ledger, charge)
            if source:
                identity, payload = source
                principals.record(db, charge["account_id"], topic["id"], payload, charge["id"], identity, prefix="")
        # A cancelled draft can donate its charge to a new publication in a different topic.
        # The second attempt still needs its own history entry even without a new charge.
        for item in db.execute("SELECT account_id,action_id FROM account_actions WHERE topic_id=? AND kind='publish'",
                               (topic["id"],)):
            row = ledger.execute("SELECT data FROM actions WHERE kind='publish' AND id=?", (item["action_id"],)).fetchone()
            if row:
                payload = json.loads(row[0])
                if payload.get("account_id") and payload.get("target"):
                    principals.record(db, item["account_id"], topic["id"], payload, None, item["action_id"], prefix="")


def restore(directory, db, *, upgrade):
    """An older binary may write ordinary charges even after the initial schema upgrade."""
    pending = ("SELECT topic FROM principal_imports UNION ALL SELECT topic FROM site_reply_imports UNION ALL "
               + site_reply_quota.PENDING)
    if not upgrade and not db.execute(pending + " LIMIT 1").fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if upgrade:
        candidates = """SELECT topic_id FROM charges WHERE account_id!=''
                        UNION SELECT topic_id FROM account_actions WHERE kind='publish'"""
    else:
        candidates = pending
    topics = db.execute(f"SELECT id,business_id,file FROM topics WHERE id IN ({candidates})").fetchall()
    for topic in topics:
        _restore(directory.root, db, topic)
    db.execute("DELETE FROM principal_imports")
    db.execute("DELETE FROM site_reply_imports")
