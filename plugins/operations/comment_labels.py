"""Stable local display numbers for comment references, never a reply identity."""

# Keep the eight-column reference table writable by earlier desktops. SQLite
# serializes allocation with the insert, including when an old writer is active.
SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_comment_labels(
 id TEXT PRIMARY KEY REFERENCES phone_comment_refs(id) ON DELETE CASCADE,
 phone INTEGER NOT NULL, sequence INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS phone_comment_counters(
 topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE, slot TEXT NOT NULL, principal TEXT NOT NULL,
 phones INTEGER NOT NULL, shares INTEGER NOT NULL, PRIMARY KEY(topic,slot,principal));
CREATE INDEX IF NOT EXISTS phone_comment_by_device ON phone_comment_refs(topic,slot,principal,device);

-- One-time adoption of earlier live references in arrival order. Never
-- renumber the surviving references on a later schema upgrade.
WITH original AS (
 SELECT id,topic,slot,principal,rowid AS n,
        min(rowid) OVER (PARTITION BY topic,slot,principal,device) AS first_seen
 FROM phone_comment_refs WHERE NOT EXISTS(SELECT 1 FROM phone_comment_labels)
)
INSERT INTO phone_comment_labels
 SELECT id,dense_rank() OVER (PARTITION BY topic,slot,principal ORDER BY first_seen),
           row_number() OVER (PARTITION BY topic,slot,principal ORDER BY n)
 FROM original;
INSERT OR IGNORE INTO phone_comment_counters
 SELECT topic,slot,principal,max(phone),max(sequence)
 FROM phone_comment_refs JOIN phone_comment_labels USING(id) GROUP BY topic,slot,principal;

CREATE TRIGGER IF NOT EXISTS comment_number AFTER INSERT ON phone_comment_refs BEGIN
 INSERT INTO phone_comment_counters VALUES(NEW.topic,NEW.slot,NEW.principal,1,1)
 ON CONFLICT(topic,slot,principal) DO UPDATE SET shares=shares+1,
     phones=phones+NOT EXISTS(SELECT 1 FROM phone_comment_refs WHERE topic=NEW.topic AND slot=NEW.slot
                              AND principal=NEW.principal AND device=NEW.device AND id!=NEW.id);
 INSERT INTO phone_comment_labels
 SELECT NEW.id,coalesce((SELECT l.phone FROM phone_comment_refs r JOIN phone_comment_labels l USING(id)
                         WHERE r.topic=NEW.topic AND r.slot=NEW.slot AND r.principal=NEW.principal
                         AND r.device=NEW.device LIMIT 1),phones),shares
 FROM phone_comment_counters WHERE topic=NEW.topic AND slot=NEW.slot AND principal=NEW.principal;
END;
CREATE TRIGGER IF NOT EXISTS comment_label_removed AFTER DELETE ON phone_comment_refs BEGIN
 DELETE FROM phone_comment_labels WHERE id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS comment_counter_purge AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
 DELETE FROM phone_comment_counters WHERE topic=NEW.id;
END;
DELETE FROM phone_comment_counters WHERE topic IN (SELECT id FROM topics WHERE archived=3);
"""


def display(row):
    # The original renderer expects a short string called source.
    return {"phone": row["phone"], "sequence": row["sequence"], "source": str(row["phone"])}
