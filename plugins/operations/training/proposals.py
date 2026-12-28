"""Move a live, grounded recommendation to a private exercise without changing production."""
from ..operator_memory import identity
from ..policy import local_day
from ..writing_drafts import DraftConflict
from . import materials, selections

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
    for index, row in enumerate(data["candidates"]):
        keys = row["source_ids"]
        if index not in explicit or not all(k in refs and refs[k].get("organization_id") for k in keys):
            continue
        versions = [(k, refs[k]["organization_id"], refs[k].get("content_signature")) for k in keys]
        proof = identity("candidate-training", context, data["day"], brief["id"], index, row["title"],
                         versions, data["feedback_versions"])
        row["trial"] = dict(brief_id=brief["id"], candidate_index=index, review=proof)
    return data, refs, context, brief["result"].get("analysis_context")


def catalog(store):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        return _menu(store, db, policy, version)[0]


def _resolve(store, db, policy, version, reference):
    from ..organization import usable_for_writing

    if (not isinstance(reference, dict) or set(reference) != {"brief_id", "candidate_index", "review"}
            or type(reference["candidate_index"]) is not int):
        raise ValueError("请从今天的候选选题中选择一项")
    data, refs, context, analysis = _menu(store, db, policy, version)
    index = reference["candidate_index"]
    if not 0 <= index < len(data["candidates"]):
        raise DraftConflict(STALE)
    candidate = data["candidates"][index]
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
    return candidate["title"], keys, context


def preview(store, reference):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        title, keys, context = _resolve(store, db, policy, version, reference)
        items = []
        for key in keys:
            item = materials.source(db, policy, key)
            item["ticket"] = selections.ticket(context, item)
            item["excerpt"] = item.pop("text")
            del item["signature"]
            items.append(item)
    return dict(business_id=store.scope["business_id"], topic_id=store.scope["id"], title=title,
                reference=reference, items=items)


def prepare(store, db, policy, version, reference, chosen):
    title, keys, _ = _resolve(store, db, policy, version, reference)
    if not chosen or not all(row["id"] in keys for row in chosen):
        raise DraftConflict(STALE)
    return {"reference": reference, "title": title}


def verify(store, db, policy, version, body):
    if body["action"] != "topic_trial":
        return
    if (body.get("mode") not in ("自由试写", "专项训练", "独立考试") or not body.get("sources")
            or not isinstance(body.get("source_editions"), dict)):
        raise ValueError("请先核对试写资料与训练方式")
    _resolve(store, db, policy, version, body.get("proposal"))
