"""Operator-selected scope and durable receipts for conversation tools."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from .policy import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS assistant_chats(session_id TEXT PRIMARY KEY,businesses TEXT NOT NULL,kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_origins(session_id TEXT PRIMARY KEY,submission_id TEXT NOT NULL,context TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_receipts(id TEXT PRIMARY KEY,session_id TEXT NOT NULL,topic_id TEXT NOT NULL,
    signature TEXT NOT NULL,state TEXT NOT NULL,result TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_declined_turns(session_id TEXT NOT NULL,turn_id TEXT NOT NULL,at TEXT NOT NULL,
    PRIMARY KEY(session_id,turn_id));
CREATE TABLE IF NOT EXISTS assistant_approvals(id TEXT PRIMARY KEY,session_id TEXT NOT NULL,decision TEXT NOT NULL,
    previews TEXT NOT NULL,expires REAL NOT NULL,updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_aliases(topic_id TEXT NOT NULL,name TEXT NOT NULL,PRIMARY KEY(topic_id,name));
"""


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def session_root(session_id):
    if not session_id:
        raise ValueError("缺少宿主会话身份")
    from state.store import SessionDB

    with SessionDB(read_only=True) as history:
        row = history.get_session_list_row(session_id)
        if not row or row["hidden"] or row["source"] not in ("gui", "desktop", "local"):
            raise ValueError("需要当前配置空间中的桌面会话")
        return history.get_compression_lineage(session_id)[0]


def resolve(directory, root):
    with directory.connection() as db:
        row = db.execute(
            "SELECT businesses,kind FROM assistant_chats WHERE session_id=?", (root,)
        ).fetchone()
        if row:
            businesses=json.loads(row["businesses"])
            if row["kind"]=="business" and db.execute("SELECT 1 FROM businesses WHERE id=? AND archived>=2",(businesses[0],)).fetchone():
                raise ValueError("此业务已删除")
            return row["kind"], businesses, None
        row = db.execute(
            "SELECT t.business_id,t.id FROM topic_chats c JOIN topics t ON c.topic_id=t.id WHERE session_id=? AND t.archived<2",
            (root,),
        ).fetchone()
    if row:
        return "topic", [row[0]], row[1]
    raise ValueError("此会话尚未绑定运营范围，请选择业务后绑定")


def business_chat(db, business):
    from state.store import SessionDB
    rows = db.execute(
        "SELECT c.session_id FROM assistant_chats c JOIN assistant_origins o USING(session_id) "
        "WHERE c.kind='business' AND c.businesses=? ORDER BY o.rowid DESC", (json.dumps([business]),)
    ).fetchall()
    if rows:
        with SessionDB(read_only=True) as history:
            for row in rows:
                tip = history.get_compression_tip(row[0])
                session = history.get_session_list_row(tip)
                if session and not session["hidden"] and session["source"] in ("gui", "desktop", "local"):
                    return tip
    return None


def bind(directory, root, businesses, kind, *, origin=None):
    if (
        kind not in ("business", "management")
        or not isinstance(businesses, list)
        or not businesses
    ):
        raise ValueError("请选择业务范围")
    allowed = {r["id"] for r in directory.catalog()["businesses"]}
    ids = sorted(set(businesses))
    if not set(ids) <= allowed or (kind == "business" and len(ids) != 1):
        raise ValueError("业务范围无效")
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if kind=="business" and origin:
            from .business_assistant import require_current
            require_current(directory,db,ids[0])
        if db.execute(
            "SELECT 1 FROM topic_chats WHERE session_id=?", (root,)
        ).fetchone():
            raise ValueError("主题对话不能扩大管理范围，请打开业务助手")
        encoded = json.dumps(ids)
        row = db.execute(
            "SELECT businesses,kind FROM assistant_chats WHERE session_id=?", (root,)
        ).fetchone()
        if not row and kind == "business" and origin and business_chat(db, ids[0]):
            raise ValueError("专属对话已建立，请重新打开业务助手")
        if row and tuple(row) != (encoded, kind):
            raise ValueError("该会话已绑定其他范围，请新建管理对话")
        db.execute(
            "INSERT OR IGNORE INTO assistant_chats VALUES (?,?,?)",
            (root, encoded, kind),
        )
        if origin:
            db.execute(
                "INSERT OR IGNORE INTO assistant_origins VALUES (?,?,?)",
                (root, *origin),
            )
    return ids


def topics(directory, root):
    _, businesses, topic = resolve(directory, root)
    return [
        r
        for r in directory.catalog()["topics"]
        if r["business_id"] in businesses and (topic is None or topic == r["id"])
    ]


def cutoff(directory):
    with directory.connection() as db:
        return json.loads(
            db.execute(
                "SELECT data FROM preferences WHERE id='assistant_cutoff'"
            ).fetchone()[0]
        )


def writable_record(store, table, identity, boundary, kind=None):
    cols = {"objects": "created", "actions": "created", "runs": "started"}
    with store.connection() as db:
        row = (
            db.execute(f"SELECT * FROM {table} WHERE id=?", (identity,)).fetchone()
            if table in cols
            else None
        )
    if not row or (kind and row["kind"] != kind):
        raise ValueError("当前主题找不到指定记录")
    if datetime.fromisoformat(row[cols[table]]) < datetime.fromisoformat(boundary):
        raise ValueError("上线前的记录只读")
    return dict(row)


def receipt_value(row):
    state = row["state"]
    result = json.loads(row["result"])
    if state == "executing" and datetime.fromisoformat(row["created"]) <= datetime.now(
        UTC
    ) - timedelta(minutes=10):
        state = "needs_review"
        result = {
            "action": result.get("action"),
            "detail": "尚未收到执行结果，请核对原记录",
        }
    return {"state": state, "result": result}


def receipt(db, key, sig, table="assistant_receipts"):
    row = db.execute(
        f"SELECT signature,state,result,created FROM {table} WHERE id=?", (key,)
    ).fetchone()
    if row and row["signature"] != sig:
        raise ValueError("请求标识与原操作不一致")
    return receipt_value(row) if row else None


def record(db, table, key, root, topic, sig, state, value):
    db.execute(
        f"INSERT INTO {table} VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,result=excluded.result",
        (
            key,
            root,
            topic,
            sig,
            state,
            json.dumps(value, ensure_ascii=False),
            now_iso(),
        ),
    )
