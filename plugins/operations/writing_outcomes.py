"""Reconstruct the current editorial evidence without copying drafts into preferences."""
import json

from . import asset_consent, content_release, creative_cards, creative_decisions, publication_sources, topic_feedback
from .operator_memory import identity
from .revision_lineage import CURRENT
from .writing_drafts import DraftConflict
from .writing_style import AUTO

FIELDS = (("title", "标题"), ("body", "配文"), ("asset_ids", "配图"))
STALE = "创作依据或样本已变化，请刷新后重新核对"


def _works(db, scope):
    rows = db.execute(f"""
        SELECT c.id,c.data
        FROM objects c WHERE c.kind='content' AND {CURRENT}
        AND json_extract(c.data,'$.selected_topic.creative_brief.scope')=?
        AND json_extract(c.data,'$.writing_skill.scope')=?
        AND coalesce(json_extract(c.data,'$.writing_skill.platform'),'xiaohongshu')='xiaohongshu'
        AND json_extract(c.data,'$.debug_id') IS NULL
        AND coalesce(json_extract(c.data,'$.visibility'),'public')='public'
        ORDER BY coalesce(json_extract(c.data,'$.updated'),c.created) DESC,c.rowid DESC LIMIT 30
    """, (scope, scope))
    return {key: json.loads(raw) for key, raw in rows}


def _originals(db, works, scope):
    # Use the last generated version before the author's first edit, not each save or undo.
    rows = db.execute("""
        SELECT json_extract(data,'$.content_id'), json_extract(data,'$.content')
        FROM objects WHERE kind='content_edit_history'
        AND json_extract(data,'$.content_id') IN (SELECT value FROM json_each(?))
        AND json_extract(data,'$.content.writing_skill.scope')=?
        AND json_extract(data,'$.content.manual_revision') IS NOT 1
        AND (json_extract(data,'$.content.production_input') IS NOT NULL
             OR json_extract(data,'$.content.training_version') IS NOT NULL)
        ORDER BY rowid DESC
    """, (json.dumps(list(works)), scope))
    originals = {}
    for key, raw in rows:
        if key not in originals:
            originals[key] = json.loads(raw)
    return originals


def _supported(store, db, policy, work):
    try:
        publication_sources.snapshot(db, policy, work)
        creative_cards.check_binding(store, db, policy, work["selected_topic"]["creative_brief"])
    except ValueError:
        return False
    return asset_consent.revisions(db, work, store) is not None


def _adopted(store, db, policy, key, edition, work):
    release = content_release.load(db, key)
    return bool(release and release.get("reviewer") == "human"
                and release.get("state") in ("scheduled", "waiting_slot", "awaiting_verification", "published")
                and release.get("content_revision") == edition
                and publication_sources.current(db, work, release, policy)
                and asset_consent.current(db, work, release, store))


def _sample(current, key, work, original, verified, adopted):
    from .writing_learning import differences

    parts = [label for field, label in FIELDS if original.get(field) != work.get(field)]
    if not parts and not verified and not adopted:
        return None
    root = work.get("revision_root_id") or key
    token = identity("writing-outcome", current["key"], root)
    signal = differences(original, work) if parts else None
    return dict(key=token, title=work["title"][:80], scene=work["selected_topic"]["creative_brief"]["scene"],
                included=token not in current.get("excluded_outcomes", []), parts=parts,
                verified=bool(verified), adopted=adopted, direction=topic_feedback.DIRECTIONS.get(
                    (verified or {}).get("direction"), ""),
                signal=signal, edition=content_release.fingerprint(work),
                feedback_revision=(verified or {}).get("revision"))


def _cards(store, db, current, policy, platform):
    if (platform != "xiaohongshu" or not store.workspace
            or current.get("creation", {}).get("mode", "legacy") == "legacy"):
        return None
    try:
        owner, _ = creative_decisions.decision_owner(store, db)
    except DraftConflict:
        return None
    if owner.scope != current["key"]:
        return None
    works = _works(db, current["key"])
    originals = _originals(db, works, current["key"])
    feedback = topic_feedback.writing_feedback(store, db)
    samples = {}
    for key, work in works.items():
        if work.get("manual_revision") and key not in originals and not (work.get("production_input") or work.get("training_version")):
            # An imported work without its starting version cannot establish an unchanged draft.
            continue
        edition = content_release.fingerprint(work)
        verified = feedback.get((key, edition))
        adopted = _adopted(store, db, policy, key, edition, work)
        sample = _sample(current, key, work, originals.get(key, work), verified, adopted)
        if sample and _supported(store, db, policy, work):
            samples.setdefault(sample["key"], sample)
    items = list(samples.values())
    declined = creative_decisions.count(store, db)
    stamp = identity("writing-evidence", owner.stamp, items, declined, current.get("outcome_revision", 0))
    return dict(items=items, declined=declined, stamp=stamp)


