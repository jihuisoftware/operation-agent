"""Retain the addresses an operator actually checked, without storing URLs or article text."""
from . import web_draft_checks as checks

# Older plugins also use INSERT OR REPLACE on the one-row summary. The projection
# must continue to capture their observations during an application rollback.
SCHEMA = """
CREATE TABLE IF NOT EXISTS web_draft_evidence(
    id INTEGER PRIMARY KEY, effect TEXT NOT NULL REFERENCES web_draft_transfers(effect) ON DELETE CASCADE,
    topic TEXT NOT NULL, address TEXT NOT NULL, number INTEGER NOT NULL, state TEXT NOT NULL,
    observed TEXT NOT NULL, seen TEXT NOT NULL, variation TEXT, reviewed TEXT, revision INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS draft_evidence_address ON web_draft_evidence(address,effect,id DESC);
CREATE INDEX IF NOT EXISTS draft_evidence_number ON web_draft_evidence(effect,number);
CREATE INDEX IF NOT EXISTS draft_evidence_unresolved ON web_draft_evidence(topic,effect,observed)
    WHERE reviewed IS NULL AND state!='matched';

INSERT INTO web_draft_evidence(effect,topic,address,number,state,observed,seen)
SELECT c.effect,t.topic,c.address,1,c.state,c.observed,c.observed FROM web_draft_checks c
JOIN web_draft_origins o ON o.effect=c.effect
JOIN web_draft_transfers t ON t.effect=c.effect
WHERE NOT EXISTS(SELECT 1 FROM web_draft_evidence e WHERE e.effect=c.effect);

CREATE TRIGGER IF NOT EXISTS draft_evidence_capture AFTER INSERT ON web_draft_checks
WHEN EXISTS (SELECT 1 FROM web_draft_origins WHERE effect=NEW.effect)
BEGIN
    INSERT INTO web_draft_evidence(effect,topic,address,number,state,observed,seen)
    SELECT NEW.effect, (SELECT topic FROM web_draft_transfers WHERE effect=NEW.effect), NEW.address, coalesce(
        (SELECT number FROM web_draft_evidence WHERE address=NEW.address AND effect=NEW.effect LIMIT 1),
        (SELECT max(number)+1 FROM web_draft_evidence WHERE effect=NEW.effect), 1),
        NEW.state, NEW.observed, NEW.observed
    WHERE NOT coalesce((SELECT state=NEW.state OR (state='matched' AND NEW.state='multiple')
            FROM web_draft_evidence WHERE address=NEW.address AND effect=NEW.effect ORDER BY id DESC LIMIT 1),0);
    UPDATE web_draft_evidence SET seen=NEW.observed WHERE id=(
        SELECT id FROM web_draft_evidence WHERE address=NEW.address AND effect=NEW.effect ORDER BY id DESC LIMIT 1);
END;
CREATE TRIGGER IF NOT EXISTS purge_draft_evidence AFTER DELETE ON web_draft_origins
BEGIN
    DELETE FROM web_draft_evidence WHERE effect=OLD.effect;
END;
"""

ANCHORED = "state IN ('matched','changed','multiple')"


def original(db, owner, address):
    rows = db.execute(f"""SELECT DISTINCT e.effect FROM directory.web_draft_evidence e
        JOIN directory.web_draft_origins o ON o.effect=e.effect WHERE e.address=? AND o.owner=?
        AND e.{ANCHORED} LIMIT 2""", (address, owner)).fetchall()
    if len(rows) > 1:
        raise ValueError(checks.STALE)
    return rows[0][0] if rows else None


def _changed(db, effect, address, words, observed):
    # A second edit on the same page may still have state "changed". Create a
    # separate event before the legacy projection refreshes its last-seen time.
    mark = checks._hash([address, words])
    db.execute("""INSERT INTO directory.web_draft_evidence(effect,topic,address,number,state,observed,seen,variation)
        SELECT effect,topic,address,number,'changed',?,?,? FROM directory.web_draft_evidence
        WHERE id=(SELECT id FROM directory.web_draft_evidence WHERE address=? AND effect=? ORDER BY id DESC LIMIT 1)
          AND state='changed' AND variation IS NOT NULL AND variation!=?""",
        (observed, observed, mark, address, effect, mark))
    return mark


def save(db, row, effect, address, words, state, observed):
    if state == "matched" and db.execute(f"""SELECT 1 FROM directory.web_draft_evidence
            WHERE effect=? AND (address!=? OR state='multiple') AND {ANCHORED} LIMIT 1""", (effect, address)).fetchone():
        state = "multiple"

    # A reprint with a different byline must not replace a previously linked page.
    if row["address"] and row["address"] != address and state not in ("matched", "multiple"):
        if not db.execute(f"""SELECT 1 FROM directory.web_draft_evidence
                WHERE effect=? AND address=? AND {ANCHORED} LIMIT 1""", (effect, address)).fetchone():
            return state
    if state == "changed":
        mark = _changed(db, effect, address, words, observed)
    db.execute("INSERT OR REPLACE INTO directory.web_draft_checks VALUES (?,?,?,?)",
               (effect, address, state, observed))
    if state == "changed":
        db.execute("""UPDATE directory.web_draft_evidence SET variation=? WHERE id=(
            SELECT id FROM directory.web_draft_evidence WHERE address=? AND effect=? ORDER BY id DESC LIMIT 1)""",
            (mark, address, effect))
    return state
