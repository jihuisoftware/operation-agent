"""Rebind a repaired public source to an unsubmitted manuscript after explicit comparison."""
import hashlib
import json
import re
import time
from uuid import uuid4

from . import asset_consent, content_edits, content_release, publication_sources, writing_integrity
from .policy import now_iso, stored_policy
from .store import encoded

STALE = "稿件、来源、配图或计划已变化，请刷新后重新核对"
MISSING = "无法核对原稿引用的历史正文，请恢复资料或重新创作"
FIELDS = {"action", "content_revision", "version", "expected_release_revision"}
CONFIRMATION = {"request_id", "issued", "review", "confirmed"}
RETAIN = ("title", "body", "source_ids", "asset_ids", "authorship", "editor_document", "editor_document_version",
          "analysis_context", "day", "scope_topic", "selected_topic", "training_version", "writing_skill",
          "cover_origin", "designer_required", "designer_applied_title", "visual_required", "visual_error",
          "kanban_target", "business_id", "topic_id", "visibility")


def _digest(data):
    return hashlib.sha256(encoded(data).encode()).hexdigest()


def public_history(db, source):
    """Walk the local chain only while the original public source identity is intact."""
    key = source["id"]
    parent = source.get("previous_revision")
    seen = set()
    while isinstance(parent, str) and parent.startswith("source-revision:" + key + ":") and parent not in seen:
        seen.add(parent)
        row = db.execute("SELECT data FROM objects WHERE kind='source_revision' AND id=?", (parent,)).fetchone()
        old = json.loads(row[0]) if row else {}
        if (old.get("source_id") != key or old.get("url") != source.get("url") or not old.get("text")
                or old.get("debug_id") or old.get("revoked") or old.get("visibility", "public") != "public"):
            break
        yield {**old, "id": key}
        parent = old.get("previous_revision")


def _previous(db, policy, source, editions):
    from .organization import material_id

    for old in public_history(db, source):
        if material_id(policy, old) in editions:
            return old
    raise ValueError(MISSING)


def changes(db, policy, content):
    from .source_documents import requires_repair
    from .retained_citations import retained

    editions = content.get("organization_ids") or []
    if not editions or content.get("debug_id") or content.get("visibility", "public") != "public":
        raise ValueError(MISSING)
    result, versions = [], {}
    for key in dict.fromkeys(content.get("source_ids", [])):
        if saved := retained(db, policy, content, key):
            versions[key] = saved
            continue
        source, signature = publication_sources.document(db, policy, key)
        versions[key] = signature
        if signature in editions:
            continue
        old = _previous(db, policy, source, editions)
        result.append({"id": key, "title": source.get("title") or "未命名资料",
                       "previous_title": old.get("title") or "未命名资料",
                       "previous": old["text"], "current": source["text"],
                       "was_incomplete": bool(requires_repair(old))})
    if not result:
        raise ValueError("没有可更新的引用，请刷新稿件")
    return result, versions


def _check_status(db, identity, content, release):
    from .revision_lineage import require_current

    require_current(db, identity)
    if release and release["state"] not in ("cancelled", "needs_attention"):
        raise ValueError("请先取消原审核或排期，再更新引用")
    if content_edits.latest_action(db, identity, content) or db.execute(
            """SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?
               AND state IN ('queued','executing','submitted','unknown') LIMIT 1""", (identity,)).fetchone():
        raise ValueError("已有发布动作，请先核对原结果，不能更新引用")


def available(db, identity, content, policy):
    if not content.get("material_problem") or content.get("publication_state"):
        return False
    try:
        _check_status(db, identity, content, content.get("release"))
        changes(db, policy, content)
    except ValueError:
        return False
    return True


def _owner(store, db):
    from .business_run import active
    from .manual_platforms import selected_topic
    from .session_authority import revision

    if not store.workspace or not active(store, db) or not selected_topic(store, db):
        raise ValueError("请在当前业务和选中的主题中重新核对")
    scope = store.scope
    return [str(store.workspace.root), scope["business_id"], scope["id"], scope["account"], scope["run_epoch"],
            revision(db, "binding", scope["business_id"]), revision(db, "topic_review", scope["id"])]


