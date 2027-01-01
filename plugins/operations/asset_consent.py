"""Bind review and publication to the uninterrupted consent period of each image."""
import json

CHANGED = "配图授权已撤回或更新，请重新审核稿件"


def revisions(db, content, store=None):
    """An empty map is compatible with approvals issued before the first withdrawal."""
    if not content.get("asset_ids"):
        return {}
    business = store.scope["business_id"] if store and store.workspace else None
    return _revisions(db, content, business)


def topic_revisions(db, content):
    """Training also reads through topic snapshots, without an active Store instance."""
    if not content.get("asset_ids"):
        return {}
    if not any(row[1] == "directory" for row in db.execute("PRAGMA database_list")):
        return _revisions(db, content, None)
    owner = db.execute("SELECT business_id FROM main.ownership").fetchone()
    return _revisions(db, content, owner[0]) if owner else None


def _revisions(db, content, business):
    ids = set(content["asset_ids"])
    params = (json.dumps(sorted(ids)),)
    rows = db.execute("""SELECT id,data FROM objects WHERE kind='asset'
                       AND id IN (SELECT value FROM json_each(?))""", params)
    local = {row[0]: json.loads(row[1]) for row in rows}
    if ids != local.keys() or any(not approved(row) for row in local.values()):
        return None
    result = {key: row["consent_revision"] for key, row in local.items() if row.get("consent_revision")}
    if business is not None:
        shared = db.execute("""SELECT id,data FROM directory.resources WHERE kind='asset'
                             AND business_id=? AND id IN (SELECT value FROM json_each(?))""",
                            (business, *params))
        images = {row[0]: json.loads(row[1]) for row in shared}
        if ids != images.keys() or any(not approved(row) or row.get("consent_revision") != result.get(key)
                                       for key, row in images.items()):
            return None
    return result


def phone_export_binding(store, db, identity):
    """Bind desktop review to one uninterrupted selection, login and image consent."""
    from . import business_run, phone_review, web_control
    from .manual_platforms import selected_topic

    if not store.workspace or not business_run.active(store, db) or not selected_topic(store, db):
        raise ValueError("请在当前业务和选中的主题核对素材")
    problem = web_control.block_reason(db)
    if problem:
        raise ValueError(problem)
    consent = revisions(db, {"asset_ids": [identity]}, store)
    if consent is None:
        raise ValueError(CHANGED)
    return phone_review.stamp(store, db, "export", identity, consent)


def approved(row):
    return row.get("authorized") is True and not row.get("revoked")


def current(db, content, approval, store=None):
    expected = approval.get("asset_consent", {})
    return isinstance(expected, dict) and revisions(db, content, store) == expected


def observe(store, content):
    with store.connection() as db:
        db.execute("BEGIN")
        value = revisions(db, content, store)
        if value is None:
            raise ValueError(CHANGED)
        return value


def confirm(store, db, content, observed, request):
    """Recheck both the displayed version and the read before validating image bytes."""
    if request.get("confirmed_assets", observed) != observed or revisions(db, content, store) != observed:
        raise ValueError(CHANGED)
    return observed


def annotate(db, rows):
    """Expose the consent seen on the card. Never substitute a newer one at confirmation."""
    ids = {key for row in rows for key in row.get("asset_ids") or ()}
    if not ids:
        return
    renewed = dict(db.execute("""SELECT id,json_extract(data,'$.consent_revision') FROM objects
                               WHERE kind='asset' AND id IN (SELECT value FROM json_each(?))
                               AND json_extract(data,'$.consent_revision') IS NOT NULL""", (json.dumps(sorted(ids)),)))
    for row in rows:
        if row.get("publication_state"):
            continue
        current_versions = {key: renewed[key] for key in row.get("asset_ids") or () if key in renewed}
        row["asset_consent"] = current_versions
        decision = row.get("automatic_review") or {}
        if decision.get("approved") and decision.get("asset_consent", {}) != current_versions:
            row["automatic_review"] = {**decision, "approved": False, "reason": CHANGED}


def withdraw_schedules(db, identities):
    """Move only unexecuted schedules out of the calendar, preserving submitted evidence."""
    if not identities:
        return
    # A sibling topic may first synchronize after the deadline or a fresh upload.
    # Attribute the stop to the originating withdrawal, not to the next dashboard read.
    db.execute("""WITH withdrawn AS (
                  SELECT c.id AS content_id,min(json_extract(image.data,'$.consent_withdrawn_at')) AS stamp
                  FROM objects c JOIN json_each(c.data,'$.asset_ids') a
                  LEFT JOIN objects image ON image.id=a.value AND image.kind='asset'
                  WHERE c.kind='content' AND a.value IN (SELECT value FROM json_each(?))
                  GROUP BY c.id)
               UPDATE objects AS r SET data=json_set(r.data,'$.state','needs_attention','$.detail',?,
                   '$.consent_withdrawn_at',coalesce((SELECT stamp FROM withdrawn
                      WHERE content_id=json_extract(r.data,'$.content_id')),strftime('%Y-%m-%dT%H:%M:%fZ','now')))
               WHERE r.kind='content_release' AND json_extract(r.data,'$.state') IN ('scheduled','waiting_slot','paused')
               AND json_extract(r.data,'$.content_id') IN (SELECT content_id FROM withdrawn)
               AND NOT EXISTS (SELECT 1 FROM actions WHERE kind='publish'
                               AND json_extract(data,'$.content.id')=json_extract(r.data,'$.content_id'))""",
               (json.dumps(identities), CHANGED))


def check_snapshot(store, db, payload):
    """Keep retry and resume paths from replacing old consent by taking a fresh snapshot."""
    snapshot = db.execute("SELECT data FROM objects WHERE id=? AND kind='publication_snapshot'",
                          (payload.get("snapshot_id"),)).fetchone()
    if not snapshot:
        raise ValueError("未找到原审核快照，已停止发布")
    frozen = json.loads(snapshot[0])
    if frozen["account_id"] != payload["account_id"] or frozen["content"] != payload["content"]:
        raise ValueError("账号或稿件与审核快照不一致")
    if [a["id"] for a in frozen["assets"]] != frozen["content"].get("asset_ids", []):
        raise ValueError(CHANGED)
    for asset in frozen["assets"]:
        row = db.execute("""SELECT o.data,r.data FROM objects o JOIN directory.resources r
                          ON r.id=o.id AND r.kind=o.kind AND r.business_id=?
                          WHERE o.id=? AND o.kind='asset'""", (store.scope["business_id"], asset["id"])).fetchone()
        if not row or not all(matches(image, asset) for image in (asset, json.loads(row[0]), json.loads(row[1]))):
            raise ValueError(CHANGED)


def matches(image, asset):
    return (approved(image) and image.get("sha256") == asset["id"]
            and image.get("consent_revision") == asset.get("consent_revision"))
