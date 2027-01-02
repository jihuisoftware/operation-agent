"""Compare a single public author link and publication instant without persisting either."""
from datetime import UTC, datetime
from hashlib import sha256
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .lesson_privacy import sensitive

INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
                     r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))")


def _author(account, challenge, observed):
    if not isinstance(observed, str) or (observed and not re.fullmatch("[0-9a-f]{64}", observed)):
        raise ValueError("署名摘要格式无效")
    if (not observed or not isinstance(account, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,80}", account)
            or sensitive(account, keyword=True)):
        return "unknown"
    expected = sha256((challenge + ":" + account).encode()).hexdigest()
    return "same" if observed == expected else "different"


def declared_zone(receipt):
    # Only explicitly dated forms save a zone. The local write receipt is
    # deliberately left out of transfers and is not evidence of the date.
    zone = receipt.get("publication_timezone")
    if isinstance(zone, str) and zone and (receipt.get("after_handoff") or receipt.get("origin") == "operator"):
        return zone
    return None


def _day(receipt, published):
    if published == "":
        return "unknown"
    if not isinstance(published, str) or not INSTANT.fullmatch(published) or published.endswith("-00:00"):
        raise ValueError("发布时间需要明确时区")
    instant = datetime.fromisoformat(published)
    zone = declared_zone(receipt)
    # Older reports stored the day the operator filled out the form.
    if not zone or instant > datetime.now(UTC):
        return "unknown"
    try:
        day = instant.astimezone(ZoneInfo(zone)).date().isoformat()
    except (OverflowError, ValueError, ZoneInfoNotFoundError):
        return "unknown"
    return "same" if day == receipt["day"] else "different"


def verdicts(receipt, challenge, body):
    return {"author": _author(receipt["account_id"], challenge, body["author"]),
            "day": _day(receipt, body["published"])}
