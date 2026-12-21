"""One manual Android handoff per pilot manuscript until the operator reconciles it."""
import re
from time import time as now
from uuid import uuid4

from . import phone_review, platform_trials, portable_handoffs, trial_handoffs, trial_reports
from .operator_memory import identity
from .phone_drafts import CHANGED, public_text
from .policy import local_day, now_iso
from .store import encoded


def _key(key):
    return "trial-handoff:" + key


def _sightings(store, db, card, draft, candidate, mark):
    from .phone_articles import matching_articles
    if mark.get("effect") != portable_handoffs.fingerprint(draft):
        return
    evidence, counts = [], {}
    for row in matching_articles(store, db, draft, mark["at"]):
        try:
            url = trial_reports.post_link(row["url"], candidate, draft["platform"])
        except ValueError:
            continue
        counts[url] = counts.get(url, 0) + 1
        evidence.append((row["id"], row["source_id"], url))
    if evidence:
        # Even a replacement with the same URL and count must invalidate an open confirmation.
        card["revision"] = identity(card["revision"], evidence)
        card["sightings"] = [{"url": url, "shares": count} for url, count in counts.items()]


def _card(store, db, key, body, day, scope, effects=None):
    draft, candidate = platform_trials.target(store, db, key, body)
    if (draft.get("account") != "人工发布" or draft.get("visibility", "public") != "public"
            or not draft.get("day") or day < draft["day"]
            or draft["platform"] == "xiaohongshu" or not draft.get("trial_started")
            or not re.fullmatch(r"[a-zA-Z0-9.-]{1,160}", draft["platform"])
            or key != "trial:" + draft["candidate_id"] + ":" + draft["day"]):
        raise ValueError(CHANGED)
    if db.execute("SELECT 1 FROM objects WHERE id=? AND kind='platform_receipt'", ("receipt:" + key,)).fetchone():
        raise ValueError("已登记发布，不能再传送")
    title, text, size = public_text(draft)
    mark = trial_reports.mark(db, key)
    held = mark.get("held", False)
    # A review date stops new transfers, but the user may still need to reconcile a previous one.
    if not held and (candidate.get("awaiting_renewal") or day >= candidate.get("review_on", "")):
        raise ValueError(CHANGED)
    if effects is None:
        effects = trial_handoffs.snapshot(db)
    revisions = effects.changes.get(portable_handoffs.fingerprint(draft), [])
    revision = identity(scope, key, draft, candidate["revision"], mark.get("generation"), revisions)
    card = dict(id=key, title=title, day=draft["day"], platform=draft["platform"], revision=revision, held=held,
                can_clear=held and now() >= mark["at"] + 120)
    if held:
        if not trial_handoffs.permit(key, draft, candidate, mark, "release"):
            card.update(unverified_handoff=True, can_clear=False)
            return card, text, size
        card["handoff"] = trial_reports.confirmation(store, db, key, draft, mark["generation"], candidate)
        _sightings(store, db, card, draft, candidate, mark)
    elif duplicate := trial_handoffs.duplicate(effects, key, draft):
        if body["action"] != "trial_list":
            raise ValueError(trial_handoffs.CONFLICT)
        card["duplicate_handoff"] = duplicate
    elif status := portable_handoffs.block(store, db, draft):
        card["transfer_block"] = status
        if body["action"] != "trial_list":
            raise ValueError("迁移记录中已有相同试稿交接，请先核对原手机和平台")
    return card, text, size


def check_sighting(store, db, key, body, day):
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    scope = phone_review.stamp(store, db, "trial-handoff", version)
    card, _, _ = _card(store, db, key, body, day, scope)
    if (body["sighting_revision"] != card["revision"]
            or not any(body.get("url") == item["url"] for item in card.get("sightings", []))):
        raise ValueError(trial_reports.CHANGED)


def _available(store, db, body, day, scope):
    effects = trial_handoffs.snapshot(db)
    rows = db.execute("""SELECT id FROM objects WHERE kind='platform_draft'
                      AND json_extract(data,'$.account')='人工发布'
                      AND NOT EXISTS (SELECT 1 FROM objects r WHERE r.id='receipt:'||objects.id)
                      ORDER BY created DESC""")
    for row in rows:
        try:
            card, _, _ = _card(store, db, row[0], body, day, scope, effects)
        except ValueError:
            # Exclude expired, already published and private drafts without exposing their titles.
            continue
        yield card


def _save(db, key, held, effect=None):
    # Keep a tombstone after explicit reset. An outstanding confirmation cannot be reused.
    value = dict(generation=uuid4().hex, held=held, at=now())
    if effect:
        value["effect"] = effect
    saved = db.execute("""INSERT INTO objects VALUES (?,'trial_handoff',?,?)
                       ON CONFLICT(id) DO UPDATE SET data=excluded.data,created=excluded.created
                       WHERE kind='trial_handoff'""", (_key(key), encoded(value), now_iso()))
    if not saved.rowcount:
        raise ValueError(CHANGED)
    # Existing plan triggers predate handoffs. Invalidate both transfers and explicit resets.
    db.execute("UPDATE plan_revision SET version=version+1 WHERE id=1")


def handoff(store, db, body, policy, version):
    if not policy["enabled"] or not policy["modules"]["content"]:
        raise ValueError("请先确认试运营写稿已启用")
    day = local_day(policy)
    scope = phone_review.stamp(store, db, "trial-handoff", version)
    if body["action"] == "trial_list":
        return {"items": list(_available(store, db, body, day, scope)), "reported": trial_reports.reported(db)}
    key = body["id"]
    card, text, size = _card(store, db, key, body, day, scope)
    if card["revision"] != body["revision"]:
        raise ValueError(CHANGED)
    if body["action"] == "trial_clear":
        if not card["can_clear"]:
            raise ValueError("请先在手机上核对本次交接")
        _save(db, key, False)
        return {"state": "cleared"}
    if card["held"]:
        raise ValueError("样稿已交接或结果未知，请先核对原手机与平台")
    review = identity(card["revision"], body["device"], body["event"])
    if body["action"] == "trial_prepare":
        return {"topic": store.scope["name"], "title": card["title"], "bytes": size,
                "platform": card["platform"], "review": review}
    phone_review.require(body, review)
    # Fence competing phones before releasing any bytes, even if the response is lost.
    _save(db, key, True, portable_handoffs.fingerprint({**card, "body": text}))
    return {"title": card["title"], "body": text}
