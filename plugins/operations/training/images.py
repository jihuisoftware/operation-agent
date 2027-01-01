"""Order and consent for a training handoff. No image bytes enter the exercise prompt."""
import json

from .. import asset_consent
from ..operator_memory import identity
from ..writing_drafts import DraftConflict

LIMIT = 18
CHANGED = "图片或授权已变化，请重新打开训练室，逐张核对后再送审"


def _edition(scope, key, raw):
    return identity("training-image-v1", scope, key, raw)


def _allowed(asset):
    return asset_consent.approved(asset) and not asset.get("debug_id")


def catalog(db, scope, platform, sessions):
    # Reopening an older exercise must not turn an off-page picture into a silent omission.
    linked = {key for item in sessions for key in item.get("assets", [])}
    rows = db.execute("""
        SELECT id,data FROM objects WHERE kind='asset' AND
          (id IN (SELECT value FROM json_each(?)) OR rowid IN
           (SELECT rowid FROM objects WHERE kind='asset' ORDER BY rowid DESC LIMIT 150))
        ORDER BY rowid DESC
    """, (json.dumps(sorted(linked)),))
    options = []
    gallery = platform == "xiaohongshu"
    for key, raw in rows:
        asset = json.loads(raw)
        if _allowed(asset):
            row = {"id": key, "name": asset.get("name") or asset.get("title") or key[:12]}
            if gallery:
                row["edition"] = _edition(scope, key, raw)
            options.append(row)
    return {"images": options, **({"image_limit": LIMIT} if gallery else {})}


def _picks(body):
    if body["action"] == "submit":
        cover = body.get("cover")
        if "images" in body or "asset_ids" in body or not isinstance(cover, str) or not cover:
            raise ValueError("请先核对一张授权封面，多图请重新打开训练室选择")
        return {cover: None}
    images = body.get("images")
    if ("cover" in body or "asset_ids" in body or not isinstance(images, list) or not 1 <= len(images) <= LIMIT):
        raise ValueError("请确认 1 到 18 张图片的顺序，第一张为封面")
    selected = {}
    for row in images:
        if (not isinstance(row, dict) or set(row) != {"id", "edition"} or not isinstance(row["id"], str)
                or not row["id"] or row["id"] in selected or not isinstance(row["edition"], str) or not row["edition"]):
            raise ValueError("图片重复或版本不完整，请重新选择")
        selected[row["id"]] = row["edition"]
    return selected


def selected(store, db, scope, body):
    picks = _picks(body)
    ids = list(picks)
    rows = db.execute("SELECT id,data FROM objects WHERE kind='asset' AND id IN (SELECT value FROM json_each(?))",
                      (json.dumps(ids),)).fetchall()
    if len(rows) != len(ids):
        raise DraftConflict(CHANGED)
    for key, raw in rows:
        if not _allowed(json.loads(raw)) or (picks[key] and picks[key] != _edition(scope, key, raw)):
            raise DraftConflict(CHANGED)
    if asset_consent.revisions(db, {"asset_ids": ids}, store) is None:
        raise DraftConflict(CHANGED)
    return ids


def check_replay(row, body):
    if body["action"] == "submit_images" and row.get("handoff_image_digest") != identity(body.get("images")):
        raise DraftConflict("此版本已送审，不能更换配图或顺序，请打开待审核稿修改")
