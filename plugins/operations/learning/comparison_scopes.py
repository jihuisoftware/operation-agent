"""Keep one daily observation per topic and comparable series across plugin versions."""

import json


# Old clients use the ranked statement and import IDs as their observation key.
# Keep only the scope alongside a removed decision, never its text, samples or scores.
def _series(item):
    fields = ("day", "platform", "account_id", "name", "definition")
    parts = [f"json_extract({item},'$.{k}')" for k in fields]
    parts.extend([f"coalesce(json_extract({item},'$.unit'),'')", f"json_extract({item},'$.window_hours')"])
    return "json_array(" + ",".join(parts) + ")"


def _first(data):
    return f"json_extract({data},'$.evidence[0]')"


def _comparison(data):
    first = _first(data)
    return f"""json_extract({data},'$.category')='内容实验'
        AND json_extract({data},'$.topic_id') IS NOT NULL
        AND json_array_length({data},'$.evidence')>=2
        AND json_type({data},'$.evidence[0]')='object'
        AND json_type({first},'$.window_hours')='integer'
        AND json_extract({first},'$.window_hours')>0
        AND NOT EXISTS (SELECT 1 FROM json_each({_series(first)}) WHERE value IS NULL OR (key<>5 AND value=''))
        AND NOT EXISTS (
            SELECT 1 FROM json_each({data},'$.evidence') e
            WHERE CASE WHEN e.type='object' THEN {_series("e.value")}<>{_series(first)}
                       OR json_extract(e.value,'$.content_id') IS NULL ELSE 1 END
        )"""


def _register(action):
    return f"""
    CREATE TRIGGER IF NOT EXISTS register_daily_{action} AFTER {action} ON resources
    WHEN NEW.kind='experience' AND {_comparison("NEW.data")}
    BEGIN
        INSERT INTO daily_comparison_scopes VALUES (
            NEW.business_id, NEW.id, json_extract(NEW.data,'$.topic_id'), {_series(_first("NEW.data"))}
        ) ON CONFLICT DO NOTHING;
    END;
    """


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS daily_comparison_scopes(
    business TEXT NOT NULL, experience TEXT NOT NULL, topic TEXT NOT NULL, series TEXT NOT NULL,
    PRIMARY KEY(business,experience)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS daily_comparison_lookup ON daily_comparison_scopes(business,topic,series);
INSERT OR IGNORE INTO daily_comparison_scopes
    SELECT r.business_id,r.id,json_extract(r.data,'$.topic_id'),{_series(_first("r.data"))}
    FROM resources r WHERE r.kind IN ('experience','recycled_experience') AND {_comparison("r.data")};
INSERT OR IGNORE INTO daily_comparison_scopes
    SELECT r.business_id,r.id,t.id,'' FROM resources r JOIN topics t
    ON t.business_id=r.business_id AND t.id=json_extract(r.data,'$.topic_id')
    WHERE r.kind='experience' AND json_extract(r.data,'$.status')='removed' AND t.archived<>3;
CREATE TRIGGER IF NOT EXISTS reject_repeat_daily_comparison BEFORE INSERT ON resources
WHEN NEW.kind='experience' AND json_extract(NEW.data,'$.revision')=1
    AND json_extract(NEW.data,'$.status')='observing' AND {_comparison("NEW.data")}
    -- A restore imports historical decisions before installing the topic.
    AND EXISTS (SELECT 1 FROM topics WHERE business_id=NEW.business_id AND id=json_extract(NEW.data,'$.topic_id'))
    AND EXISTS (SELECT 1 FROM daily_comparison_scopes
                WHERE business=NEW.business_id AND topic=json_extract(NEW.data,'$.topic_id')
                  AND series={_series(_first("NEW.data"))} AND experience<>NEW.id)
BEGIN
    SELECT RAISE(IGNORE);
END;
{_register("INSERT")}
{_register("UPDATE")}
CREATE TRIGGER IF NOT EXISTS import_removed_comparison AFTER INSERT ON resources
WHEN NEW.kind='experience' AND json_extract(NEW.data,'$.status')='removed'
     AND json_type(NEW.data,'$.topic_id')='text'
BEGIN
    INSERT INTO daily_comparison_scopes VALUES(
        NEW.business_id,NEW.id,json_extract(NEW.data,'$.topic_id'),''
    ) ON CONFLICT DO NOTHING;
END;
CREATE TRIGGER IF NOT EXISTS forget_comparison_owner AFTER DELETE ON resources
WHEN OLD.kind IN ('experience','recycled_experience')
BEGIN
    DELETE FROM daily_comparison_scopes WHERE business=OLD.business_id AND experience=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS purge_topic_comparisons AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3
BEGIN
    DELETE FROM daily_comparison_scopes WHERE business=NEW.business_id AND topic=NEW.id;
END;
"""


_PENDING = "FROM directory.daily_comparison_scopes WHERE business=? AND topic=? AND series=''"


def pending(db, scope):
    return db.execute("SELECT 1 " + _PENDING + " LIMIT 1", (scope["business_id"], scope["id"])).fetchone()


def recover_removals(db, scope):
    """Recover only scopes backed by the exact historical decision ID and original ledger."""
    from . import daily_comparisons as daily

    owner = (scope["business_id"], scope["id"])
    removed = {r[0] for r in db.execute("SELECT experience " + _PENDING, owner)}
    if not removed:
        return
    for (raw,) in db.execute("SELECT data FROM objects WHERE kind='review'"):
        report = json.loads(raw)
        day = report.get("day")
        if not day:
            continue
        for item in daily.report_items(report):
            key = daily._original_basis(db, item, day)
            if not key:
                continue
            matched = removed.intersection((daily._legacy_key(item), daily._identity(scope, day, key)))
            for identity in matched:
                db.execute(
                    """UPDATE directory.daily_comparison_scopes SET series=json_array(?,?,?,?,?,?,?)
                       WHERE business=? AND topic=? AND experience=? AND series=''""",
                    (day, *key, *owner, identity),
                )
                removed.remove(identity)
        if not removed:
            return
    # Never guess a topic day or metric basis from the text of a deleted choice.
    db.execute("DELETE " + _PENDING, owner)
