"""Deduplicated daily delivery for the business workspace and its main conversation."""

import json
from .operator_memory import identity
from .policy import now_iso
from .store import encoded


def share(store, db, day):
    business = store.scope["business_id"]
    key = identity(business, day)
    created = db.execute(
        "INSERT OR IGNORE INTO directory.resources VALUES (?,'plan_card',?,?,?)",
        (
            business,
            key,
            encoded({"id": key, "day": day, "topic_id": store.scope["id"]}),
            now_iso(),
        ),
    )

    if created.rowcount:
        from .operator_notices import enqueue

        enqueue(
            store,
            db,
            "open",
            day,
            f"{store.scope['business_name']} · {day} 运营计划已生成",
        )


def pending_messages(db, scope):
    if not db.execute(
        "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
    ).fetchone():
        return []
    rows = db.execute(
        """SELECT id,kind,reason,status,history FROM directory.inbound_messages
                       WHERE topic=? AND status IN ('needs_answer','working','follow_up','phone_assigned','phone_returned')
                       AND kind IN ('reply','zhihu:reply')
                       ORDER BY updated DESC LIMIT 30""",
        (scope["id"],),
    )
    pending = []
    for row in rows:
        last = next(
            (
                e
                for e in reversed(json.loads(row["history"]))
                if e.get("event") == "proposal"
            ),
            {},
        )
        pending.append(
            {
                "id": row["id"],
                "topic_id": scope["id"],
                "business_id": scope["business_id"],
                "status": row["status"],
                "topic": scope["name"],
                "detail": row["reason"] if row["status"].startswith("phone_") else last.get("question") or row["reason"],
            }
        )
    return pending


def plan_snapshot(db, business, day):
    plan_id = identity(business, day)
    record = db.execute(
        "SELECT created FROM resources WHERE business_id=? AND kind='plan_card' AND id=?",
        (business, plan_id),
    ).fetchone()
    return {"plan_id": plan_id, "shared_at": record[0] if record else None, "day": day}
