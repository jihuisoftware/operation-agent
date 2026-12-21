"""Keep an unresolved Android transfer tied to its manuscript across trial dates."""
from dataclasses import dataclass, field
import json

from .portable_effects import _reference
from .portable_handoffs import fingerprint

CONFLICT = "本主题的同文样稿仍有手机交接待核对，请先处理原交接"


def candidate(store, db, draft):
    row = db.execute("""SELECT data FROM directory.resources
                     WHERE kind='candidate' AND business_id=? AND id=?""",
                     (store.scope["business_id"], draft.get("candidate_id"))).fetchone()
    return scoped(store, draft, row[0] if row else None)


def scoped(store, draft, raw):
    value = json.loads(raw) if raw else {}
    if value.get("topic_id") != store.scope["id"] or value.get("platform") != draft.get("platform"):
        return {}
    return value


def live(draft, platform):
    return (platform.get("status") == "trial" and platform.get("account") == draft.get("account")
            and platform.get("started") == draft.get("trial_started"))


def _manual(draft):
    return (draft.get("account") == "人工发布" and draft.get("platform") not in (None, "xiaohongshu")
            and not draft.get("debug_id") and not draft.get("content_id") and not draft.get("restored_trial")
            and draft.get("visibility", "public") == "public" and bool(draft.get("trial_started"))
            and all(isinstance(draft.get(field), str) and draft[field].strip() for field in ("title", "body")))


def original(key, draft, mark):
    return (_manual(draft) and key == f"trial:{draft.get('candidate_id')}:{draft.get('day')}"
            and mark.get("held") and mark.get("effect") == fingerprint(draft))


def permit(key, draft, platform, mark, action):
    # Legacy holds without a recorded digest retain only the original live workflow.
    if live(draft, platform):
        return action == "trial_list" or not (mark.get("held") and mark.get("effect")) or original(key, draft, mark)
    return (bool(platform) and action in {"trial_list", "trial_clear", "release"}
            and original(key, draft, mark))


@dataclass
class Handoffs:
    pending: dict = field(default_factory=dict)
    changes: dict = field(default_factory=dict)


def snapshot(db):
    # The caller owns a topic snapshot or the write lock. Never search another topic for text.
    rows = db.execute("""SELECT d.id,d.data,h.data,r.id FROM objects h JOIN objects d
        ON d.id=substr(h.id,length('trial-handoff:')+1) AND d.kind='platform_draft'
        LEFT JOIN objects r ON r.id='receipt:'||d.id AND r.kind='platform_receipt'
        WHERE h.kind='trial_handoff'
        ORDER BY h.created,h.id""")
    result = Handoffs()
    for key, raw, value, receipt in rows:
        draft = json.loads(raw)
        mark = json.loads(value)
        effect = mark.get("effect")
        if not effect and _manual(draft):
            effect = fingerprint(draft)
        if not effect:
            continue
        result.changes.setdefault(effect, []).append((key, mark.get("generation"), bool(receipt)))
        if mark.get("held") and not receipt:
            result.pending.setdefault(effect, (key, draft.get("day")))
    return result


def duplicate(effects, key, draft):
    if not effects.pending or not _manual(draft):
        return None
    owner = effects.pending.get(fingerprint(draft))
    if owner and owner[0] != key:
        return {"day": owner[1], "reference": _reference(owner[0])}
    return None
