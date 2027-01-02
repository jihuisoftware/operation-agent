"""Non-executable guards for replies on sites that get a new local ID after a move."""
import json
from urllib.parse import urlsplit

OPERATION = "site_reply"
INVALID = "自定义网站回复防重记录缺失或已变化，请使用完整备份"
# Directory versions 1–10 cannot compare a reply across site registrations.
OFFSET = 10
VERSIONS = range(OFFSET + 2, OFFSET + 11)


def account_scope(origin, account):
    # Registration already treats www and the bare hostname as the same site.
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or not account:
        raise ValueError(INVALID)
    host = parsed.hostname.rstrip(".").removeprefix("www.")
    return host, parsed.port or 443, account


def target(origin, account, native):
    from .web_automation import digest

    if not native:
        raise ValueError(INVALID)
    return digest(["custom-reply-v1", *account_scope(origin, account), native])


def effect(payload, operation):
    if (operation != "reply" or payload.get("source") != "site_reply"
            or not payload["platform"].startswith("manual-")):
        return None
    return target(payload["origin"], payload["account_id"], payload["site_delivery"]["native"])


def guard(business, topic, effects):
    from .web_automation import digest

    rows = sorted((row["id"], row["effect"], row["state"], row["reviewed"], row["day"])
                  for row in effects if row["operation"] == OPERATION)
    return {"site_reply_guard": digest([business, topic, rows])} if rows else {}


def valid(row):
    return (bool(row["effect"]) and row["reference"] == row["effect"][:16] and not row["title"]
            and row["state"] in ("applied", "pending", "absent")
            and (row["state"] != "pending" or not row["reviewed"]))


def base_version(db, version):
    if version not in VERSIONS:
        return version
    if (not db.execute("SELECT 1 FROM sqlite_master WHERE name='transfer_effects'").fetchone()
            or not db.execute("SELECT 1 FROM transfer_effects WHERE operation=? LIMIT 1", (OPERATION,)).fetchone()):
        raise ValueError(INVALID)
    return version - OFFSET


def blocked(db, key):
    from .execution import site_reply_holds
    from .portable_effects import APPLIED, PENDING

    if local := site_reply_holds.blocked(db, key):
        return local
    row = db.execute("""SELECT state FROM directory.transfer_effects
        WHERE effect=? AND operation=? AND state IN ('applied','pending') ORDER BY state LIMIT 1""",
        (key, OPERATION)).fetchone()
    if row:
        reason = APPLIED if row[0] == "applied" else PENDING
        return f"{reason}（回复核对编号 {key[:16]}）"
    return None


def review_block(db, row, book):
    from .manual_platforms import learning_origin

    _, slot, site, _ = book
    delivery = json.loads(row["item"]).get("reply_target")
    if not site.startswith("manual-") or not delivery:
        return None
    origin = learning_origin(db, site, slot)
    return blocked(db, target(origin, row["account"], delivery["native"]))
