"""A reversible nomination in the private workbook, never an authorization to fill a page."""
from dataclasses import dataclass

from .. import web_draft_transfer
from ..operator_memory import identity
from ..operator_targets import account_identity
from ..policy import now_iso
from ..web_automation import digest
from ..writing_drafts import DraftConflict
from . import book, materials, sites

BASE = {"action", "platform", "scope", "stamp", "version_id", "request_id"}
STALE = "网站账号、计划、原文或引用已变化，请重新核对"


@dataclass(frozen=True)
class Target:
    site: str
    address: tuple
    binding: str
    view: dict
    enabled: bool


def _target(store, db, site, version, policy):
    view, stamp = sites.target(store, db, site)
    account = account_identity(db, store.scope["account"], site)
    enabled = policy["enabled"] and not policy["paused"] and policy["modules"]["content"]
    return Target(site, (view["origin"], digest(account)), identity(stamp, version), view, enabled)


def _edition(target, item, row, links):
    return identity(target.binding, item["id"], row["id"], row["title"], row["body"], links)


def _projection(db, target, row, links, token):
    draft = {"title": row["title"], "body": row["body"], "source_ids": list(links),
             "organization_ids": list(links.values())}
    return web_draft_transfer.projection(db, target.address, draft, token)


def _previous(db, target, row):
    result = _projection(db, target, row, {}, "")
    return result and result[0].get("transfer")


def _option(pick):
    # A new nomination never reuses a withdrawn preview, even for identical text.
    return identity("training-web", pick["choice"], pick["edition"])


def _receipt(db, topic, pick):
    # Equal text rules out another transfer, but only the chosen version owns its evidence.
    row = db.execute("""SELECT t.outcome,t.effect FROM directory.web_draft_choices c
        JOIN directory.web_draft_transfers t ON t.effect=c.effect
        WHERE c.choice=? AND t.topic=?""", (_option(pick), topic)).fetchone()
    if not row:
        return None
    result = {"state":row[0]}
    if check := web_draft_transfer.public_check(db, topic, row[1]):
        result["public_check"] = check
    return result


def _prepare(db, target, current, policy, item, row, body):
    expected = BASE | {"confirmed"}
    if not item["links"]:
        expected.update(("source","source_signature"))
    if set(body) != expected or body.get("confirmed") is not True:
        raise ValueError("请核对当前训练版本及其公开依据")
    if not target.enabled or not target.view["verified"]:
        raise ValueError("请先启用当前计划和写稿模块，并验证本站的草稿字段")
    materials.validate(db, policy, current, target.site, item)
    links = dict(item["links"])
    if not links:
        if not isinstance(body["source_signature"], str):
            raise ValueError("请重新选择公开资料")
        extra = materials.source(db, policy, body["source"], body["source_signature"])
        links[extra["id"]] = extra["signature"]
    if not _projection(db, target, row, links, ""):
        raise ValueError("标题或正文含敏感信息或不适合网页填写，请先核对")
    return {"links": links, "edition": _edition(target,item,row,links), "choice":book.uid(), "at":now_iso()}


def change(store, db, data, current, policy, version, body):
    target = _target(store, db, data["platform"], version, policy)
    item, row = book.locate(data, body["version_id"])
    picks = data.setdefault("web_picks", {})
    if body["action"] == "withdraw_web":
        if set(body) != BASE or row["id"] not in picks:
            raise DraftConflict(STALE)
        if _receipt(db, store.scope["id"], picks[row["id"]]):
            raise DraftConflict(web_draft_transfer.REPLAY)
        del picks[row["id"]]
        return row["id"], "已撤回网页候选，训练稿保留，原填写预览已失效"
    if _previous(db, target, row):
        raise DraftConflict(web_draft_transfer.REPLAY)
    if row["id"] in picks:
        raise DraftConflict("这一版已经选过，请刷新核对")
    picks[row["id"]] = _prepare(db, target, current, policy, item, row, body)
    return row["id"], "已列为本站候选。请在网页助手中重新核对并单独确认填写。"


def _items(data):
    picks = data.get("web_picks", {})
    if not picks:
        return
    for item in data["sessions"]:
        for number, row in enumerate(item["versions"], start=1):
            if row["id"] in picks:
                yield item, row, picks[row["id"]], number


def _check(db, target, current, policy, item, row, pick):
    links = pick["links"]
    if (not target.enabled or not target.view["verified"] or not links
            or pick["edition"] != _edition(target, item, row, links)):
        return None
    try:
        materials.validate(db, policy, current, target.site, item)
        if item["links"]:
            if links != item["links"]:
                return None
        else:
            for key, signature in links.items():
                materials.source(db, policy, key, signature)
    except ValueError:
        return None
    return _projection(db, target, row, links, _option(pick))


def status(store, db, data, current, policy, version):
    target = _target(store, db, data["platform"], version, policy)
    states = {}
    for item, row, pick, _ in _items(data):
        result = _receipt(db, store.scope["id"], pick)
        if result:
            states[row["id"]] = {**result, "at":pick["at"]}
            continue
        if _previous(db, target, row):
            state = "duplicate"
        else:
            state = "ready" if _check(db, target, current, policy, item, row, pick) else "stale"
        states[row["id"]] = {"state":state, "at":pick["at"]}
    return {**target.view, "picks":states, "can_prepare":target.enabled and target.view["verified"]}


def candidates(store, db, site, version, policy, address):
    from ..writing_preferences import binding
    from .memory import key
    workbook = key(identity(*binding(store, db, policy, site)))
    if not db.execute("""SELECT 1 FROM objects WHERE kind='writing_training' AND id=?
                     AND json_type(data,'$.web_picks')='object'""", (workbook,)).fetchone():
        return
    target = _target(store, db, site, version, policy)
    if target.address != address:
        raise DraftConflict(STALE)
    data, current, _, _ = book.load(store, db, site, version, policy)
    # Ignore expired exercises even if the training room hasn't been opened to prune them.
    book.expire(data)
    for item, row, pick, number in _items(data):
        result = _check(db, target, current, policy, item, row, pick)
        if result and (not result[0].get("transfer") or _receipt(db, store.scope["id"], pick)):
            result[0]["training_version"] = number
            yield result
