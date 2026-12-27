"""Review public-page differences separately from editor readback and publication receipts."""
from datetime import UTC, datetime
import time

from . import web_draft_checks, web_lessons

ACTIONS = ("discrepancies", "review_discrepancy")
STALE = "公开页差异、核对记录或当前账号已变化，请重新查看。"
FIELDS = (web_lessons.FIELDS - {"action", "rule"}) | {"issued", "page", "pending_only"}
SIZE = 10
OPEN = "e.state!='matched' AND e.reviewed IS NULL"
OWNED = """ FROM directory.web_draft_origins o JOIN directory.web_draft_transfers t ON t.effect=o.effect
    JOIN directory.web_draft_evidence e ON e.effect=t.effect AND e.topic=t.topic
    WHERE o.owner=? AND t.topic=? AND e.state!='matched'"""


def validate(body):
    expected = FIELDS | {"action"}
    if body["action"] == "review_discrepancy":
        expected |= {"position", "choice", "review"}
        if (type(body.get("position")) is not int or body.get("choice") not in ("ack", "reopen")
                or not web_lessons.fingerprint(body.get("review"))):
            raise ValueError(STALE)
    if (set(body) != expected or not web_lessons.valid_binding(body) or type(body["issued"]) is not int
            or type(body["page"]) is not int or body["page"] < 1 or type(body["pending_only"]) is not bool):
        raise ValueError(STALE)


def _page(db, key, body):
    from .manual_platforms import learning_origin

    topic, slot, site, principal = key
    owner = web_draft_checks.owner_key(topic, (learning_origin(db, site, slot), principal))
    total, pending = db.execute("SELECT count(*),count(*) FILTER (WHERE e.reviewed IS NULL)" + OWNED,
                                (owner, topic)).fetchone()
    filtered = body["pending_only"]
    pages = max(1, ((pending if filtered else total) + SIZE - 1) // SIZE)
    page = min(body["page"], pages)
    where = " AND e.reviewed IS NULL" if filtered else ""
    rows = db.execute(
        """WITH visible AS (SELECT e.*,t.started""" + OWNED + where + """
           ORDER BY e.id DESC LIMIT ? OFFSET ?)
           SELECT v.*,p.effect IS NOT NULL AS training,current.state AS latest,current.seen AS latest_at,
                  current.id AS last_id FROM visible v
           JOIN directory.web_draft_evidence current ON current.id=(
               SELECT id FROM directory.web_draft_evidence x WHERE x.effect=v.effect AND x.address=v.address
               ORDER BY id DESC LIMIT 1)
           LEFT JOIN directory.web_draft_choices p ON p.effect=v.effect ORDER BY v.id DESC""",
        (owner, topic, SIZE, (page - 1) * SIZE),
    ).fetchall()
    return dict(total=total, pending=pending, page=page, pages=pages, pending_only=filtered, issued=body["issued"]), rows


def _proof(body, stamp, row, position, choice):
    from .web_automation import digest

    return digest(["public-difference", stamp, {k: body[k] for k in FIELDS}, position, choice, dict(row)])


def _item(body, stamp, row, position):
    return dict(
        started=datetime.fromtimestamp(row["started"], UTC).isoformat(), training=bool(row["training"]),
        number=row["number"], state=row["state"], observed_at=row["observed"], latest=row["latest"],
        latest_at=row["latest_at"], reviewed_at=row["reviewed"],
        review=_proof(body, stamp, row, position, "reopen" if row["reviewed"] else "ack"),
    )


def handle(db, key, body, stamp):
    if not 0 <= int(time.time()) - body["issued"] < 90:
        raise ValueError(STALE)
    info, rows = _page(db, key, body)
    if body["action"] == "review_discrepancy":
        index, choice = body["position"], body["choice"]
        if body["page"] != info["page"] or not 0 <= index < len(rows):
            raise ValueError(STALE)
        row = rows[index]
        if (bool(row["reviewed"]) != (choice == "reopen") or
                body["review"] != _proof(body, stamp, row, index, choice)):
            raise ValueError(STALE)
        value = datetime.now(UTC).isoformat() if choice == "ack" else None
        db.execute("UPDATE directory.web_draft_evidence SET reviewed=?,revision=revision+1 WHERE id=?", (value, row["id"]))
        info, rows = _page(db, key, body)
        info["recorded"] = choice
    current = dict(body, page=info["page"])
    info["items"] = [_item(current, stamp, row, index) for index, row in enumerate(rows)]
    return info
