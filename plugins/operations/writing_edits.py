"""Net edits of ordinary manuscripts, never the individual saves as separate votes."""
import json

from . import asset_consent, content_release, publication_sources
from .operator_memory import identity
from .revision_lineage import CURRENT
from .writing_style import AUTO

PARTS = {"title": "标题", "body": "正文"}
CHANGES = {
    "question_title_added": "标题改为问句",
    "removed_intro": "删去开场套话",
    "removed_question": "去掉结尾问句",
    "removed_exclamation": "去掉全角感叹号",
    "more_paragraphs": "正文分行增多",
    "removed_numbers": "原文有数字未保留",
}


def _selection(current, root):
    # Claimed pre-login settings may still carry the original per-work exclusion.
    token = identity("writing-outcome", current["key"], root)
    excluded = current.get("excluded_outcomes", [])
    if excluded:
        for scope in (current["key"], *current.get("prior_keys", [])):
            prior = identity("writing-outcome", scope, root)
            if prior in excluded:
                return prior, current.get("edit_focus", {}).get(prior, "none")
    return token, "all"


def allows(item, part):
    return item["focus"] in ("all", part) and PARTS[part] in item["parts"]


def features(item, part=None):
    signal = item["signal"]
    result = {"scene": signal["scene"]}
    if part != "body" and allows(item, "title"):
        result["question_title_added"] = signal["question_title_added"]
    if part != "title" and allows(item, "body"):
        result.update({k: signal[k] for k in ("before", "after", "shorter_sentences", "more_paragraphs",
                       "removed_intro", "removed_exclamation", "removed_numbers", "removed_question")})
    return result


def describe(item):
    signal = features(item)
    return [text for key, text in CHANGES.items() if signal.get(key)]


def _baselines(db, scopes, scene):
    # An image-only first edit has no writing_edit flags. Retain the last
    # generated baseline even after later edits drop production_input.
    return db.execute(f"""
        WITH edits AS (
            SELECT c.id AS article, h.id AS history,
                   coalesce(json_extract(c.data, '$.updated'), h.created) AS modified,
                   h.rowid AS seq,
                   row_number() OVER (
                       PARTITION BY coalesce(nullif(json_extract(c.data,'$.revision_root_id'),''), c.id)
                       ORDER BY coalesce(json_extract(c.data,'$.updated'), h.created) DESC, c.rowid DESC,
                                h.created DESC, h.rowid DESC
                   ) AS position
              FROM objects h JOIN objects c ON c.id=json_extract(h.data,'$.content_id')
             WHERE h.kind='content_edit_history' AND c.kind='content' AND {CURRENT}
               AND json_extract(h.data,'$.content.production_input') IS NOT NULL
               AND json_extract(h.data,'$.content.manual_revision') IS NOT 1
               AND json_extract(h.data,'$.content.writing_skill.scope') IN (SELECT value FROM json_each(?))
               AND json_extract(c.data,'$.writing_skill.scope') IN (SELECT value FROM json_each(?))
               AND json_extract(h.data,'$.content.selected_topic.creative_brief') IS NULL
               AND json_extract(c.data,'$.selected_topic.creative_brief') IS NULL
        )
        SELECT e.article, e.history, json_extract(h.data,'$.content') AS original, c.data AS current
          FROM edits e JOIN objects h ON h.id=e.history JOIN objects c ON c.id=e.article
         WHERE e.position=1 AND (? IS NULL OR json_extract(h.data, '$.content.writing_skill.scene')=?)
         ORDER BY e.modified DESC,e.seq DESC LIMIT 30
    """, (json.dumps(scopes), json.dumps(scopes), scene, scene))


def _evidence(store, db, policy, platform, work, cache):
    skill = work.get("writing_skill") or {}
    if ((skill.get("platform") or work.get("platform") or platform) != platform
            or work.get("debug_id") or work.get("revoked") or work.get("editorial_hold")
            or work.get("visibility", "public") != "public" or work.get("kanban_target")
            or not isinstance(work.get("body"), str) or not isinstance(work.get("title", ""), str)):
        return None
    try:
        sources = publication_sources.snapshot(db, policy, work, cache=cache)
        if work.get("analysis_context"):
            from .analysis_publication import check
            check(db, {"kind": "publish", "content": work, "human_review": True}, policy)
    except ValueError:
        return None
    consent = asset_consent.revisions(db, work, store)
    if consent is None:
        return None
    return identity(content_release.fingerprint(work), sources, consent)


def samples(store, db, current, policy, platform):
    from .writing_learning import differences

    scopes = [current["key"], *current.get("prior_keys", [])]
    scene = current["values"].get("scene", AUTO)
    cache = {}
    for row in _baselines(db, scopes, None if scene == AUTO else scene):
        original, work = json.loads(row["original"]), json.loads(row["current"])
        if not original.get("production_input") or not work.get("writing_draft_id"):
            continue
        editions = [_evidence(store, db, policy, platform, record, cache) for record in (original, work)]
        if None in editions:
            continue
        mark = current.get("feedback", {}).get(row["article"], {})
        if mark.get("rating") == "dislike" and mark.get("text_key") == identity(work.get("title", ""), work["body"]):
            continue
        signal = differences(original, work)
        if not signal:
            continue
        root = work.get("revision_root_id") or row["article"]
        token, focus = _selection(current, root)
        parts = [label for field, label in PARTS.items()
                 if original.get(field, "").strip() != work.get(field, "").strip()]
        if not parts:
            continue
        yield dict(kind="edit", key=token, title=work.get("title", "")[:80] or "未命名稿件",
                   scene=signal["scene"], focus=focus, included=focus == "all" or PARTS.get(focus) in parts,
                   before=signal["before"], after=signal["after"],
                   parts=parts, signal=signal, edition=editions,
                   history_id=row["history"], adopted=False, verified=False, direction="")
