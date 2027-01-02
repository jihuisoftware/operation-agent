"""Cheap invalidation for the open plan. Each counter changes in the recording transaction."""

from contextlib import closing
import json
import sqlite3

from ..policy import local_day


def counters(tables):
    schema = """CREATE TABLE IF NOT EXISTS plan_revision(
        id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL);
        INSERT OR IGNORE INTO plan_revision VALUES(1,0);"""
    for table, kinds in tables.items():
        for verb in ("INSERT", "UPDATE", "DELETE"):
            row = "OLD" if verb == "DELETE" else "NEW"
            when = f"WHEN {row}.kind IN {kinds}" if kinds else ""
            schema += f"""
            CREATE TRIGGER IF NOT EXISTS plan_{table}_{verb} AFTER {verb} ON {table}
            {when} BEGIN UPDATE plan_revision SET version=version+1 WHERE id=1; END;
            """
    return schema


TOPIC = counters(
    {
        "operator_tasks": None,
        "operator_targets": None,
        "runs": None,
        "actions": None,
        "settings": None,
        "events": (
            "operator_plan_change",
            "operator_evidence",
            "content_reused",
        ),
        "objects": (
            "report",
            "content",
            "content_release",
            "platform_draft",
            "platform_receipt",
            "business_stop",
        ),
    }
)
# Existing installations already have the plan_objects_* triggers. Give
# measurement changes their own names so older writers invalidate a live plan too.
for verb, source in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
    TOPIC += f"""
        CREATE TRIGGER IF NOT EXISTS plan_metric_{verb} AFTER {verb} ON objects
        WHEN {source}.kind='metric' BEGIN UPDATE plan_revision SET version=version+1 WHERE id=1; END;
    """

DIRECTORY = counters(
    {
        "resources": (
            "experience",
            "candidate",
            "gap",
            "strategy",
            "plan_card",
            "weekly",
            "operator_setting",
        ),
        "businesses": None,
        "topics": None,
    }
)


def stamp(directory, business):
    from . import limits
    from ..business_run import current
    from ..learning.account_scope import confirmed
    from ..operator_memory import identity
    from ..session_authority import revision

    with directory.connection() as db:
        db.execute("BEGIN")
        version = db.execute("SELECT version FROM plan_revision").fetchone()[0]
        inputs = [business, current(directory, db), version, limits.stamp(db, business)]
        # A repeated check leaves the displayed decision usable. Switching
        # away and back must refresh its version even when the name matches.
        inputs.append([(site, author, revision(db, "scheduled_login", slot + ":" + site, ""))
                       for site, (slot, author) in sorted(confirmed(db, business).items())])
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='inbound_messages'"
        ).fetchone():
            inputs.append(
                [
                    tuple(row)
                    for row in db.execute(
                        """SELECT m.id,m.revision,m.status,m.topic FROM inbound_messages m
                JOIN topics t ON t.id=m.topic WHERE t.business_id=? AND t.archived<2 AND m.kind IN ('reply','zhihu:reply')
                AND m.status IN ('needs_answer','follow_up','working','phone_assigned','phone_returned') ORDER BY m.id""",
                        (business,),
                    )
                ]
            )
        files = db.execute(
            "SELECT id,file FROM topics WHERE business_id=? AND archived<2 ORDER BY id", (business,)
        ).fetchall()
    for key, filename in files:
        path = directory.root / filename
        if not path.is_file():
            return ""
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as topic:
            topic.execute("BEGIN")
            if not topic.execute(
                "SELECT 1 FROM sqlite_master WHERE name='plan_revision'"
            ).fetchone():
                return ""
            row = topic.execute("SELECT version FROM plan_revision").fetchone()
            policy = json.loads(
                topic.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]
            )
            inputs.append((key, row[0], local_day(policy)))
    return identity(*inputs)
