"""Match alternate text renderings of the same XHS notification without a platform ID."""

from collections import defaultdict
import json
import re

from .policy import now_iso

# XHS renders stickers as [名字R] text or an image with no textContent.
_STICKER = re.compile(r"\[[\u4e00-\u9fff]{1,10}R\]$")
_EXACT_TIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?")
_PENDING = {"auto", "manual", "review_generate", "review_pending"}


def signature(item):
    key = item.get("notification_key")
    if not isinstance(key, str) or not key.startswith("["):
        return None
    try:
        fields = json.loads(key)
    except ValueError:
        return None
    if not isinstance(fields, list) or len(fields) != 5 or not all(isinstance(v, str) for v in fields):
        return None
    user, note, hint, content, quote = fields
    if not user or user != item.get("sender_id") or not hint:
        return None
    if not quote and (hint != "评论了你的笔记" or note != (item.get("note_id") or "")):
        return None
    if not isinstance(item.get("content"), str) or not isinstance(item.get("text"), str):
        return None
    base = _STICKER.sub("", content).rstrip()
    if not base or (quote and not note and not item.get("platform_time")):
        return None
    return user, note, hint, base, quote


def compatible(first, second):
    # Only one may have a sticker. Two different reactions are distinct replies.
    if first.get("notification_aliases") or second.get("notification_aliases"):
        return False
    if bool(_STICKER.search(first["content"])) == bool(_STICKER.search(second["content"])):
        return False
    # An unquoted comment can lack both the note ID and the platform comment ID.
    # Require a precise clock for a new match, even if a later visit only shows the date.
    _, note, _, _, quote = json.loads(first["notification_key"])
    clocks = [item.get("platform_time") or "" for item in (first, second)]
    if not quote and not note:
        return clocks[0] == clocks[1] and bool(_EXACT_TIME.fullmatch(clocks[0]))
    times = [clock.removeprefix("约 ") for clock in clocks]
    return not all(times) or times[0] == times[1]


def combined(saved, incoming):
    # Keep the original target and message id for ownership, reviews and receipts.
    result = {**incoming, "id": saved["id"], "notification_key": saved["notification_key"]}
    if saved.get("notification_aliases"):
        result["notification_aliases"] = saved["notification_aliases"]
    elif saved["notification_key"] != incoming["notification_key"]:
        result["notification_aliases"] = [incoming["notification_key"]]
    if len(saved["content"]) > len(incoming["content"]):
        result.update(content=saved["content"], text=saved["text"])
    return result


def resolve(db, table, slot, account, items):
    """Reuse existing targets under the inbox writer transaction, before claiming a topic."""
    items = [dict(item) for item in items]
    groups = defaultdict(list)
    for item in items:
        item.pop("notification_aliases", None)
        key = signature(item)
        if key:
            groups[key].append(item)
    if not groups:
        return items
    senders = list({key[0] for key in groups})
    saved = defaultdict(list)
    for row in db.execute(
        f"SELECT item FROM {table} WHERE slot=? AND account=? AND kind='reply' "
        "AND json_extract(item,'$.sender_id') IN (SELECT value FROM json_each(?))",
        (slot, account, json.dumps(senders)),
    ):
        previous = json.loads(row["item"])
        key = signature(previous)
        if key in groups:
            saved[key].append(previous)

    for key, batch in groups.items():
        for item in batch:
            match = find_match(saved[key], item, len(batch))
            if match:
                item.update(combined(match, item))
    return items


def find_match(candidates, item, batch_size):
    # A previously observed key remains valid if a third, distinct reply arrives.
    key = item["notification_key"]
    observed = [
        old for old in candidates
        if key == old["notification_key"] or key in old.get("notification_aliases", [])
    ]
    if observed:
        return observed[0] if len(observed) == 1 else None
    if batch_size == 1 and len(candidates) == 1 and compatible(candidates[0], item):
        return candidates[0]
    return None


def migrate(db, shared):
    db.execute("CREATE INDEX IF NOT EXISTS inbound_reply_sender ON inbound_messages(slot,account,json_extract(item,'$.sender_id')) "
               "WHERE kind='reply'")
    merge_existing(db, shared)


def merge_existing(db, shared):
    """Fold unprocessed legacy pairs. Keep a copy of the original record in the audit trail."""
    groups = defaultdict(list)
    for row in db.execute("SELECT * FROM inbound_messages WHERE kind='reply' AND target LIKE 'notification:%' ORDER BY rowid"):
        item = json.loads(row["item"])
        key = signature(item)
        if key:
            groups[row["slot"], row["account"], key].append((row, item))
    for group in groups.values():
        if len(group) != 2:
            continue
        (first, saved), (second, incoming) = group
        if first["topic"] != second["topic"]:
            continue
        # Older clients can reinsert the alternate key before upgrading.
        known = incoming["notification_key"] in saved.get("notification_aliases", [])
        if not known and not compatible(saved, incoming):
            continue
        if not untouched(second) or not untouched(first):
            continue
        if not known and second["status"] == "review_pending" and first["status"] != "review_pending":
            first, second, saved, incoming = second, first, incoming, saved
        merge_pending(db, shared, first, second, saved, incoming)


def untouched(row):
    return (
        not row["action_id"] and row["status"] in _PENDING and not row["reply"]
        and all(entry.get("event") in ("proposal", "merged") for entry in json.loads(row["history"]))
    )


def merge_pending(db, shared, first, second, saved, incoming):
    if shared:
        claim = db.execute(
            "SELECT topic_id,action_id FROM account_claims WHERE account_id=? AND kind='reply' AND target=?",
            (second["slot"], second["target"]),
        ).fetchone()
        if claim and (claim["topic_id"] != second["topic"] or claim["action_id"]):
            return
        db.execute("DELETE FROM account_claims WHERE account_id=? AND kind='reply' AND target=?",
                   (second["slot"], second["target"]))
    stamp = now_iso()
    history = json.loads(first["history"])
    history.append({"event": "merged", "at": stamp, "text": "已归并同一回复的另一条通知", "original": dict(second)})
    merged = combined(saved, incoming)
    saved.update({field: merged[field] for field in ("notification_aliases", "text", "content")})
    db.execute(
        "UPDATE inbound_messages SET item=?,history=?,revision=revision+1,updated=? WHERE id=?",
        (json.dumps(saved), json.dumps(history), stamp, first["id"]),
    )
    db.execute("DELETE FROM inbound_messages WHERE id=?", (second["id"],))
