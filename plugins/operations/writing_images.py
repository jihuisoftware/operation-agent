"""Review draft images in publication order without transferring prior consent."""
import base64
import json

from . import asset_consent, workspace_resources, writing_drafts
from .operator_memory import identity
from .store import encoded
from .writing_document import project


def _item(scope, draft, key, record):
    if not record:
        return {"id": key, "state": "missing"}
    local = json.loads(record["local"])
    shared = json.loads(record["shared"])
    if local.get("revoked") or shared.get("revoked") or local.get("recycle_id") or shared.get("recycle_id"):
        return {"id": key, "state": "revoked"}
    if local != {**shared, "topic_id": scope["id"], "business_id": scope["business_id"]}:
        return {"id": key, "state": "changed"}
    if asset_consent.approved(local):
        return {"id": key, "state": "confirmed"}
    if local.get("authorized") is not False or local.get("debug_id") or draft["archived"]:
        return {"id": key, "state": "unavailable"}
    proof = identity("draft-image", scope["business_id"], scope["id"], scope["account"],
                     draft["id"], draft["revision"], draft["input_digest"], key, shared)
    return {"id": key, "name": local.get("name") or "未命名图片", "state": "unconfirmed", "proof": proof}


def review(store, db, draft):
    keys = project(draft["document"], draft["cover_asset_id"])["asset_ids"]
    result = {"revision": draft["revision"], "items": []}
    if not keys:
        return result
    rows = db.execute("""SELECT a.id, a.data AS local, r.data AS shared
        FROM objects a JOIN directory.resources r ON r.kind='asset' AND r.id=a.id AND r.business_id=?
        WHERE a.kind='asset' AND a.id IN (SELECT value FROM json_each(?))""",
                      (store.scope["business_id"], encoded(keys)))
    records = {row["id"]: row for row in rows}
    result["items"] = [_item(store.scope, draft, key, records.get(key)) for key in keys]
    return result


def _pending(store, db, draft_id, body):
    draft = writing_drafts.read(db, draft_id)
    writing_drafts.check_revision(draft, body)
    for item in review(store, db, draft)["items"]:
        if (item["id"] == body.get("asset_id") and item["state"] == "unconfirmed"
                and item["proof"] == body.get("proof")):
            return item["id"]
    raise writing_drafts.DraftConflict("草稿或图片授权已变化，请刷新图片状态")


def confirm(store, draft_id, body):
    from .asset_views import validate_upload
    from .folder_files import flush
    from .publication_snapshot import asset_bytes
    from .readiness import refresh

    if not store.workspace or body.get("authorized") is not True:
        raise ValueError("请逐张确认原图使用授权")
    with store.connection() as db:
        db.execute("BEGIN")
        key = _pending(store, db, draft_id, body)
        row = json.loads(db.execute("SELECT data FROM objects WHERE id=? AND kind='asset'", (key,)).fetchone()[0])
    # File reads and decoding must not hold the topic or directory write reservation.
    payload = body.get("data")
    if not isinstance(payload, str) or len(payload) > 4 * ((20 * 1024 * 1024 + 2) // 3):
        raise ValueError("请上传不超过 20 MB 的原图")
    raw = base64.b64decode(payload, validate=True)
    digest, _ = validate_upload(body.get("name", ""), raw, True)
    if key != digest:
        raise ValueError("所选文件与草稿原图不一致，请选择未经修改的原文件")
    try:
        asset_bytes({**row, "id": key}, store)
    except (OSError, ValueError) as exc:
        raise ValueError("找不到完整的本地图片，请核对原始备份") from exc
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        _pending(store, db, draft_id, body)
        scope = store.scope
        if not db.execute("""SELECT 1 FROM directory.topics t JOIN directory.businesses b ON t.business_id=b.id
                            WHERE b.id=? AND t.id=? AND b.account=? AND t.archived=0 AND b.archived=0""",
                          (scope["business_id"], scope["id"], scope["account"])).fetchone():
            raise writing_drafts.DraftConflict("业务或主题已变化，请重新打开草稿")
        workspace_resources.authorize_restored_image(store, db, key)
    flush(store, "asset", key)
    refresh(store)
    return {"id": key}
