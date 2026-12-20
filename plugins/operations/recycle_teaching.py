"""Topic lifecycle for foreground lessons and user-shared phone observations."""
import json


def _erase(condition):
    # Purge keeps the topic row for publication history, so ON DELETE cascades
    # on topics never fire. Leave only the card facts needed across terminals.
    return f"""
    DELETE FROM phone_article_refs WHERE topic {condition};
    DELETE FROM approved_web_articles WHERE topic {condition};
    DELETE FROM search_lesson_versions WHERE topic {condition};
    DELETE FROM search_lessons WHERE topic {condition};
    DELETE FROM phone_lessons WHERE topic {condition};
    DELETE FROM phone_comment_refs WHERE topic {condition};
    DELETE FROM phone_metric_shares WHERE topic {condition};
    UPDATE lesson_board SET topic='',account='',site='',device='' WHERE topic {condition};
    """


# A directory opened with a previous build may also complete a pending purge.
# Install the trigger with the schema and sweep previously purged topics once.
SCHEMA = """
CREATE TRIGGER IF NOT EXISTS topic_review_changed AFTER UPDATE OF archived ON topics
WHEN OLD.archived IS NOT NEW.archived BEGIN
    INSERT INTO agent_revisions VALUES ('topic_review',NEW.id,1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS erase_purged_teaching AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
""" + _erase("=NEW.id") + "END;\n" + _erase("IN (SELECT id FROM topics WHERE archived=3)")


def impact(db, topics):
    # Count pending cards independently. A removed association cannot release
    # another device's card, and a missing receipt never proves no save occurred.
    ids = json.dumps([topic["id"] for topic in topics])
    row = db.execute("""
        WITH affected AS (SELECT value AS id FROM json_each(?))
        SELECT
          (SELECT count(*) FROM search_lessons WHERE topic IN affected AND json_type(data,'$.rule')='object'),
          (SELECT count(*) FROM phone_lessons WHERE topic IN affected AND json_extract(data,'$.stage') IS NOT NULL),
          (SELECT count(*) FROM phone_lessons WHERE topic IN affected AND json_extract(data,'$.stage')='pending') +
          (SELECT count(*) FROM lesson_board WHERE topic IN affected AND surface='phone' AND saved IS NULL),
          (SELECT count(*) FROM phone_article_refs WHERE topic IN affected AND withdrawn=0) +
          (SELECT count(*) FROM phone_comment_refs WHERE topic IN affected) +
          (SELECT count(*) FROM phone_metric_shares WHERE topic IN affected AND counts IS NOT NULL)
        """, (ids,)).fetchone()
    return dict(web_lessons=row[0], phone_lessons=row[1], pending_phone=row[2], phone_shares=row[3])
