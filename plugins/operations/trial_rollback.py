"""Project disputes onto visibility and summary fields understood by earlier desktops."""
import json

from .trial_attribution import ELIGIBLE, eligible


def _on_write(verb):
    # A downgraded client can import a second observation of the same post.
    # Only public rows get a restoration marker. An internal row stays internal.
    return f"""
    CREATE TRIGGER IF NOT EXISTS trial_visibility_{verb} AFTER {verb} ON objects
    WHEN NEW.kind='metric'
      AND (json_type(NEW.data,'$.visibility') IS NULL OR json_extract(NEW.data,'$.visibility')='public')
      AND NOT {eligible("NEW")}
    BEGIN
      INSERT INTO trial_visibility VALUES(NEW.id,json_type(NEW.data,'$.visibility') IS NOT NULL)
        ON CONFLICT(metric) DO UPDATE SET explicit=excluded.explicit;
      UPDATE objects SET data=json_set(data,'$.visibility','trial_disputed')
        WHERE id=NEW.id AND kind='metric';
    END;
    """


# A previous backend also writes the hold before releasing the text. Compare
# its effect when present and the literal copy for versions without digests.
_OTHER_HELD = """
    SELECT 1 FROM objects d JOIN objects h ON h.kind='trial_handoff'
    JOIN objects o ON o.id=substr(h.id,length('trial-handoff:')+1) AND o.kind='platform_draft'
    WHERE d.kind='platform_draft' AND d.id=substr(NEW.id,instr(NEW.id,':')+1)
      AND o.id!=d.id AND json_extract(h.data,'$.held')=1
      AND NOT EXISTS (SELECT 1 FROM objects r WHERE r.id='receipt:'||o.id AND r.kind='platform_receipt')
      AND json_extract(d.data,'$.account')='人工发布'
      AND json_extract(d.data,'$.platform')=json_extract(o.data,'$.platform')
      AND (json_extract(NEW.data,'$.effect')=json_extract(h.data,'$.effect') OR (
        trim(json_extract(d.data,'$.title'))=trim(json_extract(o.data,'$.title'))
        AND trim(json_extract(d.data,'$.body'))=trim(json_extract(o.data,'$.body'))))
"""

SCHEMA = f"""
    CREATE TRIGGER IF NOT EXISTS trial_duplicate_handoff BEFORE INSERT ON objects
    WHEN NEW.kind='trial_handoff' AND json_extract(NEW.data,'$.held')=1 AND EXISTS ({_OTHER_HELD})
    BEGIN
      SELECT RAISE(IGNORE);
    END;
    CREATE TRIGGER IF NOT EXISTS trial_duplicate_report BEFORE INSERT ON objects
    WHEN NEW.kind='platform_receipt' AND json_extract(NEW.data,'$.origin')='operator'
      AND NOT EXISTS (SELECT 1 FROM objects WHERE id=NEW.id)
      AND NOT EXISTS (SELECT 1 FROM objects WHERE id='trial-handoff:'||json_extract(NEW.data,'$.content_id')
                      AND kind='trial_handoff' AND json_extract(data,'$.held')=1)
      AND EXISTS ({_OTHER_HELD})
    BEGIN
      SELECT RAISE(ABORT,'同文样稿仍有手机交接待核对，请使用新版核对原交接');
    END;
    CREATE TABLE IF NOT EXISTS trial_visibility(
        metric TEXT PRIMARY KEY REFERENCES objects(id) ON DELETE CASCADE,
        explicit INTEGER NOT NULL CHECK(explicit IN (0,1)));
    CREATE TRIGGER IF NOT EXISTS trial_visibility_delete AFTER DELETE ON objects
    WHEN OLD.kind='metric' BEGIN
      DELETE FROM trial_visibility WHERE metric=OLD.id;
    END;
    CREATE TRIGGER IF NOT EXISTS trial_protect_review BEFORE UPDATE OF data ON objects
    WHEN OLD.kind='platform_receipt' AND json_extract(OLD.data,'$.web_check.isolated')=1
      AND json_extract(NEW.data,'$.web_check.isolated') IS NOT 1
      AND json_type(NEW.data,'$.web_check.disputes') IS NOT 'array'
    BEGIN
      SELECT RAISE(ABORT,'请使用新版核对尚有差异的试运营作品');
    END;
""" + _on_write("INSERT") + _on_write("UPDATE")


def sync(db):
    db.execute(f"""INSERT INTO trial_visibility
               SELECT id,json_type(data,'$.visibility') IS NOT NULL FROM objects
               WHERE kind='metric' AND (json_type(data,'$.visibility') IS NULL OR json_extract(data,'$.visibility')='public')
               AND NOT {ELIGIBLE} ON CONFLICT(metric) DO UPDATE SET explicit=excluded.explicit""")
    db.execute("""UPDATE objects SET data=json_set(data,'$.visibility','trial_disputed')
               WHERE id IN (SELECT metric FROM trial_visibility) AND kind='metric'
               AND (json_type(data,'$.visibility') IS NULL OR json_extract(data,'$.visibility')='public')""")
    db.execute(f"""UPDATE objects SET data=CASE (SELECT explicit FROM trial_visibility WHERE metric=objects.id)
                  WHEN 1 THEN json_set(data,'$.visibility','public') ELSE json_remove(data,'$.visibility') END
               WHERE id IN (SELECT metric FROM trial_visibility) AND kind='metric'
               AND json_extract(data,'$.visibility')='trial_disputed' AND {ELIGIBLE}""")
    db.execute("""DELETE FROM trial_visibility WHERE NOT EXISTS (
               SELECT 1 FROM objects WHERE objects.id=metric AND kind='metric'
               AND json_extract(data,'$.visibility')='trial_disputed')""")


def retire_cache(store, db):
    # Legacy code does not inspect superseded flags or the trial generation.
    # Keep the evidence available to new clients, but no actionable old summary.
    business, topic = store.scope["business_id"], store.scope["id"]
    db.execute("""UPDATE directory.resources SET data=json_set(data,'$.topics',json('[]'))
                  WHERE business_id=? AND kind='strategy' AND EXISTS (
                    SELECT 1 FROM json_each(resources.data,'$.topics') WHERE json_extract(value,'$.topic_id')=?)""",
               (business, topic))
    rows = db.execute("""SELECT id,data,created FROM directory.resources WHERE business_id=? AND kind='weekly'
                      AND json_extract(data,'$.topic_id')=? AND json_extract(data,'$.superseded')=1
                      AND json_type(data,'$.archived_evidence') IS NULL""", (business, topic)).fetchall()
    for key, raw, created in rows:
        db.execute("INSERT INTO directory.resources VALUES (?,'retired_weekly',?,?,?)", (business, key, raw, created))
        row = json.loads(raw)
        row.update(judgment="指标依据已变化，原周判断已停用", next_action="", reconsider_if="",
                   evidence=[], metric_ids=[], archived_evidence=True)
        db.execute("UPDATE directory.resources SET data=? WHERE business_id=? AND kind='weekly' AND id=?",
                   (json.dumps(row, ensure_ascii=False), business, key))
