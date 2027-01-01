"""A one-exercise selection references exact public editions without pinning them."""
from ..business_run import active
from ..operator_memory import identity
from ..session_authority import revision
from ..writing_drafts import DraftConflict
from . import materials

CHANGED = "选中的资料、所属主题或计划已变化，请回到来源素材库重新选择"


def context_key(store, db, version):
    if not store.workspace or not active(store, db):
        return None
    scope = store.scope
    business = scope["business_id"]
    return identity("training-selection", str(store.workspace.root), business, scope["id"], scope["account"],
                    scope["run_epoch"], revision(db, "binding", business), version)


def ticket(context, item, proposal=None):
    if isinstance(proposal, dict) and proposal.get("card_revision"):
        return identity("card-source", context, proposal, item["id"], item["signature"])
    return identity(context, item["id"], item["signature"])


def offers(store, db, policy, version, rows):
    context = context_key(store, db, version)
    if not context:
        return {}
    tickets = {}
    for row in rows:
        try:
            item = materials.source(db, policy, row["id"])
        except ValueError:
            continue
        tickets[row["id"]] = ticket(context, item)
    return {"training": {"context": context, "tickets": tickets, "business_id": store.scope["business_id"],
                         "topic_id": store.scope["id"]}}


def prepare(store, db, policy, version, selection, proposal=None):
    if not isinstance(selection, list) or not 1 <= len(selection) <= 10:
        raise ValueError("请选择 1 到 10 条公开资料")
    context = context_key(store, db, version)
    if not context:
        raise DraftConflict(CHANGED)
    chosen = {}
    for entry in selection:
        if (not isinstance(entry, dict) or set(entry) != {"id", "ticket"}
                or not isinstance(entry["id"], str) or entry["id"] in chosen):
            raise ValueError("试写选材重复或格式无效")
        key = entry["id"]
        try:
            item = materials.source(db, policy, key)
        except ValueError as exc:
            raise DraftConflict(CHANGED) from exc
        if entry["ticket"] != ticket(context, item, proposal):
            raise DraftConflict(CHANGED)
        item["excerpt"] = item.pop("text")
        chosen[key] = item
    return list(chosen.values())


def include(options, chosen):
    """Keep historical selections visible even outside the recent-source window."""
    titles = [{k: item[k] for k in ("id", "title", "signature")} for item in chosen]
    seen = {item["id"] for item in chosen}
    options["selection"] = chosen
    options["sources"] = titles + [item for item in options["sources"] if item["id"] not in seen]


def evidence(store, body):
    """Read only the editions linked to this version, even outside the recent window."""
    from . import book

    if set(body) != {"platform", "scope", "stamp", "version_id"}:
        raise ValueError("请在训练稿内核对本版资料")
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        data, current, _, _ = book.load(store, db, body["platform"], version, policy, body)
        session, _ = book.locate(data, body["version_id"])
        try:
            rows = materials.validate(db, policy, current, body["platform"], session)
        except ValueError as exc:
            raise DraftConflict("本版依据已变化或不可用，请核对原稿和资料后重新试写") from exc
        for item in rows:
            item["excerpt"] = item.pop("text")
        return {"items": rows}
