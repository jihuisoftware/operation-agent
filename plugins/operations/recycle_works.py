"""Reversible work removal. Immutable delivery evidence stays in actions."""

import json
from . import writing_drafts
from .assistant_scope import fingerprint
from .publication_status import UNVERIFIED_PUBLICATION_SQL, PLATFORM_PUBLISHED_SQL
from .revision_lineage import require_current

BUSY = f"""(state='executing' OR (kind='publish' AND {UNVERIFIED_PUBLICATION_SQL})
OR (kind!='publish' AND state IN ('unknown','submitted')))"""


def guard(db, content=None):
    where = (
        ""
        if content is None
        else " AND kind='publish' AND json_extract(data,'$.content.id')=?"
    )
    params = () if content is None else (content,)
    if db.execute(
        "SELECT 1 FROM actions WHERE " + BUSY + where + " LIMIT 1", params
    ).fetchone():
        raise ValueError("存在正在执行或结果不明的动作，请先等待完成并核对发布记录")
    from .publication_attempts import unsubmitted

    for failed in db.execute(
        "SELECT * FROM actions WHERE kind='publish' AND state='failed'" + where, params
    ):
        if not unsubmitted(db, dict(failed)):
            raise ValueError("无法确定发布失败前是否已提交，请先核对平台结果")
    query = "SELECT 1 FROM commands WHERE state IN ('running','unknown')"
    if content is None:
        query += " AND (action_id IS NOT NULL OR kind='message_review')"
    else:
        query += " AND action_id IN (SELECT id FROM actions WHERE 1=1" + where + ")"
    if db.execute(query + " LIMIT 1", params).fetchone():
        raise ValueError("网页操作尚未结束，请先核对执行结果")


def collect(db, item, entries, counts):
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not item["id"]
    ):
        raise ValueError("请选择要删除的作品")
    identity = item["id"]
    if item.get("kind") == "draft":
        draft = writing_drafts.read(db, identity)
        if draft.get("archived") or draft["revision"] != item.get("revision"):
            raise ValueError("草稿已变化，请刷新")
        entries[writing_drafts.key(identity)] = (
            "writing_draft",
            draft["title"],
            draft["revision"],
        )
        return
    if item.get("kind") != "content":
        raise ValueError("未知作品类型")
    row = db.execute(
        "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
    ).fetchone()
    if not row:
        raise ValueError("作品已移除，请刷新")
    require_current(db, identity)
    guard(db, identity)
    data = json.loads(row[0])
    release = db.execute(
        "SELECT data FROM objects WHERE kind='content_release' AND id=?",
        ("content-release:" + identity,),
    ).fetchone()
    states = [
        tuple(r)
        for r in db.execute(
            f"""SELECT id,state,{PLATFORM_PUBLISHED_SQL} IS TRUE FROM actions
        WHERE kind='publish' AND json_extract(data,'$.content.id')=? ORDER BY id""",
            (identity,),
        )
    ]
    counts["published"] += int(any(r[2] for r in states))
    counts["scheduled"] += int(
        bool(
            release
            and json.loads(release[0]).get("state") in ("scheduled", "waiting_slot")
        )
        or any(r[1] == "queued" for r in states)
    )
    entries[identity] = (
        "content",
        data.get("title"),
        fingerprint([row[0], release and release[0], states]),
    )
    for linked in db.execute(
        f"""SELECT id,data FROM objects WHERE kind='writing_draft'
        AND json_extract(data,'$.archived')=0 AND {writing_drafts.ARTICLE_ID}=?""",
        (identity,),
    ):
        draft = json.loads(linked[1])
        entries[linked[0]] = ("writing_draft", draft["title"], draft["revision"])


def inspect(db, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError("一次请选择 1 到 100 件作品")
    entries = {}
    counts = {"scheduled": 0, "published": 0}
    for item in items:
        collect(db, item, entries, counts)
    counts["works"] = len(items)
    name = next(iter(entries.values()))[1] or "未命名作品"
    if len(items) > 1:
        name += f" 等 {len(items)} 件作品"
    return {"name": name, "counts": counts, "entries": entries}


def unschedule(db, identity, topic):
    db.execute(
        """UPDATE objects SET data=json_set(data,'$.state','cancelled',
        '$.revision',coalesce(json_extract(data,'$.revision'),0)+1,'$.detail','作品已移除，恢复后需重新审核')
        WHERE kind='content_release' AND id=?""",
        ("content-release:" + identity,),
    )
    for row in db.execute(
        """SELECT id FROM actions WHERE kind='publish' AND state='queued'
            AND json_extract(data,'$.content.id')=?""",
        (identity,),
    ).fetchall():
        db.execute(
            "UPDATE commands SET state='cancelled' WHERE action_id=? AND state='queued'",
            (row[0],),
        )
        db.execute("UPDATE actions SET state='cancelled' WHERE id=?", (row[0],))
        db.execute(
            "UPDATE directory.account_actions SET state='cancelled' WHERE action_id=? AND topic_id=?",
            (row[0], topic),
        )


def remove(db, info, topic):
    for key, (kind, _, _) in info["entries"].items():
        if kind == "content":
            unschedule(db, key, topic)
        db.execute(
            "UPDATE objects SET kind=? WHERE id=? AND kind=?",
            ("recycled_" + kind, key, kind),
        )


def finish(db, info, restore):
    for key, (kind, _, _) in info["entries"].items():
        row = db.execute(
            "SELECT data FROM child.objects WHERE id=? AND kind=?",
            (key, "recycled_" + kind),
        ).fetchone()
        if not row:
            raise ValueError("作品已变化，请刷新回收站")
        data = json.loads(row[0])
        if restore:
            if kind == "content":
                data.pop("automatic_review", None)
                data["require_operator_release"] = True
            else:
                data["revision"] += 1
            db.execute(
                "UPDATE child.objects SET kind=?,data=? WHERE id=?",
                (kind, json.dumps(data, ensure_ascii=False), key),
            )
        elif kind == "content":
            # Keep lineage so removal of a revision never makes its parent publishable.
            lineage = {
                k: data[k] for k in ("parent_content_id", "revision_index") if k in data
            }
            db.execute(
                "UPDATE child.objects SET kind='removed_content',data=? WHERE id=?",
                (json.dumps(lineage), key),
            )
            db.execute(
                "DELETE FROM child.objects WHERE kind='content_release' AND id=?",
                ("content-release:" + key,),
            )
            db.execute(
                "DELETE FROM child.objects WHERE kind='content_edit_history' AND json_extract(data,'$.content_id')=?",
                (key,),
            )
        else:
            db.execute("DELETE FROM child.objects WHERE id=?", (key,))
