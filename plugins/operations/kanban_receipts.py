"""Project durable operations evidence back onto the originating board card."""
from contextlib import closing
import json
import logging
from pathlib import Path
import sqlite3

from .execution.xhs_account import account_problem
from .content_edits import latest_action
from .content_release import load
from .publication_status import complete, summary
from .writing_drafts import key as draft_key

log = logging.getLogger(__name__)


def receipt(db, link):
    draft = db.execute("SELECT data FROM objects WHERE id=?", (draft_key(link["draft"]),)).fetchone()
    data = json.loads(draft[0]) if draft else {}
    identity = (data.get("last_submission") or {}).get("content_id")
    content = db.execute("SELECT data FROM objects WHERE id=? AND kind='content'", (identity,)).fetchone()
    action = latest_action(db, identity, json.loads(content[0])) if content else None
    policy = db.execute("SELECT json_extract(data,'$.account_id') FROM settings WHERE id=1").fetchone()
    problem = account_problem(db, link["business_id"], link["target"], policy[0])
    if action:
        result = json.loads(action["result"])
        if complete(dict(action)):
            return f"小红书已发布，运营发布记录 {action['id']}", "published"
        if action["state"] in ("submitted", "unknown"):
            return f"发布待核对。{summary(result)}（记录 {action['id']}）", "pending"
        labels = {"queued": "排队中", "executing": "执行中", "blocked": "受阻", "failed": "失败",
                  "cancelled": "已取消", "confirmed_not_published": "已确认未发布"}
        detail = result.get("error") or result.get("detail") or result.get("reason") or problem
        return f"发布{labels.get(action['state'], '待核对')}。{detail}（记录 {action['id']}）", "pending"
    release = load(db, identity) if identity else None
    if release:
        state = release["state"]
        if state == "scheduled":
            detail = f"审核通过，排期 {release['publish_at']}"
        else:
            detail = release.get("detail") or {"waiting_slot": "已审核，等待可用时段", "cancelled": "排期已取消"}.get(state, "请核对排期状态")
    elif content:
        from .kanban_review import waiting_detail
        detail = waiting_detail(db, json.loads(content[0]), identity)
    elif not data or data.get("archived"):
        return "写作草稿已归档或移除", "archived"
    else:
        detail = f"请在「内容 → 写作草稿」核对来源并提交审核，草稿 {link['draft']}"
    return "。".join(filter(None, (detail, problem))), "pending"


def changed(db):
    keys = []
    for row in db.execute("SELECT id,data FROM objects WHERE kind='kanban_publication'"):
        link = json.loads(row["data"])
        message, _ = receipt(db, link)
        if message != link.get("last_receipt"):
            keys.append(row["id"])
    return keys


def sync(store, keys):
    for key in keys:
        try:
            deliver(store, key)
        except (sqlite3.Error, OSError) as exc:
            log.warning("看板回执暂未写入 %s: %s", key, exc)


def deliver(store, key):
    from hermes_cli import kanban_db as kb
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='kanban_publication'", (key,)).fetchone()
        if not row:
            return
        link = json.loads(row[0])
        message, state = receipt(db, link)
        if message == link.get("last_receipt"):
            return
        # Open only the dispatcher-pinned existing board. A deleted board must never be recreated.
        uri = Path(link["board_db"]).as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as board:
            board.row_factory = sqlite3.Row
            with kb.write_txn(board):
                if not kb.get_task(board, link["task"]):
                    return
                last = board.execute("SELECT body FROM task_comments WHERE task_id=? AND author='运营发布' "
                                     "ORDER BY id DESC LIMIT 1", (link["task"],)).fetchone()
                if not last or last[0] != message:
                    kb.add_comment(board, link["task"], "运营发布", message)
        db.execute("UPDATE objects SET kind=?,data=json_set(data,'$.last_receipt',?) WHERE id=?",
                   ("kanban_publication" if state == "pending" else "kanban_publication_closed", message, key))