def collect(store, db, current, policy, platform):
    from .writing_edits import sample_parts, samples

    if getattr(store, "debug_id", None):
        return None
    cards = _cards(store, db, current, policy, platform)
    items = (cards or {}).get("items", [])
    seen = {item["key"] for item in items}
    edits = [item for item in samples(store, db, current, policy, platform) if item["key"] not in seen]
    if not edits:
        return cards
    sample_parts(edits)
    stamp = identity("writing-edits", (cards or {}).get("stamp"), edits, current.get("outcome_revision", 0))
    return dict(items=[*items, *edits], declined=(cards or {}).get("declined", 0), stamp=stamp, edits_only=not cards)


def display(report):
    from .writing_edits import describe

    if report is None:
        return {}
    rows = []
    for item in report["items"]:
        row = {k: v for k, v in item.items()
               if k not in ("signal", "edition", "feedback_revision", "history_id", "copy_id", "vote_key")}
        if item.get("kind") == "edit" and item["included"]:
            row["changes"] = describe(item)
        rows.append(row)
    return {"outcomes": dict(report, items=rows)}


def active(report, scene=AUTO):
    return [item for item in (report or {}).get("items", []) if item["included"]
            and (scene == AUTO or item["scene"] == scene)]


def prompts(report, scene):
    records = []
    for item in active(report, scene):
        if item.get("kind") == "edit":
            continue
        if not (item["signal"] or item["adopted"] or item["verified"]):
            continue
        row = {"场景": item["scene"], "本人审核采用": item["adopted"], "已核实发布": item["verified"],
               "改动": item["parts"], "选题反馈": item["direction"]}
        if item["signal"]:
            row["改稿统计"] = {k: v for k, v in item["signal"].items() if k not in ("key", "scene")}
        records.append(row)
        if len(records) == 8:
            break
    return records


def check(report, stamp):
    if (report or {}).get("stamp") != stamp:
        raise DraftConflict(STALE)


def recommendation(store, db, current, policy, platform, body, scene):
    from .writing_guidance import capture

    # The displayed catalog still belongs to the saved scene. A draft can
    # select another scene before asking for advice, without saving it first.
    shown = collect(store, db, current, policy, platform)
    if "outcome_stamp" in body:
        check(shown, body["outcome_stamp"])
    elif body.get("recommended"):
        raise DraftConflict(STALE)
    report = shown
    changed = scene != current["values"]["scene"]
    if changed:
        scoped = {**current, "values": {**current["values"], "scene": scene}}
        report = collect(store, db, scoped, policy, platform)
    guidance, revision = capture(store, db, policy, platform)
    stamp = identity("writing-recommendation", body["stamp"], scene, (report or {}).get("stamp"))
    if revision is not None:
        stamp = identity(stamp, revision)
    if "recommendation_stamp" in body:
        if body["recommendation_stamp"] != stamp:
            raise DraftConflict("推荐依据已变化，请核对改稿记录、运营经验和平台资料后重新获取推荐")
    elif body.get("recommended") and (store.workspace or changed or "recommended_fields" in body):
        raise DraftConflict("缺少推荐依据版本，请更新桌面端后重新获取推荐")
    return report, stamp, guidance


def _focus(item, body):
    if body.get("action") == "edit_focus":
        from .writing_edits import PARTS

        focus = body.get("focus")
        if item.get("kind") != "edit" or focus not in ("all", "none", *PARTS):
            raise ValueError("请选择普通稿件的改稿参考范围")
        if focus == item["focus"] or (focus in PARTS and len(item["parts"]) != 2):
            raise DraftConflict(STALE)
        return focus
    enabled = body.get("included")
    if type(enabled) is not bool:
        raise ValueError("请确认是否允许参考本篇改稿和采用记录")
    if item["included"] == enabled:
        raise DraftConflict(STALE)
    return "all" if enabled else "none"


def toggle(current, body, report):
    check(report, body.get("outcome_stamp"))
    if report is None:
        raise ValueError("请确认是否允许参考本篇改稿和采用记录")
    item = next((row for row in report["items"] if row["key"] == body.get("sample")), None)
    if not item:
        raise DraftConflict(STALE)
    focus = _focus(item, body)
    excluded = set(current.get("excluded_outcomes", []))
    if focus == "all":
        excluded.discard(item["key"])
    else:
        # Older plugins know only whole-work withdrawal. Never let them use a withheld part.
        excluded.add(item["key"])
    if focus in ("title", "body"):
        current.setdefault("edit_focus", {})[item["key"]] = focus
    else:
        current.get("edit_focus", {}).pop(item["key"], None)
    current.update(excluded_outcomes=sorted(excluded), outcome_revision=current.get("outcome_revision", 0) + 1)
