"""Recover a migrated manuscript only after checking the original creative account."""
import json
import re

from . import asset_consent, content_release, creative_cards
from .creative_writing import card_of
from .operator_memory import identity
from .store import encoded
from .writing_drafts import DraftConflict

KIND = "creative_transfer"
FORMAT = 8
INVALID = "创作卡与备份稿件不一致，请使用完整备份"
STALE = "原账号、素材或稿件已变化，请重新核对迁移稿件"


def _marker(db, key):
    row = db.execute("SELECT data FROM objects WHERE kind=? AND id=?", (KIND, "creative-transfer:" + key)).fetchone()
    if not row:
        return None
    # Ownership triggers add local scope fields after installation.
    stored = json.loads(row[0])
    return {field: stored[field] for field in ("slot", "edition")}


def _eligible(row):
    return row["kind"] == "content" and not row["data"].get("kanban_target") and bool(card_of(row["data"]))


def _edition(business, topic, slot, key, value):
    return identity(KIND, business, topic, slot, key, content_release.fingerprint(value))


def envelope(topics, base):
    # An old importer would silently drop the proof and permanently orphan the card.
    if any("creative_origin" in row for topic in topics for row in topic["objects"]):
        return {**base, "schema": FORMAT, "creative_base": base["schema"]}
    return base


def unwrap(data):
    if data["schema"] != FORMAT:
        if "creative_base" in data:
            raise ValueError(INVALID)
        return data
    base = data.get("creative_base")
    if type(base) is not int or base not in (2, 3, 4, 5, 6, 7):
        raise ValueError(INVALID)
    if not any(_eligible(row) for topic in data["topics"] for row in topic["objects"]):
        raise ValueError(INVALID)
    return {**data, "schema": base}


def capture(db, scope, row):
    if not _eligible(row):
        return
    # Keep the original opaque slot across repeated moves, not an account
    # record, login or authorization. Only the original principal can match it.
    previous = _marker(db, row["id"])
    slot = scope["account"]
    row["creative_origin"] = previous or {
        "slot": slot, "edition": _edition(scope["business_id"], scope["id"], slot, row["id"], row["data"]),
    }


def verify(data, topic, row):
    required = data["schema"] == FORMAT and _eligible(row)
    if required != ("creative_origin" in row):
        raise ValueError(INVALID)
    if not required:
        return
    origin = row["creative_origin"]
    value = row["data"]
    card = card_of(value)
    if (row["kind"] != "content" or not isinstance(origin, dict) or set(origin) != {"slot", "edition"}
            or not isinstance(origin["slot"], str) or not re.fullmatch("[a-f0-9]{32}", origin["slot"])
            or not isinstance(card, dict) or not card.get("scope")
            or card.get("revision") != identity({k: v for k, v in card.items() if k != "revision"})
            or origin["edition"] != _edition(data["business"], topic["id"], origin["slot"], row["id"], value)):
        raise ValueError(INVALID)


def restore(db, row):
    if "creative_origin" in row:
        db.execute("INSERT INTO objects VALUES (?,?,?,?)",
                   ("creative-transfer:" + row["id"], KIND, encoded(row["creative_origin"]), row["created"]))


def _owner(store, db, policy, value):
    from .writing_preferences import binding

    origin = _marker(db, value["id"])
    if not origin:
        return False
    business, topic, _, account, site = binding(store, db, policy, "xiaohongshu")
    slot = origin["slot"]
    return bool(account and card_of(value)["scope"] == identity(business, topic, slot, account, site)
                and origin["edition"] == _edition(business, topic, slot, value["id"], value))


def offer(store, db, owner, policy, value):
    if not _owner(store, db, policy, value):
        return None
    consent = asset_consent.revisions(db, value, store)
    if consent is None:
        raise ValueError("请先重新授权原稿配图，再核对迁移的创作卡")
    return dict(action="rebind", revision=identity("creative-transfer", owner.stamp, value["id"],
                content_release.fingerprint(value), consent))


def rebind(store, db, owner, policy, value, revision):
    key = value["id"]
    try:
        current = offer(store, db, owner, policy, value)
    except ValueError as exc:
        raise DraftConflict(STALE) from exc
    if not current or current["revision"] != revision:
        raise DraftConflict(STALE)
    card = card_of(value)
    if card.get("asset_id"):
        if card["asset_id"] not in value["asset_ids"]:
            raise DraftConflict(STALE)
        consent = asset_consent.revisions(db, {"asset_ids": [card["asset_id"]]}, store)
        if consent is None:
            raise DraftConflict(STALE)
        card = dict(card, consent=consent)
    bind_card(value, card, owner)
    db.execute("DELETE FROM objects WHERE kind=? AND id=?", (KIND, "creative-transfer:" + key))


def bind_card(value, card, owner):
    current = creative_cards.finalize(dict(card, scope=owner.scope))
    value["selected_topic"] = dict(value["selected_topic"], creative_brief=current)
    if value.get("writing_skill"):
        value["writing_skill"] = dict(value["writing_skill"], scope=owner.scope)
