"""Explicit follow-up directions for recent, verified posts in the owning topic."""
import json

from . import site_topic_feedback
from .outcomes import StageSkipped
from .policy import now_iso
from .publication_subject import recent
from .store import encoded
from .writing_drafts import DraftConflict

DIRECTIONS = {"extend": "继续深挖", "reframe": "换个角度", "avoid": "减少同类"}
GUIDANCE = (
    "recent_content 中的 next_topic 是用户对这篇已发布作品的选题反馈。"
    "继续深挖要补充新的事实或具体问题，换个角度要改变场景或读者，减少同类时优先考虑不同主题切口。"
    "适用时在 reason 中说明如何响应。旧作不作为来源，反馈不代表流量或转化效果，不得代替证据或授权。"
)
STALE = "选题反馈已变化或原作不可用，请重新生成选题"


def _directions(db, rows):
    keys = ["topic-feedback:" + row["key"] for row in rows]
    saved = {key: json.loads(data) for key, data in db.execute(
        """SELECT id,data FROM objects WHERE kind='topic_feedback' AND id IN (SELECT value FROM json_each(?))""",
        (encoded(keys),))}
    for key, row in zip(keys, rows):
        signal = saved.get(key, {})
        row.update(direction=signal.get("direction", ""), revision=signal.get("revision", 0))


def writing_feedback(store, db):
    rows = recent(store, db)
    _directions(db, rows)
    return {(row["article"], row["content_revision"]): row for row in rows}


def _rows(store, db, *, display=False):
    sites = site_topic_feedback.recent(store, db)
    rows = recent(store, db) + sites[:15]
    _directions(db, rows)
    site_topic_feedback.enrich(db, sites, display=display)
    return rows


def _view(db, rows):
    from .topic_feedback_metrics import readings
    metrics = readings(db, [r for r in rows if "site_name" not in r])
    fields = ("key", "title", "day", "direction", "revision", "origin", "site_name", "comparison", "reference")
    return {"items": [{**{k: row[k] for k in fields if k in row},
                       "metrics": row.get("metrics", metrics.get(row["key"], []))} for row in rows]}


def catalog(store):
    with store.connection() as db:
        db.execute("BEGIN")
        return _view(db, _rows(store, db, display=True))


def change(store, body):
    key, revision, direction = (body.get(k) for k in ("key", "revision", "direction"))
    if (set(body) != {"key", "revision", "direction"} or not isinstance(key, str)
            or type(revision) is not int or not isinstance(direction, str)
            or (direction and direction not in DIRECTIONS and direction not in site_topic_feedback.AUTO)):
        raise ValueError("请选择有效的选题反馈")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = next((r for r in _rows(store, db) if r["key"] == key), None)
        if not row:
            raise DraftConflict("原作或账号已变化，请刷新发布反馈")
        if direction in site_topic_feedback.AUTO and "site_name" not in row:
            raise ValueError("只能在已核实的跨站作品上选择自动对比")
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
    if not store.workspace:
        return [], []
    with store.connection() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM objects WHERE kind='topic_feedback' LIMIT 1").fetchone():
            return [], []
        rows = _rows(store, db)
    by_post = {(r["article"], r["created"]): r for r in rows
               if "site_name" not in r and r["direction"] in DIRECTIONS}
    references = []
    for title, source in zip(titles, history):
        row = by_post.get((source["id"], source.get("publication_recorded_at")))
        if row and row["title"] == str(title.get("title", ""))[:200]:
            title["next_topic"] = DIRECTIONS[row["direction"]]
            references.append([row["key"], row["revision"]])
    notes = []
    for row in rows:
        if "site_name" not in row:
            continue
        direction = row.get("comparison", {}).get("direction", row["direction"])
        if direction not in DIRECTIONS:
            continue
        platform = "自定义网站" if row["origin"]["site"].startswith("manual-") else row["site_name"]
        notes.append({"title": row["title"], "platform": platform, "next_topic": DIRECTIONS[direction]})
        references.append([row.get("reference", row["key"]), row["revision"]])
    return references, notes


def current(store, db, references):
    if not references:
        return True
    if not isinstance(references, list) or len(references) > 30:
        return False
    active_refs = {r.get("reference", r["key"]): r["revision"] for r in _rows(store, db)
                   if r["direction"] in DIRECTIONS or r.get("reference")}
    return all(isinstance(ref, list) and len(ref) == 2 and isinstance(ref[0], str)
               and type(ref[1]) is int and active_refs.get(ref[0]) == ref[1] for ref in references)


def check(store, db, references):
    if not current(store, db, references):
        raise StageSkipped(STALE)
