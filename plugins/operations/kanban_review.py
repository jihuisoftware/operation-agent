"""Route the claimed card's original submission through its topic's editorial policy."""
import json

from . import review_policy, writing_drafts
from .content_release import fingerprint, load
from .store import encoded


def apply_policy(db, content):
    settings = review_policy.read(db)
    content["review_policy_revision"] = settings["revision"]
    if settings["mode"] != "manual" and not review_policy.requires_manual(db):
        content.update(manual=False, require_operator_release=False, quality={"pass": None, "reason": "等待自动审核"})


def admit_legacy_submission(store, draft_id):
    # Replaying a claimed handoff also admits legacy submissions. An edited, held,
    # released or previously evaluated manuscript must keep its operator decision.
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        draft = writing_drafts.read(db, draft_id)
        submission = draft.get("last_submission") or {}
        if draft["revision"] != 1 or draft["archived"] or not submission or not draft.get("kanban_target"):
            return
        identity = submission["content_id"]
        row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
        if not row:
            return
        content = json.loads(row[0])
        if (content.get("writing_draft_id") != draft_id or content.get("kanban_target") != draft["kanban_target"]
                or content.get("edit_revision") or content.get("review_control_revision") or content.get("automatic_review")
                or "review_policy_revision" in content or fingerprint(content) != submission.get("content_revision")
                or load(db, identity) or db.execute("SELECT 1 FROM actions WHERE kind='publish' AND "
                    "json_extract(data,'$.content.id')=?", (identity,)).fetchone()):
            return
        apply_policy(db, content)
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(content), identity))


def review_next(store, settings):
    """The scheduler holds the topic lease. A crash before the decision leaves the submission eligible."""
    from .automatic_review import evaluate
    with store.connection() as db:
        row = db.execute("""
            SELECT id,data FROM objects c WHERE kind='content'
              AND json_extract(data,'$.kanban_target') IS NOT NULL
              AND json_extract(data,'$.require_operator_release')=0
              AND json_extract(data,'$.review_policy_revision')=?
              AND json_extract(data,'$.version')=(SELECT version FROM settings WHERE id=1)
              AND json_extract(data,'$.automatic_review') IS NULL
              AND coalesce(json_extract(data,'$.review_control_revision'),0)=0
              AND NOT EXISTS (SELECT 1 FROM objects WHERE id='content-release:'||c.id)
            ORDER BY created,id LIMIT 1""", (settings["revision"],)).fetchone()
    if row:
        evaluate(store, {**json.loads(row["data"]), "id": row["id"]}, settings)


def waiting_detail(db, content, identity):
    decision = content.get("automatic_review") or {}
    if decision.get("reason"):
        return f"{decision['reason']}，稿件 {identity}"
    settings = review_policy.read(db)
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    if (not review_policy.requires_manual(db) and settings["mode"] != "manual" and settings["revision"] == content.get("review_policy_revision")
            and version == content.get("version") and not content.get("require_operator_release", True)
            and not content.get("review_control_revision")):
        return f"等待自动审核正文和封面，稿件 {identity}"
    return f"等待人工审核，稿件 {identity}"
