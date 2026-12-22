"""Transfer a frozen editor as a separate review, never as a runnable action."""

from hashlib import sha256
import json

from .execution import layout_holds
from .policy import now_iso

KINDS = {"publish_layout": "publish", "comment_layout": "comment"}
STALE = "页面核对记录或业务状态已变化，请刷新后重新确认"


def has_checks(topic):
    return any(row["operation"] in KINDS for row in topic["effects"])


def capture(db):
    from .portable_effects import _record

    for raw, kind in db.execute("""SELECT data,kind FROM objects WHERE kind IN ('block','block_recovered')
                                 AND json_extract(data,'$.transfer_id') IS NULL"""):
        block = json.loads(raw)
        operation = block.get("kind")
        if operation not in layout_holds.DRIFT or block.get("error_code") != layout_holds.DRIFT[operation]:
            continue
        if not block.get("action_id"):
            raise ValueError("暂停记录缺少原动作，请在原主题核对页面")
        item = _record(block["action_id"], {}, operation + "_layout", "pending", block.get("day"))
        if kind == "block_recovered" and block.get("layout_reviewed"):
            item.update(state="reviewed", reviewed=block["recovered_at"])
        yield item


def prepare(topic, schema):
    from .portable_effects import _record, _reference

    known = {(r["operation"], r["reference"]) for r in topic["effects"] if r["operation"] in KINDS}
    if schema < 3 and known:
        raise ValueError("旧版清单不能包含新版页面核对记录")
    for receipt in topic["receipts"]:
        kind = receipt["kind"]
        result = receipt.get("result") or {}
        if kind not in layout_holds.DRIFT or result.get("error_code") != layout_holds.DRIFT[kind]:
            continue
        if kind == "comment" and layout_holds.comment_only(result):
            continue
        # A queued sibling can be refused by the originating hold before it
        # ever sees a page. It carries the reason, not a second layout change.
        if (receipt["state"] == "blocked" and result.get("dispatch_state") == "not_started"
                and result.get("submitted") is False):
            continue
        operation = kind + "_layout"
        if schema < 3:
            # v2 retained some drift receipts but not their operator review.
            topic["effects"].append(_record(receipt["id"], {}, operation, "pending", receipt.get("day")))
        elif (operation, _reference(receipt["id"])) not in known:
            raise ValueError("备份缺少原动作的页面核对记录")


def rebuild(db, topic):
    for row in topic["effects"]:
        kind = KINDS.get(row["operation"])
        if kind and row["state"] == "pending":
            data = {"kind": kind, "error_code": layout_holds.DRIFT[kind], "version": topic["version"],
                    "transfer_id": row["id"], "day": row["day"], "error": layout_holds.message(kind)}
            db.execute("INSERT INTO objects VALUES (?,'block',?,?)",
                       ("transfer-layout:" + row["id"], json.dumps(data, ensure_ascii=False), now_iso()))


def _status(directory, db, business, row, epoch):
    from .session_authority import revision

    pending = db.execute("""SELECT 1 FROM transfer_effects WHERE business=? AND topic=?
                          AND operation=? AND reference=? AND state='pending' LIMIT 1""",
                         (business, row["owner_topic"], KINDS[row["operation"]], row["reference"])).fetchone()
    if pending:
        return {"awaiting_result": True, "review": None}
    account = db.execute("SELECT account FROM businesses WHERE id=? AND archived=0", (business,)).fetchone()
    if not account:
        raise ValueError(STALE)
    fields = [str(directory.root), business, row["owner_topic"], row["id"], row["operation"], epoch, account[0],
              revision(db, "binding", business, ""), revision(db, "login", account[0], ""),
              revision(db, "topic_review", row["owner_topic"], "")]
    return {"awaiting_result": False, "review": sha256(json.dumps(fields).encode()).hexdigest()}


def present(directory, db, business, epoch, rows):
    from . import portable_handoffs
    for row in rows:
        item = dict(row)
        if item["operation"] == portable_handoffs.TRIAL:
            fields = portable_handoffs.status(directory, db, business, epoch, item)
            item.update(fields if item["state"] == "pending" else {"platform": fields["platform"]})
        if item["operation"] in KINDS and item["state"] == "pending":
            item.update(_status(directory, db, business, item, epoch))
        item.pop("owner_topic")
        yield item


def _pending(db, business, key):
    row = db.execute("""SELECT id,operation,topic AS owner_topic,reference FROM transfer_effects
                      WHERE business=? AND id=? AND state='pending'""", (business, key)).fetchone()
    if not row or row["operation"] not in KINDS:
        raise ValueError(STALE)
    return row


def confirm(directory, body):
    from .business_run import check_revision

    if (set(body) != {"action", "id", "business", "review", "epoch"} or type(body["epoch"]) is not int
            or not all(isinstance(body[k], str) and body[k] for k in ("business", "id", "review"))):
        raise ValueError(STALE)
    business, key = body["business"], body["id"]
    with directory.connection() as db:
        topic = _pending(db, business, key)["owner_topic"]
    store = directory.store(business, topic)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        check_revision(db, body["epoch"])
        row = _pending(db, business, key)
        if row["owner_topic"] != topic or _status(directory, db, business, row, body["epoch"])["review"] != body["review"]:
            raise ValueError(STALE)
        kind = KINDS[row["operation"]]
        at = now_iso()
        changed = db.execute("""UPDATE objects SET kind='block_recovered',
            data=json_set(data,'$.layout_reviewed',json('true'),'$.recovered_at',?)
            WHERE id=? AND kind='block' AND json_extract(data,'$.transfer_id')=?
            AND json_extract(data,'$.kind')=? AND json_extract(data,'$.error_code')=?""",
            (at, "transfer-layout:" + key, key, kind, layout_holds.DRIFT[kind])).rowcount
        if changed != 1:
            raise ValueError(STALE)
        db.execute("UPDATE directory.transfer_effects SET state='reviewed',reviewed=? WHERE business=? AND id=?",
                   (at, business, key))
        store.write_event(db, "capability_recovered", {"kind": kind, "transfer_id": key, "reason": "已核对迁移页面"})
