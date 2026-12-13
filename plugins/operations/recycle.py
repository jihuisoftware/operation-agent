"""Profile-local recycle bin. Only the private dashboard exposes mutation routes."""

from datetime import datetime, UTC, timedelta
import json
import logging
import sqlite3
import uuid

from . import recycle_materials as materials
from . import business_run, recycle_scopes as scopes, recycle_works as works
from .assistant_scope import fingerprint

RETENTION = timedelta(days=30)


def identity(body, key):
    value = body.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError("缺少明确的删除对象")
    return value


def listing(directory):
    with directory.connection() as db:
        items = [
            dict(row)
            for row in db.execute("""SELECT id,kind,business,topic,expires,json_extract(data,'$.name') AS name,
            json_extract(data,'$.created') AS created,json_extract(data,'$.purging') AS purging,json_extract(data,'$.material') AS material
            ,(SELECT name FROM businesses WHERE id=recycle_bin.business) AS business_name
            ,(SELECT name FROM topics WHERE id=recycle_bin.topic) AS topic_name
            FROM recycle_bin ORDER BY expires DESC""")
        ]
        records = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM removed_publications ORDER BY created DESC"
            )
        ]
    return {"items": items, "records": records}


def confirm(db, body, info, business, topic, epoch, namespace):
    ticket = fingerprint([body["kind"], business, topic, info, epoch])
    if body["action"] == "preview":
        return {"ticket": ticket, "counts": info["counts"], "name": info["name"]}
    if ticket != body.get("ticket"):
        raise ValueError("内容或运营状态已变化，请刷新后重新确认")
    key = uuid.uuid4().hex
    now = datetime.now(UTC)
    info["created"] = now.isoformat()
    db.execute(
        f"INSERT INTO {namespace}recycle_bin VALUES (?,?,?,?,?,?)",
        (
            key,
            body["kind"],
            business,
            topic,
            (now + RETENTION).isoformat(),
            json.dumps(info, ensure_ascii=False),
        ),
    )
    return {"id": key}


def work_change(directory, body, business, topic):
    store = directory.store(business, topic)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            """SELECT 1 FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id
             WHERE t.id=? AND b.id=? AND t.archived=0 AND b.archived=0""",
            (topic, business),
        ).fetchone():
            raise ValueError("当前内容只读或已移除")
        material = body["kind"] == "materials"
        info = (
            materials.inspect(store, db, body)
            if material
            else works.inspect(db, body.get("items"))
        )
        result = confirm(
            db,
            body,
            info,
            business,
            topic,
            business_run.current(directory, db)[1],
            "directory.",
        )
        if "id" in result:
            if material:
                materials.remove(db, info, business, result["id"])
            else:
                works.remove(db, info, topic)
        return result


def move(directory, body):
    kind = body.get("kind")
    if kind not in ("works", "materials", "topic", "business"):
        raise ValueError("未知删除类型")
    business = identity(body, "business_id")
    if kind == "business" and body.get("topic_id") is not None:
        raise ValueError("主题请求不能删除整个业务")
    topic = None if kind == "business" else identity(body, "topic_id")
    if kind in ("works", "materials"):
        return work_change(directory, body, business, topic)
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        info = scopes.inspect(directory, db, kind, business, topic)
        result = confirm(
            db, body, info, business, topic, business_run.current(directory, db)[1], ""
        )
        if "id" in result:
            scopes.remove(directory, db, kind, business, info)
            db.execute(
                "UPDATE recycle_bin SET data=? WHERE id=?",
                (json.dumps(info), result["id"]),
            )
    if "id" in result:
        scopes.finalize_ledgers(directory, result["id"])
    return result


def item(db, key, restore):
    row = db.execute("SELECT * FROM recycle_bin WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("回收站记录不存在或已处理")
    info = json.loads(row["data"])
    if restore and (
        info.get("purging") or row["expires"] <= datetime.now(UTC).isoformat()
    ):
        raise ValueError("已过保留期或正在清理，不能恢复")
    return row, info


def finish_work(directory, key, restore):
    with directory.connection() as db:
        row, _ = item(db, key, restore)
        topic = db.execute(
            "SELECT * FROM topics WHERE id=? AND business_id=?",
            (row["topic"], row["business"]),
        ).fetchone()
        path = scopes.ledger(directory, topic)
        if not path.exists():
            raise ValueError("主题数据不可用")
        db.execute("ATTACH DATABASE ? AS child", (str(path),))
        db.execute("BEGIN IMMEDIATE")
        row, info = item(db, key, restore)
        if (
            restore
            and not db.execute(
                "SELECT 1 FROM topics WHERE id=? AND archived<2", (row["topic"],)
            ).fetchone()
        ):
            raise ValueError("请先恢复所属业务和主题")
        if row["kind"] == "materials":
            materials.finish(db, row, info, restore)
        else:
            works.finish(db, info, restore)
        db.execute("DELETE FROM recycle_bin WHERE id=?", (key,))


def finish(directory, key, restore):
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row, _ = item(db, key, restore)
        if not restore and row["kind"] not in ("works", "materials"):
            # Commit the irreversible intent first. A retry can resume an interrupted
            # multi-ledger purge, but cannot expose a partially erased workspace.
            db.execute(
                """UPDATE recycle_bin SET data=json_set(data,'$.purging',1)
              WHERE business=? AND (? IS NULL OR topic=?)""",
                (row["business"], row["topic"], row["topic"]),
            )
    if row["kind"] in ("works", "materials"):
        finish_work(directory, key, restore)
    else:
        scopes.finalize_ledgers(directory, key)
        with directory.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row, info = item(db, key, restore)
            if restore:
                scopes.restore(db, row, info)
                db.execute("DELETE FROM recycle_bin WHERE id=?", (key,))
            else:
                scopes.purge(directory, db, row)
    return {"ok": True}


def change(directory, body):
    action = body.get("action")
    if action in ("preview", "delete"):
        return move(directory, body)
    if action == "restore" or (action == "purge" and body.get("confirmed") is True):
        key = identity(body, "id")
        if "business_id" in body or "topic_id" in body:
            with directory.connection() as db:
                row, _ = item(db, key, action == "restore")
                if (row["business"], row["topic"]) != (
                    body.get("business_id"),
                    body.get("topic_id"),
                ):
                    raise ValueError("回收站记录不属于当前业务或主题")
        return finish(directory, key, action == "restore")
    raise ValueError("请先确认回收站操作")


def expire(directory, now=None):
    end = (now or datetime.now(UTC)).isoformat()
    with directory.connection() as db:
        keys = db.execute(
            "SELECT id FROM recycle_bin WHERE expires<=? ORDER BY expires LIMIT 50",
            (end,),
        ).fetchall()
    for (key,) in keys:
        try:
            finish(directory, key, False)
        except (ValueError, sqlite3.Error, OSError):
            # A missing or busy topic must not interrupt other businesses' daily work.
            with directory.connection() as db:
                if db.execute(
                    "SELECT 1 FROM recycle_bin WHERE id=?", (key,)
                ).fetchone():
                    logging.getLogger(__name__).warning(
                        "回收站到期清理未完成，稍后重试", exc_info=True
                    )
