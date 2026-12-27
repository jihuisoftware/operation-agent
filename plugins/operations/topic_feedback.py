"""Explicit follow-up directions for recent, verified posts in the owning topic."""
import json

from .business_run import active
from .content_release import fingerprint
from .operator_memory import identity
from .outcomes import StageSkipped
from .policy import now_iso
from .publication_status import complete
from .store import encoded
from .writing_drafts import DraftConflict

DIRECTIONS = {"extend": "继续深挖", "reframe": "换个角度", "avoid": "减少同类"}
GUIDANCE = (
    "recent_content 中的 next_topic 是用户对这篇已发布作品的选题反馈。"
    "继续深挖要补充新的事实或具体问题，换个角度要改变场景或读者，减少同类时优先考虑不同主题切口。"
    "适用时在 reason 中说明如何响应。旧作不作为来源，反馈不代表流量或转化效果，不得代替证据或授权。"
)
STALE = "选题反馈已变化或原作不可用，请重新生成选题"


def _account(store, db):
    if not store.workspace or getattr(store, "debug_id", None) or not active(store, db):
        return None
    row = db.execute("""
        SELECT a.identity FROM directory.businesses b
        JOIN directory.accounts a ON a.id=b.account
        JOIN directory.account_logins l ON l.account_id=a.id AND l.platform='xiaohongshu'
        WHERE b.id=? AND a.id=? AND a.identity!='' AND coalesce(a.conflict,'')=''
        AND json_extract(l.record,'$.state')='logged_in'
        AND json_extract(l.record,'$.account_id')=a.identity
        AND coalesce((SELECT json_extract(data,'$.account_id') FROM settings WHERE id=1),'') IN ('',a.identity)
    """, (store.scope["business_id"], store.scope["account"])).fetchone()
    return row[0] if row else None


def _recent(store, db, account):
    # Restrict to the same published history used for topic deduplication. Never
    # turn a partly verified post or a private analysis into a public example.
    seen = set()
    for row in db.execute("""SELECT id,day,created,data,state,result FROM actions
                            WHERE kind='publish' AND state IN ('published','confirmed')
                            ORDER BY created DESC,rowid DESC LIMIT 15"""):
        action = json.loads(row["data"])
        result = json.loads(row["result"])
        content = action.get("content") or {}
        article = content.get("id")
        if not isinstance(article, str) or not article or article in seen:
            continue
        seen.add(article)
        title = content.get("title")
        if (action.get("account_id") != account or action.get("platform", "xiaohongshu") != "xiaohongshu"
                or action.get("debug_id") or content.get("debug_id") or content.get("analysis_context")
                or content.get("visibility", "public") != "public" or result.get("verification_stale")
                or not complete({"state": row["state"], "result": result})
                or not isinstance(title, str) or not title.strip()):
            continue
        scope = store.scope
        key = identity(scope["business_id"], scope["id"], scope["account"], account, row["id"], article,
                       result.get("note_id"), fingerprint(content))
        origin = {"business_id": scope["business_id"], "topic_id": scope["id"], "action_id": row["id"]}
        yield {"key": key, "day": row["day"], "title": title[:200], "article": article, "origin": origin,
               "account": account, "note_id": result.get("note_id"), "created": row["created"]}


def _rows(store, db):
    account = _account(store, db)
    if not account:
        return []
    rows = list(_recent(store, db, account))
    keys = ["topic-feedback:" + row["key"] for row in rows]
    saved = {key: json.loads(data) for key, data in db.execute(
        """SELECT id,data FROM objects WHERE kind='topic_feedback' AND id IN (SELECT value FROM json_each(?))""",
        (encoded(keys),))}
    for key, row in zip(keys, rows):
        signal = saved.get(key, {})
        row.update(direction=signal.get("direction", ""), revision=signal.get("revision", 0))
    return rows


def _view(db, rows):
    from .topic_feedback_metrics import readings
    metrics = readings(db, rows)
    fields = ("key", "title", "day", "direction", "revision", "origin")
    return {"items": [{**{k: row[k] for k in fields}, "metrics": metrics.get(row["key"], [])} for row in rows]}


def catalog(store):
    with store.connection() as db:
        db.execute("BEGIN")
        return _view(db, _rows(store, db))


def change(store, body):
    key, revision, direction = (body.get(k) for k in ("key", "revision", "direction"))
    if (set(body) != {"key", "revision", "direction"} or not isinstance(key, str)
            or type(revision) is not int or not isinstance(direction, str) or (direction and direction not in DIRECTIONS)):
        raise ValueError("请选择有效的选题反馈")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = next((r for r in _rows(store, db) if r["key"] == key), None)
        if not row:
            raise DraftConflict("原作或账号已变化，请刷新发布反馈")
        if row["direction"] != direction:
            if revision != row["revision"]:
                raise DraftConflict("反馈已在其他窗口修改，请刷新后再选择")
            # Retain a revision even on withdrawal so a delayed POST cannot restore it.
            signal = {"revision": revision + 1, "direction": direction}
            db.execute("""INSERT INTO objects VALUES (?,'topic_feedback',?,?) ON CONFLICT(id) DO UPDATE SET
                          data=excluded.data,created=excluded.created WHERE objects.kind='topic_feedback'""",
                       ("topic-feedback:" + key, encoded(signal), now_iso()))
    # Do not hold the workspace write lock while collecting the public readings.
    return catalog(store)


def attach(store, titles, history):
    if not store.workspace or not history:
        return []
    with store.connection() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM objects WHERE kind='topic_feedback' LIMIT 1").fetchone():
            return []
        rows = _rows(store, db)
    by_post = {(r["article"], r["created"]): r for r in rows if r["direction"] in DIRECTIONS}
    references = []
    for title, source in zip(titles, history):
        row = by_post.get((source["id"], source.get("publication_recorded_at")))
        if row and row["title"] == str(title.get("title", ""))[:200]:
            title["next_topic"] = DIRECTIONS[row["direction"]]
            references.append([row["key"], row["revision"]])
    return references


def current(store, db, references):
    if not references:
        return True
    if not isinstance(references, list) or len(references) > 15:
        return False
    active_refs = {r["key"]: r["revision"] for r in _rows(store, db) if r["direction"] in DIRECTIONS}
    return all(isinstance(ref, list) and len(ref) == 2 and isinstance(ref[0], str)
               and type(ref[1]) is int and active_refs.get(ref[0]) == ref[1] for ref in references)


def check(store, db, references):
    if not current(store, db, references):
        raise StageSkipped(STALE)
