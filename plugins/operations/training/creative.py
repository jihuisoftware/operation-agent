"""Carry a server-owned creative brief through training, rewrites and human review."""
from .. import asset_consent, creative_cards, creative_claims, creative_profile, creative_writing, model_inputs
from ..operator_memory import identity
from ..outcomes import StageSkipped
from ..writing_drafts import DraftConflict

STALE = "创作卡、个人素材或引用已变化，请回到选题管理重新核对。"


def unpack(data):
    # Older trainers only understand plain sessions. Keep bound exercises out
    # of their generation and submission paths, without changing the ledger.
    if cards := data.pop("card_sessions", []):
        data["sessions"].extend(cards)
        data["sessions"].sort(key=lambda item: item["updated"], reverse=True)
    return data


def pack(data):
    cards = [item for item in data["sessions"] if item.get("creative_topic")]
    if not cards:
        return data
    return dict(data, card_sessions=cards, sessions=[s for s in data["sessions"] if not s.get("creative_topic")])


def candidate(data, index):
    row = data["candidates"][index]
    selected = data["selected"]
    if (row.get("creative_brief") and selected and selected.get("creative_brief")
            and selected.get("brief_id") == data["brief_id"] and selected.get("candidate_index") == index):
        return selected
    return row


def snapshot(candidate):
    if card := candidate.get("creative_brief"):
        return dict(title=candidate["title"], source_ids=candidate["source_ids"], creative_brief=card,
                    origin="candidate", brief_id=candidate.get("brief_id"))


def check_reference(db, current, topic):
    if not topic:
        return
    card = topic["creative_brief"]
    if card["scope"] != current["key"] or card["missing"] or card != creative_cards.finalize(card):
        raise DraftConflict(STALE)
    if card["asset_id"] and asset_consent.revisions(db, {"asset_ids": [card["asset_id"]]}) != card["consent"]:
        raise DraftConflict(STALE)


def validate(store, db, policy, topic):
    if not topic:
        return
    card = topic["creative_brief"]
    profile = creative_profile.read(store, policy, db)
    if not profile or profile["stamp"] != card["stamp"]:
        raise DraftConflict("创作偏好或范文已变化，请重新核对选题和创作卡")
    if card.get("missing") or card != creative_cards.finalize(card):
        raise DraftConflict(STALE)
    try:
        creative_cards.check_binding(store, db, policy, card)
    except ValueError as exc:
        raise DraftConflict(STALE) from exc


def verify_trial(store, db, policy, topic, references):
    validate(store, db, policy, topic)
    card = topic["creative_brief"]
    if set(card["evidence_versions"]) != set(topic["source_ids"]):
        raise DraftConflict(STALE)
    for key, revision in card["evidence_versions"].items():
        if references[key]["organization_id"] != revision:
            raise DraftConflict(STALE)
    if card["primary_id"]:
        from ..peer_study import insights
        if not policy["modules"].get("peer_study"):
            raise DraftConflict(STALE)
        current = insights(store, policy, card["peer_day"]).get(card["evidence_versions"][card["primary_id"]])
        if not current or identity(current) != card["peer_revision"]:
            raise DraftConflict(STALE)


def description(topic):
    card = topic["creative_brief"]
    return {k: card[k] for k in ("scene", "intent", "focus", "observation", "asset_id", "limit", "primary_id")}


def display(session):
    if not session.get("creative_topic"):
        return session
    projected = dict(session)
    projected["card"] = description(projected.pop("creative_topic"))
    return projected


def label(topic, item, field="excerpt"):
    if not topic:
        return
    card = topic["creative_brief"]
    if item["id"] == card["primary_id"]:
        item.update(role="inspiration", shortened=False)
        item[field] = "只借鉴写法：" + card["technique"]
    else:
        item["role"] = "fact"


def exercise(current, policy, job, skill, refs, rules):
    topic = job.get("creative_topic")
    if not topic:
        return creative_writing.exercise(current, skill, refs, rules, job["mode"] == "独立考试")
    card = topic["creative_brief"]
    profile = creative_profile.strategy(current, policy)
    try:
        selected, _ = creative_writing.style_inputs(skill, refs, {}, profile, card)
    except StageSkipped as exc:
        raise DraftConflict(str(exc)) from exc
    selected["表达任务"] = creative_writing.LIGHT if card["route"] == "light" else creative_writing.PRO
    return selected, [rule for rule in rules if creative_writing.allowed_rule(rule, card["scene"], selected["avoid"])]


def brief_context(job, sources, context):
    topic = job.get("creative_topic")
    if not topic:
        return sources
    card = topic["creative_brief"]
    # Never send the peer excerpt, its title, internal IDs, or the photo itself.
    fields = model_inputs.fields(card, ("scene", "focus", "intent", "observation", "limit", "avoid",
                                        "need", "technique", "rhythm", "image_role", "route"))
    context["本篇创作卡"] = dict(fields, title=topic["title"])
    return [s for s in sources if s["id"] in card["facts"] and s["id"] != card["primary_id"]]


def check_submission(store, db, policy, content):
    card = creative_writing.card_of(content)
    if not card:
        return
    from ..publication_sources import document
    creative_cards.check_release(store, db, policy, content)
    sources = [{**document(db, policy, key)[0], "id": key} for key in content["source_ids"]]
    if problem := creative_writing.reproduction(content, card, sources):
        raise DraftConflict(problem)
    if gap := creative_claims.unsupported(content, card, sources):
        raise DraftConflict(gap[1] + "，" + gap[2])
