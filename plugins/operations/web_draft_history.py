"""Read-only handoff history for the current topic, site origin and observed account."""

from datetime import UTC, datetime

from . import web_draft_checks, web_lessons

PAGE_SIZE = 10
# Portable holds and older transfers without a provable owner prevent resends,
# but cannot be attributed to this account for display.
OWNED = """ FROM directory.web_draft_origins o
    JOIN directory.web_draft_transfers t ON t.effect=o.effect
    WHERE o.owner=? AND t.topic=?"""


def validate(body):
    if (
        set(body) != (web_lessons.FIELDS - {"rule"}) | {"page", "uncertain_only"}
        or not web_lessons.valid_binding(body)
        or type(body["page"]) is not int
        or body["page"] < 1
        or type(body["uncertain_only"]) is not bool
    ):
        raise ValueError("请核对当前账号和填写记录页码")


def _item(row):
    state, observed = row["state"], row["observed"]
    return {
        "started": datetime.fromtimestamp(row["started"], UTC).isoformat(),
        "training": bool(row["training"]),
        "transfer": "filled" if row["outcome"] == "filled" else "uncertain",
        "public_check": {"state": state, "observed_at": observed} if state else None,
    }


def read(db, key, body):
    from .manual_platforms import learning_origin

    topic, slot, site, principal = key
    target = (learning_origin(db, site, slot), principal)
    params = (web_draft_checks.owner_key(topic, target), topic)
    total, uncertain = db.execute(
        "SELECT count(*), count(*) FILTER (WHERE t.outcome!='filled')" + OWNED, params
    ).fetchone()
    filtered = body["uncertain_only"]
    size = uncertain if filtered else total
    pages = max(1, (size + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(body["page"], pages)
    where = " AND t.outcome!='filled'" if filtered else ""
    # Only join extra evidence for this page. One latest public check never
    # changes the result of a prior editor readback or confirms a publication.
    rows = db.execute(
        """WITH recent AS (SELECT t.effect,t.started,t.outcome,t.rowid AS n"""
        + OWNED
        + where
        + """ ORDER BY t.started DESC,t.rowid DESC LIMIT ? OFFSET ?)
           SELECT r.started,r.outcome,p.effect IS NOT NULL AS training,c.state,c.observed
           FROM recent r
           LEFT JOIN directory.web_draft_choices p ON p.effect=r.effect
           LEFT JOIN directory.web_draft_checks c ON c.effect=r.effect
           ORDER BY r.started DESC,r.n DESC""",
        (*params, PAGE_SIZE, (page - 1) * PAGE_SIZE),
    )
    return dict(
        total=total,
        uncertain=uncertain,
        page=page,
        pages=pages,
        uncertain_only=filtered,
        items=[_item(row) for row in rows],
    )