def _read(db, identity, body):
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
    content = json.loads(row[0]) if row else None
    release = content_release.load(db, identity)
    if (not content or version != body["version"] or content_release.fingerprint(content) != body["content_revision"]
            or (release or {}).get("revision", 0) != body["expected_release_revision"]):
        raise ValueError(STALE)
    _check_status(db, identity, content, release)
    return content, stored_policy(json.loads(raw))


def _prepare(store, db, identity, body, owner):
    from .analysis_publication import check

    current, policy = _read(db, identity, body)
    check(db, {"kind": "publish", "content": current, "human_review": True}, policy)
    rows, versions = changes(db, policy, current)
    consent = asset_consent.revisions(db, current, store)
    if consent is None:
        raise ValueError(asset_consent.CHANGED)
    images = writing_integrity.asset_revisions(db, current.get("asset_ids", []))
    stamp = _digest([owner, identity, current, body["version"], body["expected_release_revision"],
                     versions, rows, consent, images])
    return current, policy, rows, versions, stamp


def _verify_images(store, db, content):
    from .publication_snapshot import asset_bytes

    for key in content.get("asset_ids", []):
        item = db.execute("SELECT data FROM objects WHERE kind='asset' AND id=?", (key,)).fetchone()
        if not item:
            raise ValueError(asset_consent.CHANGED)
        try:
            asset_bytes({**json.loads(item[0]), "id": key}, store)
        except (OSError, ValueError) as exc:
            raise ValueError("封面或配图文件已变化，请恢复原文件后再核对") from exc


def _submit(store, db, identity, body, content, policy, rows, versions):
    from .analysis_publication import check
    from .creative_cards import assess_edit

    value = {key: content[key] for key in RETAIN if key in content}
    changed = {row["id"] for row in rows}
    retained = [row for row in content.get("organized_evidence", []) if row["id"] not in changed]
    publication_sources.bind(value, {"organized_evidence": retained}, versions)
    ready = bool(content.get("asset_ids"))
    value.update(manual=True, manual_revision=True, require_operator_release=True, ready=ready,
                 refreshed_sources=len(rows),
                 state="pending_review" if ready else "needs_material", version=body["version"],
                 review_control_revision=content.get("review_control_revision", 0) + 1,
                 quality={"pass": None, "reason": "已核对补全的来源，请重新审核正文和配图"})
    check(db, {"kind": "publish", "content": value, "human_review": True}, policy)
    assess_edit(store, db, policy, value)
    content_edits.write(db, identity, content, value)
    return value


def _validate(body):
    action = body.get("action")
    if (action not in ("preview", "apply") or set(body) != (FIELDS if action == "preview" else FIELDS | CONFIRMATION)
            or type(body["version"]) is not int or type(body["expected_release_revision"]) is not int):
        raise ValueError(STALE)
    if action == "apply" and (type(body["issued"]) is not int or not isinstance(body["request_id"], str)
                              or not re.fullmatch("[0-9a-f]{32}", body["request_id"])):
        raise ValueError(STALE)


def handle(store, identity, body):
    from . import folder_files
    from .content_versions import replay

    _validate(body)
    preview = body["action"] == "preview"
    request = uuid4().hex if preview else body["request_id"]
    key = "refresh-source:" + request
    digest = _digest([identity, body])
    with store.connection() as db:
        db.execute("BEGIN" if preview else "BEGIN IMMEDIATE")
        owner = _owner(store, db)
        if not preview:
            previous = replay(db, key, digest)
            if previous:
                return previous
        content, policy, rows, versions, stamp = _prepare(store, db, identity, body, owner)
        now = int(time.time())
        issued = now if preview else body["issued"]
        review = _digest([stamp, request, issued])
        if preview:
            return {"request_id": request, "issued": issued, "review": review, "changes": rows}
        if (not 0 <= now - issued < 900 or body["review"] != review
                or body["confirmed"] != [row["id"] for row in rows]):
            raise ValueError(STALE)
        _verify_images(store, db, content)
        value = _submit(store, db, identity, body, content, policy, rows, versions)
        pending = folder_files.queue(store, db, "content", identity, value)
        result = {"id": identity, "content_revision": content_release.fingerprint(value),
                  "changed": len(rows), "state": value["state"]}
        db.execute("INSERT INTO objects VALUES (?,'content_version_request',?,?)",
                   (key, encoded({"digest": digest, "result": result}), now_iso()))
        store.write_event(db, "content_sources_refreshed", result)
    if pending:
        folder_files.flush(store, "content", identity)
    return result
