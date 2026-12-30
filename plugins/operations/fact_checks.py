"""Bounded citation hints for the existing reviewer, never substitutes for source checks."""
import re
from collections import Counter

from .content_evidence import review_sources, terms

SCOPE = re.compile("所有|全部|都(?:会|是|能|可以|必须)|普遍|业内|一般都|必然|一定|肯定|保证|从不|毫无|彻底|百分之百|绝对|唯一|最早|首次")
LIMIT = re.compile("可能|或许|大概|部分|有些|个别|有望|预计|有时|仅限|特定|前提|不一定|条件下")
NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[%％]|倍|元|天|小时|分钟|万|亿|人|年|月|日)")
LESSONS = {
    "unsupported_fact": "以前多次通过限定表述解决证据不足。逐句核对范围和可能性，缺少依据时删除推断。",
    "date_scope": "以前多次修正时间范围。分清采集日期、实际发生时间和原文发布日期。",
    "duplicate": "以前多次调整重复内容。保留选题时提供不同的材料、场景或结论。",
}


def lessons(store, scope):
    """Only count distinct approved revisions with a successful correction in this writing scope."""
    if not scope:
        return []
    from .training.memory import review_history_since
    with store.connection() as db:
        since = review_history_since(db, scope)
        if since is None:
            return []
        rows = db.execute("""
            SELECT DISTINCT c.id, json_extract(issue.value,'$.code') AS code
              FROM objects c JOIN objects t ON t.kind='content_revision_attempt'
               AND json_extract(t.data,'$.content_id')=c.id
              JOIN json_each(t.data,'$.review.issues') issue
             WHERE c.kind='content' AND json_extract(c.data,'$.writing_skill.scope')=?
               AND json_extract(c.data,'$.automatic_review.approved')=1
               AND json_extract(c.data,'$.debug_id') IS NULL
               AND json_extract(c.data,'$.manual_revision') IS NULL
               AND json_extract(t.data,'$.state')='completed' AND t.created > ?
               AND issue.type='object'
             ORDER BY c.rowid DESC LIMIT 60
        """, (scope, since))
        counts = Counter(code for _, code in rows)
    return [LESSONS[code] for code, n in counts.most_common() if n >= 2 and code in LESSONS][:2]


def sentences(text):
    return [s.strip() for s in re.split(r"[。！？；\n]+", text) if s.strip()]


def claims(content, sources):
    from .creative_claims import factual_sources
    candidates = []
    for source in factual_sources(content, sources):
        for line in sentences(source["text"]):
            candidates.append((source["id"], line[:450]))
    result = []
    for sentence in sentences(content["title"] + "\n" + content["body"]):
        if not (SCOPE.search(sentence) or NUMBER.search(sentence) or "会" in sentence):
            continue
        query = terms({"body": sentence[:300]})
        best = max(candidates, key=lambda row: sum(len(t) for t in query if t in row[1].lower()), default=None)
        if not best:
            continue
        key, line = best
        missing = [number for number in NUMBER.findall(sentence) if number not in line]
        scope = SCOPE.search(sentence)
        if not (missing or (scope and scope[0] not in line) or (LIMIT.search(line) and not LIMIT.search(sentence))):
            continue
        result.append({"quote": sentence[:240], "source_id": key, "candidate_excerpt": line[:240],
                       "verify": "核对数字及单位" if missing else "核对限定条件和推论范围"})
        if len(result) >= 6:
            break
    return result


def _requires_check(draft, sources):
    from .creative_claims import unsupported
    from .creative_writing import card_of
    card = card_of(draft)
    if card and unsupported(draft, card, sources):
        return True
    return bool(claims(draft, review_sources(draft, sources)))


def preflight(store, policy, version, draft, sources, session):
    """Intercept high-risk claims before spending a cover or artwork call."""
    from .content import check_content
    from .content_revision import MAX_REVISIONS, guard, revise
    from .content_recovery import save_review
    from .model_budget import remaining_calls

    if not draft.get("production_input") or not draft.get("designer_required") or draft.get("manual"):
        return draft
    day = draft["day"]
    while (draft.get("review_pending") and not draft.get("designer_applied_title")
           and _requires_check(draft, sources)):
        guard(store, policy, version, draft)
        store.progress("制作封面前核对正文中的数字和事实范围", {"content_id": draft["id"]})
        quality = check_content(store, policy, day, version, draft, sources)
        guard(store, policy, version, draft)
        if quality.get("pass") is True and not quality.get("issues"):
            break
        draft = save_review(store, version, draft, {**quality, "preflight": True, "pass": False})
        if draft.get("auto_revision_attempts", 0) >= MAX_REVISIONS or remaining_calls(store, policy, day) < 2:
            break
        child, error = revise(store, policy, day, version, draft, sources, session=session)
        if not child:
            store.progress(error, {"content_id": draft["id"]})
            break
        draft = child
    return draft
