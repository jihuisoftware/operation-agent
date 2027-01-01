"""A one-way handoff creates a new human-review manuscript without editing the original."""
import json

from .. import analysis_publication, content_release, content_versions, folder_files, writing_integrity
from ..store import encoded
from ..policy import now_iso
from . import book, creative, materials


def prepare(store, db, data, current, policy, version, body):
    item, row = book.locate(data, body["version_id"])
    if row.get("handoff"):
        return {"saved": row["handoff"]}
    if body["platform"] != "xiaohongshu" or body.get("confirmed") is not True:
        raise ValueError("请核对目标平台、正文和引用。当前正式图文审核通道为小红书")
    if len(row["title"]) > 20 or len(row["body"]) > 900:
        raise ValueError("请先把标题调整为 20 字以内、正文调整为 900 字以内")
    materials.validate(db, policy, current, body["platform"], item)
    linked = list(item["links"])
    topic = item.get("creative_topic")
    if topic and body.get("source"):
        raise ValueError("创作卡的引用已锁定，请回到选题管理修改")
    if body.get("source"):
        extra = materials.source(db, policy, body["source"])
        if extra["id"] not in linked:
            linked.append(extra["id"])
    if not linked:
        raise ValueError("请先选择一条与文章内容相符的公开资料作为依据")
    cover = body.get("cover")
    if not isinstance(cover, str) or not cover:
        raise ValueError("请先在图片素材中授权一张图片，再选作封面")
    parent = materials.parent(db, current, body["platform"], item)
    if topic:
        parent["selected_topic"] = topic
    value = {"title": row["title"], "body": row["body"], "asset_ids": [cover], "source_ids": linked}
    if topic:
        creative.check_submission(store, db, policy, dict(value, selected_topic=topic))
    return {"parent": parent, "value": value, "links": materials.link(db, policy, linked),
            "assets": writing_integrity.asset_revisions(db, [cover])}


def build(store, pending, policy, version):
    content = content_versions.proposed(store, pending["parent"], pending["value"], policy, version, design_cover=False)
    content.pop("parent_content_id", None)
    content.pop("revision_root_id", None)
    content.pop("manual_revision", None)
    content.update(require_operator_release=True, manual=True, state="pending_review",
                   quality={"pass": None, "reason": "来自写作训练室，等待人工审核"})
    content_release.validate(store, content)
    return content


def commit(store, db, data, current, policy, body, pending, content):
    item, row = book.locate(data, body["version_id"])
    materials.validate(db, policy, current, body["platform"], item)
    for key, signature in pending["links"].items():
        materials.source(db, policy, key, signature)
    writing_integrity.confirm_assets(db, content["asset_ids"], pending["assets"])
    creative.check_submission(store, db, policy, content)
    analysis_publication.check(db, {"kind": "publish", "content": content, "human_review": True}, policy)
    if db.execute("SELECT 1 FROM objects WHERE kind='content' AND json_extract(data,'$.body')=?",
                  (content["body"],)).fetchone():
        raise ValueError("正式内容库已有相同正文，请修改或直接查看原稿")
    key = book.uid()
    content.update(training_version=row["id"], writing_skill={"scope": current["key"], "scene": item["scene"],
                   "revision": current["revision"], "platform": body["platform"]})
    db.execute("INSERT INTO objects VALUES (?,'content',?,?)", (key, encoded(content), now_iso()))
    from ..daily_tasks import record_draft
    record_draft(store, db, {**content, "id": key})
    row["handoff"] = key
    return folder_files.queue(store, db, "content", key, content)
