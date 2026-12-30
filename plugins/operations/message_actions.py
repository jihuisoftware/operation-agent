"""Operator actions affect local ownership, never submit a platform reply."""

import json

from .message_storage import initialize, owner, table
from .messages import Conflict, lookup, present
from .policy import now_iso


def change(store, ident, body):
    operation, revision = body.get("operation"), body.get("revision")
    if operation not in ("take", "handle", "transfer", "ignore", "follow") or not isinstance(revision, str):
        raise ValueError("请选择操作并提交当前消息版本")
    if operation == "transfer" and not isinstance(body.get("target_topic"), str):
        raise ValueError("请选择目标主题")
    initialize(store)
    if operation == "follow":
        from .follower_messages import request as request_follow
        return request_follow(store, ident, revision)
    request = {
        "operation": operation,
        "revision": revision,
        "from": owner(store),
        "to": body.get("target_topic", "") if operation == "transfer" else "",
    }
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        saved = db.execute(f"SELECT history FROM {table(store)} WHERE id=?", (ident,)).fetchone()
        history = json.loads(saved[0]) if saved else []
        if any(entry.get("request") == request for entry in history):
            return {"ok": True}
        row = lookup(store, db, ident)
        if store.workspace and row["kind"] == "dm" and row["item"] and json.loads(row["item"]).get("thread_id"):
            from .business_run import active
            from .operator_targets import account_identity
            if (not active(store,db) or body.get("epoch")!=store.scope["run_epoch"]
                    or row["account"] != body.get("account")
                    or row["account"] != account_identity(db, store.scope["account"],"xiaohongshu")):
                raise Conflict("业务或私信账号已变化，请刷新")
        allowed = {"manual", "working", "auto"}
        if operation == "take":
            allowed.update(("review_pending","review_generate","review_approved","needs_answer","follow_up","phone_returned"))
        if operation == "handle":
            allowed.add("follow_up")
        if present(row)["revision"] != revision or row["state"] not in allowed:
            raise Conflict("消息状态已变化，请刷新后处理")
        if operation == "ignore" and row["kind"] != "follow":
            raise ValueError("只有关注通知可忽略")
        next_topic = row["topic"]
        status = {"take": "working", "handle": "handled", "transfer": "manual", "ignore": "ignored"}[operation]
        if operation == "transfer":
            next_topic = transfer_target(store, db, row, request["to"])
        stamp = now_iso()
        history.append({"event": operation, "actor": "operator", "at": stamp, "request": request})
        reason = {"take": "人工已接手", "handle": "已在本地标记处理完成", "transfer": "由其他主题人工转交", "ignore": "人工已忽略此次关注"}[
            operation
        ]
        if operation == "transfer" and row["kind"] != "dm":
            # The private message keeps its ownership history in the inbox only.
            snapshot = {
                **present(row),
                "state": "transferred",
                "message": ident,
                "updated": stamp,
                "target_topic": next_topic,
                "history": history,
            }
            db.execute(
                "INSERT INTO events(at,kind,data) VALUES (?,'message_transferred',?)",
                (stamp, json.dumps(snapshot)),
            )
        db.execute(
            f"UPDATE {table(store)} SET status=?,topic=?,revision=revision+1,history=?,reason=?,updated=? WHERE id=?",
            (status, next_topic, json.dumps(history), reason, stamp, ident),
        )
        if operation in ("handle", "transfer") and row["kind"].endswith(":reply") and row["kind"] != "zhihu:reply":
            from .site_reply import KIND, key

            db.execute("DELETE FROM objects WHERE id=? AND kind=?", (key(ident), KIND))
    return {"ok": True}


def transfer_target(store, db, row, topic):
    from .business_run import active
    if not active(store, db):
        raise Conflict("业务已停止，请在当前业务操作")
    if not store.workspace or topic == row["topic"] or row["action_id"]:
        raise Conflict("当前消息不能转交")
    target = db.execute(
        "SELECT b.account FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id "
        "WHERE t.id=? AND b.id=? AND t.archived=0 AND b.archived=0",
        (topic, store.scope["business_id"]),
    ).fetchone()
    original = db.execute(
        "SELECT account FROM directory.businesses WHERE id=? AND archived=0", (store.scope["business_id"],)
    ).fetchone()
    if not target or not original or original[0] != target[0] or target[0] != row["slot"] or not row["target"]:
        raise ValueError("只能转交给共用原账号的其他有效主题")
    db.execute(
        "INSERT INTO directory.account_claims VALUES(?,?,?,?,'') ON CONFLICT(account_id,kind,target) "
        "DO UPDATE SET topic_id=excluded.topic_id WHERE topic_id=? AND action_id=''",
        (row["slot"], row["kind"], row["target"], topic, row["topic"]),
    )
    if not db.execute("SELECT changes()").fetchone()[0]:
        raise Conflict("消息归属已变化，请刷新")
    return topic


def transfers(store, kind, before, platform="", *, notifications_only=False, page=None):
    from .message_time import listing_page
    if kind not in ("", "dm", "reply", "follow", "reaction"):
        raise ValueError("未知消息类型")
    from .site_notifications import site_id
    if platform not in ("", "zhihu", "xiaohongshu", "weibo") and not site_id(platform):
        raise ValueError("消息平台无效")
    match = " FROM events WHERE kind='message_transferred' AND (?='' OR json_extract(data,'$.kind')=?)"
    if notifications_only:
        match += " AND json_extract(data,'$.kind') IN ('reply','follow','reaction')"
    params = [kind, kind]
    if platform:
        match += " AND COALESCE(json_extract(data,'$.platform'),'xiaohongshu')=?"
        params.append(platform)
    with store.connection() as db:
        db.execute("BEGIN")
        rows, info = listing_page(db, match, params, before, page, payload="data", tie="id")
    return {
        "items": [{**json.loads(r["data"]), "id": "transfer-" + str(r["id"])} for r in rows],
        **info,
    }


def transfer_detail(db, identity):
    row = db.execute(
        "SELECT data FROM events WHERE kind='message_transferred' AND id=?", (identity[9:],)
    ).fetchone()
    if not row:
        raise KeyError("当前主题没有这条转交记录")
    return {**json.loads(row["data"]), "id": identity}
