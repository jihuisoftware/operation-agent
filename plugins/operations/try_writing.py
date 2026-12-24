"""User-requested text only. Never activates a saved plan or dispatches platform actions."""

import hashlib
import json
import re
import time
import uuid

from .business_run import active
from .policy import local_day, now_iso
from .store import encoded
from . import model, writing_document, writing_drafts


def identity(request):
    if not isinstance(request, str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,90}", request
    ):
        raise ValueError("试写请求标识无效")
    return "sample-draft:" + request


def public(row):
    return {k: row[k] for k in ("state", "draft") if k in row}


def current(db, key):
    row = db.execute(
        "SELECT data FROM objects WHERE kind='sample_draft' AND id=?", (key,)
    ).fetchone()
    return json.loads(row[0]) if row else {}


def save(db, key, row):
    db.execute(
        "INSERT INTO objects VALUES (?,'sample_draft',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
        (key, encoded(row), now_iso()),
    )
    return row


def status(store, request, cancel=False):
    key = identity(request)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if cancel else "BEGIN")
        row = current(db, key)
        if row.get("state") == "running":
            if cancel:
                return save(db, key, {**row, "state": "cancelled"})
            if not db.execute(
                "SELECT 1 FROM leases WHERE token=? AND expires>?",
                (row["lease"], time.time()),
            ).fetchone():
                row["state"] = "unknown"
        return row


def commit(store, key, token, version, answer):
    if not all(
        isinstance(answer.get(k), str) and answer[k].strip() for k in ("title", "body")
    ):
        raise ValueError("试写未返回完整标题和正文，请补充资料")
    fields = writing_drafts.fields(
        {
            "title": answer["title"].strip(),
            "document_version": writing_document.SCHEMA_VERSION,
            "document": writing_document.from_plain(answer["body"].strip()),
        }
    )
    stamp = now_iso()
    draft = dict(
        fields,
        id=uuid.uuid4().hex,
        origin={"kind": "derived"},
        revision=1,
        created=stamp,
        updated=stamp,
        archived=False,
    )
    draft["input_digest"] = writing_drafts.input_digest(draft)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, key)
        if row.get("state") != "running":
            return row
        if (
            not active(store, db)
            or db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
            != version
            or not db.execute(
                "SELECT 1 FROM leases WHERE token=? AND expires>?", (token, time.time())
            ).fetchone()
        ):
            raise ValueError("业务或计划已变化，停止保存试写")
        writing_drafts.store_draft(db, draft)
        return save(db, key, {**row, "draft": draft["id"], "state": "completed"})


def trial(store, body):
    request = body.get("request_id")
    key = identity(request)
    inputs = {k: body.get(k, "") for k in ("topic", "audience", "goal", "style")}
    if (
        not all(isinstance(v, str) and len(v) <= 800 for v in inputs.values())
        or not inputs["topic"].strip()
    ):
        raise ValueError("请填写试写主题，每项最多 800 字")
    version, policy = store.policy()
    digest = hashlib.sha256(encoded(inputs).encode()).hexdigest()
    if old := status(store, request):
        if old["digest"] != digest:
            raise ValueError("同一试写请求的要求已变化")
        return old
    if body.get("version") != version:
        raise ValueError("请重新打开当前计划")
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError("当前有任务正在执行，请稍后试写")
    try:
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if current(db, key) or not active(store, db):
                raise ValueError("试写请求或业务已变化")
            save(db, key, dict(state="running", digest=digest, lease=token))
        from .writing_style import WRITING_RULES, DRAFT_RULES
        from .writing_preferences import instructions, snapshot

        if inputs['topic'].strip() == policy.get('topic'):
            inputs['writing_skill'] = instructions(snapshot(store, policy, text=inputs["topic"]))

        result = model.generate(
            store,
            policy,
            local_day(policy),
            WRITING_RULES + DRAFT_RULES + "仅起草一篇可编辑图文。涉及不明确的事实标记待核实。返回 title、body 两个字符串。",
            inputs,
            manual=True,
            output_limit=1800,
        )
        return commit(store, key, token, version, result)
    except Exception:
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = current(db, key)
            if row.get("lease") == token and row["state"] == "running":
                save(db, key, {**row, "state": "unknown"})
        raise
    finally:
        store.release(token)
