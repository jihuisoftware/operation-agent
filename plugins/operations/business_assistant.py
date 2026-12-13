"""Business-specific identity and read-only transcript, independent of the active topic."""

import json

from .assistant_scope import business_chat
from .business_run import current
from .operator_memory import save
from .policy import now_iso

KEY = "business-assistant"
AVATARS = ("", "☕", "🌿", "🐾", "🎨", "💡", "📚", "🌻", "🪴")


def profile(db, business):
    row = db.execute(
        "SELECT data FROM resources WHERE business_id=? AND kind='operator_setting' AND id=?",
        (business, KEY),
    ).fetchone()
    return json.loads(row[0]) if row else {"revision": 0}


def describe(directory, db, business):
    row = db.execute(
        "SELECT name,archived,paused FROM businesses WHERE id=? AND archived<2", (business,)
    ).fetchone()
    if not row:
        raise ValueError("找不到该业务")
    owner, epoch = current(directory, db)
    return {
        "business": business,
        "name": row["name"],
        "assistant": profile(db, business),
        "epoch": epoch,
        "read_only": bool(owner != business or row["archived"] or row["paused"]),
    }


def require_current(directory, db, business):
    info = describe(directory, db, business)
    if info["read_only"]:
        raise ValueError("该业务已停止，仅可查看历史。请先在业务与主题中恢复运营。")
    return info


def update(directory, body):
    business = body.get("business")
    avatar = body.get("avatar", "")
    name = body.get("name", "")
    style = body.get("style", "")
    if (
        not isinstance(business, str)
        or avatar not in AVATARS
        or not isinstance(name, str)
        or not isinstance(style, str)
    ):
        raise ValueError("助手设置格式不正确")
    if len(name) > 24 or len(style) > 200 or not name.isprintable() and name:
        raise ValueError("助手名称限 24 字，工作风格限 200 字")
    from .assistant_portraits import make_record, select

    record = make_record(body["image"]) if "image" in body else None
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        info = require_current(directory, db, business)
        revision = info["assistant"]["revision"]
        if info["epoch"] != body.get("epoch") or revision != body.get("revision"):
            raise ValueError("业务或助手设置已变化，请刷新后再保存")
        row = {
            "id": KEY,
            "name": name.strip(),
            "avatar": avatar,
            "portrait": select(db, business, info["assistant"], body, record),
            "style": style.strip(),
            "revision": revision + 1,
            "created": now_iso(),
        }
        save(db, business, "operator_setting", row)
        return row


def history(directory, business, offset):
    from state.store import SessionDB

    with directory.connection() as db:
        db.execute("BEGIN")
        info = describe(directory, db, business)
        tip = business_chat(db, business)
    rows = []
    if tip:
        with SessionDB(read_only=True) as sessions:
            rows = sessions.get_messages(
                tip,
                include_ancestors=True,
                include_compacted=True,
                limit=101,
                offset=offset,
                latest=True,
            )
    items = []
    for row in rows[-100:]:
        if (
            row["role"] not in ("assistant", "user")
            or row.get("display_kind") == "hidden"
        ):
            continue
        content = row["content"]
        if isinstance(content, list):
            content = "\n".join(
                p["text"]
                for p in content
                if isinstance(p, dict)
                and p.get("type") in ("text", "input_text", "output_text")
                and isinstance(p.get("text"), str)
            )
        if isinstance(content, str) and content.strip():
            items.append({"role": row["role"], "content": content})
    return {**info, "items": items, "more": len(rows) > 100}
