"""Portable duplicate protection. No cookies, commands, device IDs, message bodies or grants."""
import hashlib
import json
import re
import uuid

from .execution import principals
from . import portable_handoffs, portable_layouts, portable_phone, portable_site_replies
from .publication_attempts import SUCCEEDED, submission_evidence, unsubmitted, unsent_receipt
from .policy import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_effects(
 business TEXT NOT NULL,topic TEXT NOT NULL,id TEXT NOT NULL,operation TEXT NOT NULL,
 effect TEXT NOT NULL,state TEXT NOT NULL,day TEXT NOT NULL,reference TEXT NOT NULL,
 title TEXT NOT NULL,reviewed TEXT NOT NULL,PRIMARY KEY(business,id));
CREATE INDEX IF NOT EXISTS transfer_effect_key ON transfer_effects(effect,state);
CREATE INDEX IF NOT EXISTS transfer_effect_topic ON transfer_effects(business,topic,state);
""" + portable_handoffs.SCHEMA + portable_phone.SCHEMA
# Versions 6–10 preserve the checks of versions 1–5 and require the phone history.
PHONE_OFFSET = 5
PHONE_VERSIONS = range(6, 11)
OPERATIONS = {"publish", "comment", "reply", "like", "follow", "dm"}
FIELDS = ("id", "operation", "effect", "state", "day", "reference", "title", "reviewed")
PENDING = "业务迁移前的同一动作尚未核对，请在「业务与主题」查看迁移记录"
APPLIED = "业务迁移记录显示此账号已办理同一目标，不能重复提交"


def fingerprint(payload, operation):
    if not payload.get("account_id") or not payload.get("target"):
        return ""
    key = principals.key(payload, operation)
    return hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()


def check(db, payload):
    for operation in principals.effects(payload):
        if key := portable_site_replies.effect(payload, operation):
            if reason := portable_site_replies.blocked(db, key):
                raise principals.ReservedEffect(reason)
        effect = fingerprint(payload, operation)
        if not effect:
            continue
        row = db.execute("""SELECT state FROM directory.transfer_effects
                          WHERE effect=? AND state IN ('pending','applied') ORDER BY state LIMIT 1""",
                         (effect,)).fetchone()
        if row:
            raise principals.ReservedEffect(APPLIED if row[0] == "applied" else PENDING)


def _reference(source):
    return source[:16] if re.fullmatch("[a-f0-9]{16,64}", source) else hashlib.sha256(source.encode()).hexdigest()[:16]


def _record(source, payload, operation, state, day):
    if key := portable_site_replies.effect(payload, operation):
        return dict(id=uuid.uuid4().hex, operation=portable_site_replies.OPERATION, state=state, day=day[:10],
                    effect=key, reference=key[:16], title="", reviewed="")
    title = (payload.get("content") or {}).get("title") if operation == "publish" else ""
    return dict(id=uuid.uuid4().hex, operation=operation, state=state, day=str(day or "")[:10],
                effect=fingerprint(payload, operation), reference=_reference(source),
                title=" ".join(str(title or "").split())[:120], reviewed="")


def _action_state(db, row):
    if row["state"] in SUCCEEDED:
        return "applied"
    if row["state"] == "queued" and not db.execute(
            "SELECT 1 FROM commands WHERE action_id=? AND worker IS NOT NULL", (row["id"],)).fetchone():
        return None
    if row["kind"] == "publish":
        return None if unsubmitted(db, row) else "pending"
    result = json.loads(row["result"] or "{}")
    if row["state"] in ("blocked", "failed", "cancelled") and unsent_receipt(result) and not submission_evidence(result):
        return None
    return "pending"


def _notifications(db):
    from .site_reply_recovery import source_key

    # A notification may have multiple independent submissions and no actions row.
    confirmed = set()
    recovered = set()
    for row in db.execute("""SELECT id,state,payload,result FROM commands
                           WHERE kind='message_review' AND worker IS NOT NULL ORDER BY rowid DESC"""):
        payload = json.loads(row["payload"])
        result = json.loads(row["result"] or "{}")
        evidence = result.get("verified") or {}
        if payload.get("reply_recovery") and payload["verify_only"]:
            from .site_delivery import _confirmed
            if _confirmed(result, payload):
                recovered.add(payload["reply_recovery"]["source"])
        if isinstance(evidence, dict):
            confirmed.update((payload.get("message_id"), fingerprint(payload, op)) for op, value in evidence.items()
                             if op in OPERATIONS and isinstance(value, str) and value.strip())
        if payload.get("verify_only") is not False:
            continue
        for operation in principals.effects(payload):
            if ((payload.get("message_id"), fingerprint(payload, operation)) in confirmed
                    or (recovered and payload.get("source") == "site_reply" and source_key(row["id"], payload) in recovered)):
                state = "applied"
            elif row["state"] == "done" and unsent_receipt(result) and not submission_evidence(result):
                continue
            else:
                state = "pending"
            yield _record(row["id"], payload, operation, state, payload.get("day"))


def _web_publications(db):
    from .site_publications import _permit
    for raw, in db.execute("SELECT data FROM objects WHERE kind='site_release'"):
        record = json.loads(raw)
        attempt = record.get("attempt")
        if not attempt or not _permit(db, attempt, "site.publish"):
            continue
        payload = {"platform": record["site"], "account_id":record["account_id"], "target":record["target"]}
        state = "applied" if record.get("url") else "pending"
        yield _record(attempt,payload,"publish",state,record["at"][:10])


def _phone_replies(db, topic):
    from .phone_replies import target

    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='inbound_messages'").fetchone():
        return
    rows = db.execute("""SELECT id,account,target,status,updated FROM inbound_messages
                      WHERE topic=? AND kind='reply' AND (status='phone_assigned' OR
                      (status='handled' AND json_extract(history,'$[#-1].event') IN
                       ('phone_reply','phone_reply_verified')))""", (topic,))
    for row in rows:
        state = "pending" if row["status"] == "phone_assigned" else "applied"
        yield row["id"], _record(row["id"], target(row), "reply", state, row["updated"])


def capture(directory_db, db, scope):
    from .web_draft_transfer import portable_holds
    rows = [dict(row) for row in directory_db.execute(
        "SELECT " + ",".join(FIELDS) + " FROM transfer_effects WHERE business=? AND topic=?",
        (scope["business_id"], scope["id"]))]
    for row in db.execute("SELECT * FROM actions ORDER BY rowid"):
        state = _action_state(db, dict(row))
        if state:
            rows.append(_record(row["id"], json.loads(row["data"]), row["kind"], state, row["day"]))
    rows.extend(_notifications(db))
    rows.extend(_web_publications(db))
    phones = dict(_phone_replies(directory_db, scope["id"]))
    rows.extend(phones.values())
    rows.extend(portable_layouts.capture(db))
    rows.extend(portable_holds(directory_db, scope["id"]))
    return rows, {key: record["id"] for key, record in phones.items()}


def legacy(topic):
    """v1 receipts have no matching target. Keep ambiguous actions visible before resuming."""
    for row in topic["receipts"]:
        if row["state"] in ("executing", "submitted", "unknown") or (
                row["state"] not in SUCCEEDED and submission_evidence(row.get("result") or {})):
            yield _record(row["id"], {}, row["kind"], "pending", row.get("day"))


def _valid_state(row):
    if row["operation"] == portable_site_replies.OPERATION:
        return portable_site_replies.valid(row)
    if row["operation"] == "draft_fill":
        return (row["state"] == "held" and row["effect"] and row["effect"][:16] == row["reference"]
                and not row["title"] and not row["reviewed"])
    if row["operation"] == portable_handoffs.TRIAL:
        return (bool(row["effect"]) and row["state"] in ("pending", "absent", "applied")
                and bool(row["reviewed"]) == (row["state"] != "pending"))
    if row["operation"] in portable_layouts.KINDS:
        return (not row["effect"] and not row["title"] and row["state"] in ("pending", "reviewed")
                and bool(row["reviewed"]) == (row["state"] == "reviewed"))
    return row["operation"] in OPERATIONS and row["state"] in ("pending", "applied", "absent")


def validate(rows, seen):
    if not isinstance(rows, list):
        raise ValueError("迁移动作清单无效")
    for row in rows:
        if (not isinstance(row, dict) or set(row) != set(FIELDS)
                or not all(isinstance(value, str) for value in row.values())
                or not _valid_state(row)
                or not re.fullmatch("[a-f0-9]{32}", row["id"]) or row["id"] in seen
                or not re.fullmatch("[a-f0-9]{16}", row["reference"])
                or not re.fullmatch("(?:[a-f0-9]{64})?", row["effect"])
                or len(row["day"]) > 10 or len(row["title"]) > 120 or len(row["reviewed"]) > 64
                or (row["state"] == "absent" and not row["reviewed"])):
            raise ValueError("迁移动作标识或状态无效")
        seen.add(row["id"])


def check_receipts(topic):
    """A damaged export must not silently downgrade an open or completed write."""
    protected = {(row["reference"], row["operation"]) for row in topic["effects"]
                 if row["state"] in ("applied", "pending")}
    for receipt in topic["receipts"]:
        if receipt["state"] in SUCCEEDED | {"executing", "submitted", "unknown"}:
            if (_reference(receipt["id"]), receipt["kind"]) not in protected:
                raise ValueError("备份缺少必要的迁移动作记录")


def install(db, business, topic):
    if not topic["effects"] and not topic.get("phone_activity"):
        return
    # Earlier clients accept only directory version 1 and do not know the new checks.
    # The fence commits with the records, never on an empty or failed restore.
    version = db.execute("PRAGMA main.user_version").fetchone()[0]
    replies = version in portable_site_replies.VERSIONS or bool(topic.get("site_reply_guard"))
    version = portable_site_replies.base_version(db, version)
    phones = version in PHONE_VERSIONS or bool(topic.get("phone_activity"))
    if version in PHONE_VERSIONS:
        version -= PHONE_OFFSET
    layouts = version in (3, 5) or portable_layouts.has_checks(topic)
    trials = version in (4, 5) or bool(topic.get("trial_transfers"))
    if topic["effects"]:
        version = 2 + int(layouts) + 2 * int(trials)
    version += PHONE_OFFSET * int(phones) + portable_site_replies.OFFSET * int(replies)
    db.execute(f"PRAGMA main.user_version={version}")
    db.executemany("INSERT INTO transfer_effects VALUES (?,?,?,?,?,?,?,?,?,?)",
                   [(business, topic["id"], *(row[key] for key in FIELDS)) for row in topic["effects"]])
    portable_handoffs.install(db, business, topic)
    portable_phone.install(db, business, topic)


def check_directory(db):
    version = db.execute("PRAGMA main.user_version").fetchone()[0]
    version = portable_site_replies.base_version(db, version)
    if version in PHONE_VERSIONS:
        version -= PHONE_OFFSET
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='transfer_effects'").fetchone():
            raise ValueError(portable_phone.INVALID)
        portable_phone.check_directory(db)
    if version in (2, 3, 4, 5):
        columns = {row[1] for row in db.execute("PRAGMA main.table_info(transfer_effects)")}
        if not columns.issuperset({"business", "topic", *FIELDS}) or not db.execute(
                "SELECT 1 FROM transfer_effects LIMIT 1").fetchone():
            raise ValueError("迁移核对记录缺失，请保留数据并检查完整备份")
        if version in (4, 5):
            portable_handoffs.check_directory(db)
        if version in (3, 5) and not db.execute(
                "SELECT 1 FROM transfer_effects WHERE operation IN ('publish_layout','comment_layout') LIMIT 1").fetchone():
            raise ValueError("迁移页面核对记录缺失，请保留数据并检查完整备份")
    elif version != 1 and db.execute("SELECT 1 FROM sqlite_master WHERE name='topics'").fetchone():
        raise ValueError('开发数据格式已变化，请清理运营数据后重新开始')


def summary(db, business):
    rows = db.execute("SELECT state,count(*) FROM transfer_effects WHERE business=? GROUP BY state", (business,))
    return dict(rows)


def require_identified(db, business):
    if db.execute("""SELECT 1 FROM transfer_effects WHERE business=?
                     AND effect='' AND state='pending'
                     AND operation NOT IN ('publish_layout','comment_layout') LIMIT 1""", (business,)).fetchone():
        raise ValueError("旧备份缺少动作目标，请先在「业务与主题」核对迁移记录")


def review(directory, body):
    from .business_run import check_revision

    action = body.get("action")
    if action in ("review_layout", "review_trial"):
        handler = portable_handoffs if action == "review_trial" else portable_layouts
        handler.confirm(directory, body)
        return review(directory, {"action": "list", "epoch": body["epoch"], "business": body["business"]})
    fields = {"action", "business", "epoch"}
    if action == "resolve":
        fields.update(("id", "outcome"))
    if action == "list" and "page" in body:
        fields.add("page")
    page = body.get("page", 0)
    if (action not in ("list", "resolve") or set(body) != fields or type(body["epoch"]) is not int
            or type(page) is not int or not 0 <= page <= 1_000_000
            or not isinstance(body["business"], str)):
        raise ValueError("请重新选择要核对的业务")
    business = body["business"]
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE" if action == "resolve" else "BEGIN")
        check_revision(db, body["epoch"])
        if not db.execute("SELECT 1 FROM businesses WHERE id=? AND archived=0", (business,)).fetchone():
            raise ValueError("请在原业务核对迁移记录")
        if action == "resolve":
            if body["outcome"] not in ("applied", "absent") or not isinstance(body["id"], str):
                raise ValueError("请选择已核实的办理结果")
            if not db.execute("""UPDATE transfer_effects SET state=?,reviewed=?
                              WHERE business=? AND id=? AND state='pending'
                                AND operation NOT IN ('publish_layout','comment_layout','trial_handoff')""",
                              (body["outcome"], now_iso(), business, body["id"])).rowcount:
                raise ValueError("原记录不存在或已核对，请刷新")
        rows = db.execute("""SELECT e.id,e.operation,e.state,e.day,e.reference,e.title,e.reviewed,e.topic AS owner_topic,
                           e.effect!='' AS identified,t.name AS topic
                           FROM transfer_effects e LEFT JOIN topics t ON t.id=e.topic AND t.business_id=e.business
                           WHERE e.business=? ORDER BY e.state='pending' DESC,e.day DESC,e.id LIMIT 20 OFFSET ?""",
                          (business, page * 20))
        items = list(portable_layouts.present(directory, db, business, body["epoch"], rows))
        return {"items": items, "counts": summary(db, business), "page": page}
