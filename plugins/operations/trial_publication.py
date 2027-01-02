"""An explicit desktop report records an existing publication. It never dispatches work."""
from datetime import date
import json
import re

from .business_run import active
from .manual_platforms import private_link
from .operator_memory import identity
from .session_authority import revision
from .web_control import scope_account

STALE = "样稿、试运营或登记日期已变化，请刷新后核对原作品"
CHECK = {"action", "target_topic", "epoch", "report_id", "report_version"}
REPORT = CHECK | {"confirmed", "revision", "account_id", "published_day", "url"}


def review(store, db, key, draft, candidate, mark, today, zone):
    scope = store.scope
    settings = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    stamp = identity("trial-publication", scope["business_id"], scope["id"], scope["account"],
                     revision(db, "binding", scope["business_id"]), scope["run_epoch"], key, draft,
                     candidate["revision"], candidate["started"], candidate["account"], candidate["url"],
                     mark.get("generation"), settings, today, zone)
    return {"today": today, "timezone": zone, "version": stamp}


def validate_request(store, db, body, fields):
    if (body.keys() != fields or type(body["epoch"]) is not int or body["epoch"] != store.scope["run_epoch"]
            or body["target_topic"] != store.scope["id"] or not active(store, db)
            or scope_account(store, db) != store.scope["account"]
            or not isinstance(body["report_id"], str) or not re.fullmatch(r"[a-f0-9]{32}", body["report_id"])
            or not isinstance(body["report_version"], str) or not re.fullmatch(r"[a-f0-9]{64}", body["report_version"])):
        raise ValueError(STALE)


def confirmed_day(store, db, key, draft, candidate, mark, body, today, zone, account):
    validate_request(store, db, body, REPORT)
    if (mark.get("held") or type(body["revision"]) is not int or body["revision"] != 0
            or body["report_version"] != review(store, db, key, draft, candidate, mark, today, zone)["version"]):
        raise ValueError(STALE)
    if body["confirmed"] != "yes" or not account or not isinstance(body["account_id"], str):
        raise ValueError("请核对实际发布账号、日期和公开作品链接")
    if private_link(account) or "://" in account:
        raise ValueError("请填写稳定账号标识，不要填写链接、口令或登录凭据")
    value = body["published_day"]
    try:
        published = date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError("请填写有效的实际发布日期") from exc
    if published != value or not draft["day"] <= published <= today:
        raise ValueError("实际发布日期须在样稿生成日与今天之间")
    return published


def digest(store, key, draft, receipt, body):
    scope = store.scope
    # New measurements and subsequent checks do not change this declaration.
    return identity("desktop-report", scope["business_id"], scope["id"], scope["account"], key, draft,
                    body["report_id"], body["report_version"], receipt.get("account_id"),
                    receipt.get("url"), receipt.get("day"), receipt.get("publication_timezone"))


def status(store, key, body):
    with store.connection() as db:
        db.execute("BEGIN")
        validate_request(store, db, body, CHECK)
        row = db.execute("""SELECT d.data,r.data FROM objects d LEFT JOIN objects r
                          ON r.kind='platform_receipt' AND r.id='receipt:'||d.id
                          WHERE d.kind='platform_draft' AND d.id=?""", (key,)).fetchone()
        if not row or not row[1]:
            return {"state": "unconfirmed"}
        draft, receipt = map(json.loads, row)
        match = receipt.get("desktop_report") == digest(store, key, draft, receipt, body)
        return {"state": "recorded" if match else "conflict"}
