"""Keep editorial decisions tied to their original inputs and actual dispatch slots."""

import json
from collections import defaultdict

from .policy import now_iso

EDITORIAL = ("organize", "analytics", "industry", "topics", "content")
ADJUSTABLE = (*EDITORIAL, "browse")
ORDER = {"first": 0, "normal": 1, "later": 2}
DEPENDENCIES = {
    "analytics": {"organize"},
    "industry": {"analytics", "organize"},
    "topics": {"organize"},
    "content": {"organize", "topics"},
    "trial": {"organize", "topics", "content"},
}


def history(db, day):
    changes = defaultdict(list)
    rows = db.execute(
        "SELECT at,data FROM events WHERE kind='operator_plan_change' "
        "AND json_extract(data,'$.day')=? ORDER BY id DESC",
        (day,),
    )
    for at, raw in rows:
        change = json.loads(raw)
        changes[change["task_id"]].append({"at": at, **change})
    return changes


def effective_change(changes):
    reverted = {item["reverted_revision"] for item in changes if item.get("action") == "undo"}
    return next((item for item in changes
                 if item["actor"] == "agent" and item.get("revision") not in reverted), {})


def details(changes):
    automatic = effective_change(changes)
    return {
        "priority": automatic.get("priority", "normal"),
        "decision_revision": automatic.get("revision"),
        "proposed_skip": bool(changes and changes[0].get("mode") == "skip"),
        "question": automatic.get("question", ""),
        "basis": automatic.get("basis", []),
        "changes": changes,
    }


def update_slot(db, epoch, day, stage, slot):
    """New source and asset signatures must not silently bypass a pending review."""
    if stage not in EDITORIAL or not slot.startswith("daily:"):
        return
    pending = db.execute(
        """SELECT id,slot FROM operator_tasks t WHERE epoch=? AND day=? AND stage=?
           AND slot LIKE 'daily:%' AND state IN ('ready','review','skipped','manual','handled')
           AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.day=t.day AND r.stage=t.stage AND r.slot=t.slot)
           ORDER BY (slot=?) DESC, revision DESC, rowid DESC""",
        (epoch, day, stage, slot),
    ).fetchall()
    if not pending:
        return
    selected = pending[0]
    if selected["slot"] != slot:
        # Already executed slots can reappear when someone reverts a source selection.
        if db.execute(
            "SELECT 1 FROM operator_tasks WHERE epoch=? AND day=? AND stage=? AND slot=?",
            (epoch, day, stage, slot),
        ).fetchone():
            return
        db.execute(
            "UPDATE operator_tasks SET slot=?,revision=revision+1,updated=? WHERE id=?",
            (slot, now_iso(), selected["id"]),
        )
    if len(pending) > 1:
        db.executemany(
            "UPDATE operator_tasks SET state='superseded',revision=revision+1,updated=? WHERE id=?",
            [(now_iso(), row["id"]) for row in pending[1:]],
        )


def dispatch_order(store, entries):
    """Only reorder eligible editorial slots; inbox, fixed appointments and custom DAGs keep their place."""
    if not entries:
        return []
    with store.connection() as db:
        epoch = store.scope["run_epoch"]
        by_slot = {}
        waiting_review = defaultdict(set)
        db.execute("BEGIN")
        for day in dict.fromkeys(entry[0] for entry in entries):
            changes = history(db, day)
            for row in db.execute(
                "SELECT id,stage,slot,state FROM operator_tasks WHERE day=? AND epoch=? AND state IN ('ready','review','manual')",
                (day, epoch),
            ):
                entry = day, row["stage"], row["slot"]
                if row["state"] in ("review", "manual"):
                    if entry in entries:
                        waiting_review[day].add(row["stage"])
                else:
                    by_slot[entry] = details(changes[row["id"]])["priority"]
    ready = [entry for entry in entries if entry in by_slot]
    if getattr(store, "workflow_nodes", None) is not None:
        return ready
    return prioritize(
        [
            entry
            for entry in ready
            if not waiting_review[entry[0]].intersection(DEPENDENCIES.get(entry[1], ()))
        ],
        by_slot,
    )


def prioritize(ready, by_slot):
    # Finishing material preparation and selecting a topic precede any draft using them.
    for day in dict.fromkeys(e[0] for e in ready):
        indices = [
            i
            for i, entry in enumerate(ready)
            if entry[0] == day and entry[1] in EDITORIAL
        ]
        waiting = [ready[i] for i in indices]
        if not any(by_slot[entry] != "normal" for entry in waiting):
            continue
        for index in indices:
            stages = {entry[1] for entry in waiting}
            available = [
                e
                for e in waiting
                if not DEPENDENCIES.get(e[1], set()).intersection(stages)
            ]
            choice = min(available, key=lambda entry: ORDER[by_slot[entry]])
            waiting.remove(choice)
            ready[index] = choice
    return ready
