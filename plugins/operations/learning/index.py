"""Profile-local inverted index for Chinese bigrams and Latin words. No remote embedding service."""

from contextlib import nullcontext
from itertools import islice
import json

from . import account_scope
from .comparison_scopes import SCHEMA as COMPARISON_SCOPES

SCHEMA = """
CREATE TABLE IF NOT EXISTS experience_terms(
 business TEXT NOT NULL, term TEXT NOT NULL, experience TEXT NOT NULL,
 PRIMARY KEY(business,term,experience)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS terms_by_item ON experience_terms(business,experience);
CREATE TABLE IF NOT EXISTS experience_changes(
 business TEXT NOT NULL,experience TEXT NOT NULL,PRIMARY KEY(business,experience));
CREATE TRIGGER IF NOT EXISTS experience_insert AFTER INSERT ON resources WHEN NEW.kind='experience'
 BEGIN INSERT INTO experience_changes VALUES(NEW.business_id,NEW.id) ON CONFLICT DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS experience_update AFTER UPDATE OF data ON resources WHEN NEW.kind='experience'
 BEGIN DELETE FROM experience_terms WHERE business=NEW.business_id AND experience=NEW.id;
 INSERT INTO experience_changes VALUES(NEW.business_id,NEW.id) ON CONFLICT DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS experience_delete AFTER DELETE ON resources WHEN OLD.kind='experience'
 BEGIN DELETE FROM experience_terms WHERE business=OLD.business_id AND experience=OLD.id;
 DELETE FROM experience_changes WHERE business=OLD.business_id AND experience=OLD.id; END;
INSERT OR IGNORE INTO experience_changes SELECT business_id,id FROM resources WHERE kind='experience';
CREATE INDEX IF NOT EXISTS experience_revisions ON resources(business_id,json_extract(data,'$.id'),json_extract(data,'$.revision') DESC) WHERE kind='experience_version';
CREATE INDEX IF NOT EXISTS resources_by_date ON resources(business_id,kind,created DESC);
""" + COMPARISON_SCOPES


def _terms(row):
    from ..operator_memory import terms

    if row.get("question") or row.get("unverified_metric") or row["status"] in ("expired", "removed"):
        return set()
    words = terms(row["statement"])
    if row["category"] == "长期偏好":
        words.add("#preference")
    if row["category"] == "视觉风格":
        words.add("#visual")
    if row.get("trial_task_id"):
        words.add("#trial:" + row["trial_task_id"])
    return words


def _changes(db, business):
    return db.execute(
        """SELECT id,data FROM resources JOIN experience_changes
          ON business=business_id AND experience=id WHERE business_id=? AND kind='experience'""",
        (business,),
    )


def reindex(db, business):
    if not db.execute(
        "SELECT 1 FROM experience_changes WHERE business=? LIMIT 1", (business,)
    ).fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    for key, data in _changes(db, business):
        db.execute(
            "DELETE FROM experience_terms WHERE business=? AND experience=?",
            (business, key),
        )
        db.executemany(
            "INSERT OR IGNORE INTO experience_terms VALUES(?,?,?)",
            [(business, w, key) for w in _terms(json.loads(data))],
        )
    db.execute("DELETE FROM experience_changes WHERE business=?", (business,))
    db.commit()


def candidates(store, day, query, platform, words, *, db=None, review="", manual=False):
    business = store.scope["business_id"]
    task = getattr(store, "plan_task_id", None) or ""
    search = [*sorted(words)[:900], "#preference", "#trial:" + task]
    if "封面" in query:
        search.append("#visual")
    with store.workspace.connection() if db is None else nullcontext(db) as connection:
        pending = {}
        if db is None:
            reindex(connection, business)
        else:
            # A caller checking evidence in its own transaction cannot rebuild
            # the index on another writer or commit this transaction early.
            for key, data in _changes(connection, business):
                score = len(_terms(json.loads(data)).intersection(search))
                if score:
                    pending[key] = score
        rows = connection.execute(
            """WITH hits AS (
           SELECT experience, count(*) AS score FROM experience_terms
           WHERE business=? AND term IN (SELECT value FROM json_each(?))
             AND experience NOT IN (SELECT experience FROM experience_changes WHERE business=?)
           GROUP BY experience
           UNION ALL SELECT key,value FROM json_each(?)
           UNION ALL SELECT ?,0 WHERE ?!=''),
           ranked AS (SELECT experience,max(score) AS score FROM hits GROUP BY experience)
           SELECT data FROM ranked JOIN resources ON business_id=? AND kind='experience' AND id=experience
           WHERE coalesce(json_extract(data,'$.unverified_metric'),0)=0
           AND (json_extract(data,'$.status')='adopted' OR
                  (json_extract(data,'$.trial_day')=? AND json_extract(data,'$.trial_task_id')=?))
           AND (coalesce(json_extract(data,'$.topic_only'),0)=0 OR json_extract(data,'$.topic_id')=?)
           AND coalesce(json_extract(data,'$.platform'),'') IN ('',?)
           AND coalesce(nullif(json_extract(data,'$.valid_until'),''),?)>=?
           ORDER BY (json_extract(data,'$.trial_task_id')=?) DESC,(id=?) DESC,
                    (json_extract(data,'$.category')='长期偏好') DESC,score DESC,created DESC,id""",
            (
                business,
                json.dumps(search),
                business,
                json.dumps(pending),
                review,
                review,
                business,
                day,
                task,
                store.scope["id"],
                platform,
                day,
                day,
                task,
                review,
            ),
        )
        account = "" if manual else account_scope.current(connection, store.scope, platform)
        eligible = (item for raw, in rows if account_scope.matches(item := json.loads(raw), account))
        return list(islice(eligible, 48))
