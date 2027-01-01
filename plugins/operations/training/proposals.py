"""Move a live, grounded recommendation to a private exercise without changing production."""
from ..operator_memory import identity
from ..policy import local_day
from ..topic_value import ready
from ..writing_drafts import DraftConflict
from . import creative, materials, selections

STALE = "选题、反馈或引用资料已变化，请刷新选题后重新核对。"
UNAVAILABLE = "原选题的资料已变更、撤回或不再适用，请重新生成选题或到来源素材库单独选材。"


def _menu(store, db, policy, version):
    from .. import topics

    data, brief, explicit = topics.snapshot_in(store, db, version, policy, local_day(policy))
    evidence = brief["result"].get("organized_evidence") if brief else None
    if not evidence or not data["candidates"] or getattr(store, "debug_id", None):
        return data, {}, None, None
    context = selections.context_key(store, db, version)
    if not context:
        return data, {}, None, None
    # The topic panel polls. Resolve actual documents only after an explicit click.
    refs = {item["id"]: item for item in evidence}
    for index in range(len(data["candidates"])):
        row = creative.candidate(data, index)
        keys = row["source_ids"]
        card = row.get("creative_brief")
        if card and (not ready(card) or len(keys) > 10):
            continue
        if index not in explicit or not all(k in refs and refs[k].get("organization_id") for k in keys):
            continue
        versions = [(k, refs[k]["organization_id"], refs[k].get("content_signature")) for k in keys]
        binding = [context, data["day"], brief["id"], index, row["title"], versions, data["feedback_versions"]]
        if card:
            binding.extend([card["revision"], row.get("id")])
        proof = identity("candidate-training", *binding)
        row["trial"] = dict(brief_id=brief["id"], candidate_index=index, review=proof)
        if card:
            row["trial"]["card_revision"] = card["revision"]
    return data, refs, context, brief["result"].get("analysis_context")


def catalog(store):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        return _menu(store, db, policy, version)[0]


def _resolve(store, db, policy, version, reference):
    from ..organization import usable_for_writing

    fields = {"brief_id", "candidate_index", "review"}
    if (not isinstance(reference, dict) or set(reference) not in (fields, fields | {"card_revision"})
            or type(reference["candidate_index"]) is not int):
        raise ValueError("请从今天的候选选题中选择一项")
    data, refs, context, analysis = _menu(store, db, policy, version)
    index = reference["candidate_index"]
    if not 0 <= index < len(data["candidates"]):
        raise DraftConflict(STALE)
    candidate = creative.candidate(data, index)
    if reference != candidate.get("trial"):
        raise DraftConflict(STALE)
    if analysis:
        from ..analysis_publication import check
        try:
            check(db, {"kind": "publish", "content": {"analysis_context": analysis}}, policy, data["day"])
        except ValueError as exc:
            raise DraftConflict("候选的分析依据或公开权限已变化，请重新生成选题") from exc
    keys = list(dict.fromkeys(candidate["source_ids"]))
    if not all(usable_for_writing(db, store, policy, refs[key]) for key in keys):
        raise DraftConflict(UNAVAILABLE)
    topic = creative.snapshot(candidate)
    if topic:
        topic["brief_id"] = data["brief_id"]
        creative.verify_trial(store, db, policy, topic, refs)
    return candidate["title"], keys, context, topic


def preview(store, reference):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        title, keys, context, topic = _resolve(store, db, policy, version, reference)
        items = []
        for key in keys:
            item = materials.source(db, policy, key)
            item["ticket"] = selections.ticket(context, item, reference)
            item["excerpt"] = item.pop("text")
            creative.label(topic, item)
            del item["signature"]
            items.append(item)
    result = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"], title=title,
                  reference=reference, items=items)
    if topic:
        result["card"] = creative.description(topic)
    return result


def prepare(store, db, policy, version, reference, chosen, platform):
    title, keys, _, topic = _resolve(store, db, policy, version, reference)
    if not chosen or not all(row["id"] in keys for row in chosen):
        raise DraftConflict(STALE)
    result = {"reference": reference, "title": title}
    if topic:
        if platform != "xiaohongshu" or [row["id"] for row in chosen] != keys:
            raise DraftConflict(creative.STALE)
        result["card"] = creative.description(topic)
        for item in chosen:
            creative.label(topic, item)
    return result


def verify(store, db, policy, version, body):
    if body["action"] != "topic_trial":
        return
    if (body.get("mode") not in ("自由试写", "专项训练", "独立考试") or not body.get("sources")
            or not isinstance(body.get("source_editions"), dict)):
        raise ValueError("请先核对试写资料与训练方式")
    _, keys, _, topic = _resolve(store, db, policy, version, body.get("proposal"))
    if topic and (body["platform"] != "xiaohongshu" or body["sources"] != keys or body["mode"] == "独立考试"):
        raise DraftConflict(creative.STALE)
    return topic
