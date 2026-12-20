"""An unfinished offline lesson in a second topic of the packaged desktop's test profile."""
import json
from pathlib import Path

from upgrade_lesson import call, practice_site, sample

NAME = "待核对试跑演练"


def seed(directory, primary):
    from plugins.operations import manual_platforms
    from plugins.operations.dashboard.workspace_api import selection

    scope = primary.scope
    sibling = directory.create(NAME, business=scope["business_id"])
    selection(sibling)
    try:
        store = directory.store(sibling["business_id"], sibling["topic_id"])
        with directory.connection() as db:
            pages = manual_platforms.pages(db, scope["account"])
        site = pages[0]["id"] if pages else practice_site(store)
        base = dict(site=site, device="d" * 64, account=scope["account"], epoch=scope["run_epoch"])
        call(store, base, "bind", 0, sample(0))
        call(store, base, "sample", 1, sample(1))
        call(store, base, "begin", 2, sample(2, "armed"))
        return sibling
    finally:
        selection(dict(business_id=scope["business_id"], topic_id=scope["id"]))


def restore(directory, sibling, enforce):
    from plugins.operations.recycle import change

    body = dict(sibling, kind="topic")
    preview = change(directory, dict(body, action="preview"))
    enforce(preview["counts"]["pending_phone"] == preview["counts"]["phone_lessons"] == 1,
            "预览未提示未完成的手机试跑")
    receipt = change(directory, dict(body, action="delete", ticket=preview["ticket"]))
    change(directory, dict(action="restore", id=receipt["id"]))


def exercise(stage, primary, enforce, *, window):
    if stage == "seed":
        return
    directory = primary.workspace
    path = Path("pending-topic.json")
    if stage == "upgrade":
        path.write_text(json.dumps(seed(directory, primary)))
    sibling = json.loads(path.read_text())
    if stage == "return" and not window:
        restore(directory, sibling, enforce)
    # The window run must actually move and restore the topic. Merely
    # dismissing the preview would leave the same visible name and lesson.
    store = directory.store(sibling["business_id"], sibling["topic_id"])
    with store.connection() as db:
        changed = db.execute("""SELECT version FROM directory.agent_revisions
            WHERE kind='topic_review' AND owner=?""", (sibling["topic_id"],)).fetchone()
        enforce((changed[0] if changed else 0) == (2 if stage == "return" else 0), "未完成一次移入回收站和恢复")
        row, = db.execute("""SELECT revision,json_extract(data,'$.stage') FROM directory.phone_lessons
                          WHERE topic=?""", (sibling["topic_id"],))
        enforce(tuple(row) == (3, "pending") and not store.scope["archived"] and store.scope["name"] == NAME,
                "原手机待核对试跑或主题丢失")
        for table in ("commands", "actions", "write_permits"):
            enforce(not db.execute(f"SELECT 1 FROM {table}").fetchone(), f"恢复时产生额外记录 {table}")
        enforce(not db.execute("SELECT 1 FROM directory.recycle_bin WHERE topic=?", (sibling["topic_id"],)).fetchone(),
                "试跑主题仍在回收站")
    if stage == "return":
        enforce(store.policy()[1]["paused"], "恢复后主题自动启动")
        print("pending trial retained after one topic removal and restore, paused, no dispatch")
