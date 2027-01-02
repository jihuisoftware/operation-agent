"""A reported URL is a manual observation, never authority to submit or resend a pilot."""
from datetime import date
import json
from urllib.parse import urlsplit

from . import phone_review, portable_handoffs, trial_handoffs
from .manual_platforms import private_link
from .metric_basis import publication_key
from .operator_memory import identity
from .policy import local_day, now_iso, public_url

CHANGED = "手机交接已变化，请刷新试运营样稿，核对平台后再登记"


def mark(db, key):
    row = db.execute("SELECT data FROM objects WHERE kind='trial_handoff' AND id=?",
                     ("trial-handoff:" + key,)).fetchone()
    return json.loads(row[0]) if row else {}


def confirmation(store, db, key, draft, generation, candidate):
    from .portable_effects import _reference
    version, policy = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    review = phone_review.stamp(store, db, "trial-report", key, identity(draft), generation, version,
                                candidate.get("revision"), candidate.get("status"), candidate.get("started"))
    result = {"version": review, "today": local_day(json.loads(policy)), "reference": _reference(key)}
    if not trial_handoffs.live(draft, candidate):
        result["reconcile_only"] = True
    return result


def published_day(store, db, key, draft, body, today, account, candidate):
    held = mark(db, key)
    if not held.get("held"):
        if "handoff_version" in body or "published_day" in body or "sighting_revision" in body:
            raise ValueError(CHANGED)
        return today, False
    if "sighting_revision" in body:
        # Never include the ordinary form's confirmation in a lead-based request.
        # An older backend that cannot recheck the lead must reject the request.
        from .phone_trials import check_sighting
        if "handoff_version" in body:
            raise ValueError(CHANGED)
        check_sighting(store, db, key, body, today)
    elif body.get("handoff_version") != confirmation(store, db, key, draft, held["generation"], candidate)["version"]:
        raise ValueError(CHANGED)
    if not account:
        raise ValueError("请核对实际发布账号")
    day = body.get("published_day")
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day or not draft["day"] <= day <= today:
        raise ValueError("实际发布日期须在样稿生成日与今天之间")
    return day, True


def post_link(value, candidate, platform):
    from .collection_validation import canonical_url
    from .platform_discovery import KNOWN

    if not isinstance(value, str) or not value.isprintable() or len(value) > 1200 or private_link(value):
        raise ValueError("请使用不含登录凭据或临时口令的公开作品链接")
    url = public_url(value.strip())
    parsed = urlsplit(url)
    domain = urlsplit(candidate["url"]).hostname.removeprefix("www.")
    domain = next((k for k, v in KNOWN.items() if v[0] == platform), domain)
    if not (parsed.hostname == domain or parsed.hostname.endswith("." + domain)):
        raise ValueError("请填写试运营平台上的公开作品链接")
    if not parsed.path.strip("/") and not urlsplit(canonical_url(url)).query and not parsed.fragment.startswith(("/", "!/")):
        raise ValueError("请填写具体作品链接，不能使用平台首页")
    return url


def require_new_post(db, platform, url):
    # The topic write lock serializes competing registrations, including old receipts.
    post = publication_key(url)
    for prior, in db.execute("""SELECT json_extract(data,'$.url') FROM objects
                             WHERE kind='platform_receipt' AND json_extract(data,'$.platform')=?""", (platform,)):
        if prior and publication_key(prior) == post:
            raise ValueError("本主题已有样稿登记了同一作品，请核对原记录")
    return post


def release(store, db, key, draft, candidate, body, today, account, *, zone):
    if body.get("action") == "report":
        from .trial_publication import confirmed_day
        day = confirmed_day(store, db, key, draft, candidate, mark(db, key), body, today, zone, account)
        handed = False
    else:
        day, handed = published_day(store, db, key, draft, body, today, account, candidate)
    if not handed and trial_handoffs.duplicate(trial_handoffs.snapshot(db), key, draft):
        raise ValueError(trial_handoffs.CONFLICT)
    if not handed and draft.get("account") == "人工发布" and portable_handoffs.block(store, db, draft):
        raise ValueError("迁移记录已有相同试稿交接，请核对原记录，不要重新登记")
    url = post_link(body.get("url"), candidate, draft["platform"])
    post = require_new_post(db, draft["platform"], url)
    return dict(url=url, publication_key=post, day=day, platform=draft["platform"],
                candidate_id=draft["candidate_id"], content_id=key, origin="operator",
                reported_at=now_iso(), after_handoff=handed)


def reported(db):
    from .trial_web_check import display
    rows = db.execute("""SELECT d.id,d.data,r.data
                         FROM objects r JOIN objects d ON d.id=json_extract(r.data,'$.content_id')
                         WHERE r.kind='platform_receipt' AND d.kind='platform_draft'
                         AND r.id='receipt:'||d.id AND json_extract(r.data,'$.after_handoff')=1
                         ORDER BY r.created DESC LIMIT 10""")
    items = []
    for key, raw, saved in rows:
        draft, receipt = json.loads(raw), json.loads(saved)
        item = dict(id=key, title=draft["title"], platform=receipt["platform"], published_day=receipt["day"],
                    account=receipt["account_id"], url=receipt["url"])
        if check := display(draft, receipt):
            item["web_check"] = check
        items.append(item)
    return items
