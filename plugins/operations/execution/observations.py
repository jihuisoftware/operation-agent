"""Attach accepted embedded reads to the exact saved source in its topic ledger."""
from dataclasses import dataclass

from ..policy import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_observations(
    source_id TEXT NOT NULL, command_id TEXT NOT NULL, endpoint_id TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('search','read')), received_at TEXT NOT NULL,
    PRIMARY KEY(source_id,command_id));
CREATE TRIGGER IF NOT EXISTS source_observations_delete AFTER DELETE ON objects
    WHEN OLD.kind IN ('source','recycled_source') BEGIN
    DELETE FROM source_observations WHERE source_id=OLD.id; END;
CREATE TRIGGER IF NOT EXISTS source_observations_purge AFTER UPDATE OF kind ON objects
    WHEN OLD.kind IN ('source','recycled_source') AND NEW.kind NOT IN ('source','recycled_source') BEGIN
    DELETE FROM source_observations WHERE source_id=OLD.id; END;
"""


@dataclass(frozen=True)
class Observation:
    command: str
    endpoint: str
    operation: str
    targets: tuple[str, ...]
    received_at: str


def confirmed(store, command, result):
    """The caller has received a successful terminal result from Store.command."""
    from .xhs_read import note_link

    if result.get("state") == "unavailable":
        return None
    with store.connection() as db:
        attempt = db.execute("SELECT endpoint_id FROM read_attempts WHERE command_id=?", (command,)).fetchone()
    if not attempt:
        # A legacy worker has no verifiable endpoint. Never infer one from the payload.
        return None
    if "urls" in result:
        targets = tuple(note_link(url)[0] for url in result["urls"])
        operation = "search"
    else:
        targets = (note_link(result["url"])[0],)
        operation = "read"
    return Observation(command, attempt[0], operation, targets, now_iso())


def attach(db, identity, canonical, *observations):
    # A search can discover several notes. Store neither the signed entries nor
    # any sibling targets in an individual source's history.
    for observation in observations:
        if observation is None:
            continue
        if canonical not in observation.targets:
            raise ValueError("采集记录与保存的原帖不一致")
        db.execute("""INSERT INTO source_observations VALUES (?,?,?,?,?)
                      ON CONFLICT(source_id,command_id) DO NOTHING""",
                   (identity, observation.command, observation.endpoint, observation.operation, observation.received_at))


def summary(db, identity):
    """Window numbers are local to this source, stable in order of first appearance."""
    counts = db.execute(
        """SELECT count(DISTINCT endpoint_id), sum(operation='search'), sum(operation='read')
           FROM source_observations WHERE source_id=?""", (identity,)
    ).fetchone()
    if not counts[0]:
        return None
    recent = db.execute(
        """WITH history AS (
             SELECT rowid AS seq, operation, received_at, min(rowid) OVER (PARTITION BY endpoint_id) AS first_seen
             FROM source_observations WHERE source_id=?)
           SELECT operation, received_at, dense_rank() OVER (ORDER BY first_seen) AS window
           FROM history ORDER BY seq DESC LIMIT 5""", (identity,)
    )
    return {"windows": counts[0], "searches": counts[1], "reads": counts[2], "recent": [dict(row) for row in recent]}
