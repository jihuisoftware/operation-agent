"""Local creative comparisons and one-field corrections. The persisted title is always public."""
import json
import re

from . import asset_consent, creative_cards, writing_integrity
from .creative_writing import card_of
from .revision_lineage import require_current

TITLE_REQUIRED = "无标题仅供预览，暂未验证平台发布。请先填写公开标题。"
PARTS = ("title", "body", "asset_ids")
FIELDS = {"preview_edit", "content_revision", "version", "request_id",
          "expected_release_revision", "cancel_original_schedule"}


def publishable(row):
    if row.get("public_title_mode", "legacy") not in ("legacy", "explicit"):
        return False
    if not card_of(row) and "public_title_mode" not in row:
        return True
    return isinstance(row.get("title"), str) and bool(row["title"].strip())


def require_title(row):
    if not publishable(row):
        raise ValueError(TITLE_REQUIRED)


def _recommend(row, card):
    def compact(text):
        return re.sub(r"[\W_]", "", text).casefold()

    title = compact(row["title"])
    if card["scene"] in ("知识科普", "产品介绍", "互动求助") or row.get("public_title_mode") == "explicit":
        return "建议保留标题，便于读者看清问题或主题。"
    if title and (compact(row["body"]).startswith(title) or title == compact(card["focus"])):
        return "标题重复了正文或提前点明看点，可以对照无标题版。"
    return "看看标题是否增加了信息，或提前说出了画面里的趣味。"


def _editable(row):
    return (card_of(row) and row.get("asset_ids") and not row.get("debug_id")
            and not row.get("kanban_target") and not row.get("publication_state")
            and row.get("visibility", "public") == "public")


def describe(db, row):
    if not _editable(row) or not publishable(row):
        return None
    card = card_of(row)
    previous = row.get("preview_last_part")
    undo = None
    if previous in PARTS:
        try:
            undo = _undo(db, row)[previous]
        except ValueError:
            previous = None
    choices = creative_cards.assets(db)
    observed = {"asset_ids": [choice["id"] for choice in choices]}
    asset_consent.annotate(db, [observed])
    return {
        "work_name": row.get("work_name") or row["title"],
        "title_mode": row.get("public_title_mode", "legacy"),
        "allow_omission": True,
        "advice": _recommend(row, card),
        "undo": previous if previous in PARTS else None,
        "undo_value": undo,
        "rich": bool(row.get("editor_document")),
        "choices": choices,
        "consent": observed.get("asset_consent", {}),
    }


def inherit(current, value):
    if card_of(current) and card_of(value):
        value["work_name"] = current.get("work_name") or current["title"]
        if current.get("public_title_mode") == "explicit" or (value.get("manual_revision") and value["title"] != current["title"]):
            value.setdefault("public_title_mode", "explicit")
        if value.get("public_title_mode") == "legacy":
            value.pop("public_title_mode")


def _undo(db, parent):
    field = parent.get("preview_last_part")
    if field not in PARTS:
        raise ValueError("没有可撤回的局部修改")
    key = f'content-edit:{parent["id"]}:{parent["edit_revision"]}'
    row = db.execute("SELECT data FROM objects WHERE kind='content_edit_history' AND id=?", (key,)).fetchone()
    if not row:
        raise ValueError("修改历史不可用，请刷新稿件")
    previous = json.loads(row[0])["content"]
    if card_of(previous) != card_of(parent):
        raise ValueError("创作卡已变化，请刷新稿件")
    return previous


def _checked_value(field, value, parent):
    if parent.get("editor_document") and field != "title":
        raise ValueError("富文本稿件请在独立写稿页修改正文和图片")
    if value == parent[field]:
        raise ValueError("本次没有修改")
    if field == "asset_ids":
        if (not isinstance(value, list) or not 1 <= len(value) <= 18 or
                not all(isinstance(key, str) and key for key in value) or len(set(value)) != len(value)):
            raise ValueError("请选择 1 到 18 张不同的授权图片")
        original = card_of(parent)["asset_id"]
        if original and original not in value:
            raise ValueError("须保留创作卡确认的实拍图")
        return value
    if not isinstance(value, str) or not value.strip() or value.strip() == parent[field]:
        raise ValueError("请输入有变化的公开标题或配文")
    if field == "title" and (len(value.strip()) > 20 or not value.strip().isprintable()):
        raise ValueError("请填写不超过 20 字的单行公开标题")
    if field == "body" and len(value.strip()) > 900:
        raise ValueError("配文不能超过 900 字")
    return value.strip()


def _check_owner(store, db, parent, policy):
    from .business_run import active

    if not _editable(parent) or not active(store, db):
        raise ValueError("请在当前业务打开带图创作卡稿件")
    require_title(parent)
    require_current(db, parent["id"])
    creative_cards.check_binding(store, db, policy, card_of(parent))
    if db.execute("SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?",
                  (parent["id"],)).fetchone():
        raise ValueError("稿件已有发布记录，请先核对操作结果")


def prepare(store, db, parent, policy, body):
    edit = body["preview_edit"]
    if (set(body) - FIELDS or type(body.get("expected_release_revision")) is not int
            or not isinstance(edit, dict) or edit.get("part") not in (*PARTS, "undo")):
        raise ValueError("每次只能修改标题、配文或图片中的一项")
    _check_owner(store, db, parent, policy)
    undo = edit["part"] == "undo"
    if set(edit) != ({"part", "confirmed_assets"} if undo else {"part", "value", "confirmed_assets"}):
        raise ValueError("请核对修改内容与配图授权")
    field = parent.get("preview_last_part") if undo else edit["part"]
    value = _undo(db, parent)[field] if undo else edit["value"]
    changes = {field: _checked_value(field, value, parent)}
    ids = changes.get("asset_ids", parent["asset_ids"])
    if field == "asset_ids" and not undo:
        allowed = {item["id"] for item in creative_cards.assets(db)} | set(parent["asset_ids"])
        if not set(ids) <= allowed:
            raise ValueError("请重新选择可用的授权图片")
    observed = parent.get("preview_previous_consent") if undo and field == "asset_ids" else edit["confirmed_assets"]
    if not isinstance(observed, dict) or asset_consent.revisions(db, {"asset_ids": ids}, store) != observed:
        raise ValueError(asset_consent.CHANGED)
    return changes, writing_integrity.asset_revisions(db, ids)


def confirm(store, db, parent, policy, body, value, revisions, release):
    if release and release["state"] != "cancelled" and not body.get("cancel_original_schedule"):
        raise ValueError("请先确认保存后原审核与排期将失效")
    changes, _ = prepare(store, db, parent, policy, body)
    if any(value[field] != expected for field, expected in changes.items()):
        raise ValueError("编辑期间稿件已变化，请刷新")
    writing_integrity.confirm_assets(db, value["asset_ids"], revisions)
    if body["preview_edit"]["part"] == "undo" and "title" in changes:
        value["public_title_mode"] = _undo(db, parent).get("public_title_mode", "legacy")
    elif body["preview_edit"]["part"] != "undo":
        value["preview_last_part"] = next(iter(changes))
        if "asset_ids" in changes:
            value["preview_previous_consent"] = asset_consent.revisions(db, parent, store)
