"""Corroborate the visible words at one reported URL. Never infer authorship or delivery."""
import json
from urllib.parse import urlsplit

from . import trial_attribution
from .article_sources import fingerprint
from .collection_validation import canonical_url
from .manual_platforms import private_link
from .metric_basis import publication_key
from .operator_memory import identity
from .policy import stored_policy
from .recycle_materials import blocked
from .store import encoded

STALE = "试运营样稿、登记或读取范围已变化，请重新预览后核对"


def _reference(draft, receipt):
    # Later metric samples do not change which manuscript and report were checked.
    original = identity(draft.get("title"), draft.get("body"), draft.get("trial_started"),
                    receipt.get("content_id"), receipt.get("url"), receipt.get("account_id"),
                    receipt.get("day"), receipt.get("platform"), receipt.get("reported_at"))
    zone = receipt.get("publication_timezone")
    return identity(original, zone) if zone else original


def display(draft, receipt):
    check = receipt.get("web_check")
    if (not check or check.get("state") not in ("same", "different")
            or check.get("reference") != _reference(draft, receipt)):
        return None
    result = {key: check[key] for key in ("state", "observed_at")}
    if metadata := check.get("byline"):
        result["byline"] = {key: metadata[key] for key in ("author", "day")}
    if disputes := trial_attribution.issues(check):
        result["disputes"] = disputes
    return result


def _matches(db, url):
    # Registration and this read use the same identity. Never drop a routing
    # fragment, an unrecognized query, a language prefix or an alternate origin.
    rows = db.execute("""SELECT d.id,d.data AS draft,r.data AS receipt
                         FROM objects r JOIN objects d ON d.id=json_extract(r.data,'$.content_id')
                         WHERE r.kind='platform_receipt' AND d.kind='platform_draft'
                         AND r.id='receipt:'||d.id AND json_extract(r.data,'$.origin')='operator'""")
    for row in rows:
        receipt = json.loads(row["receipt"])
        link = receipt.get("url")
        if not isinstance(link, str) or private_link(link) or "#" in link:
            continue
        try:
            if canonical_url(link) != url:
                continue
        except ValueError:
            # A malformed historical URL must not break unrelated article previews.
            continue
        yield row["id"], json.loads(row["draft"]), receipt


def _target(db, url):
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    if not policy["enabled"] or policy["paused"] or not policy["modules"]["research"] or blocked(db, url):
        return None
    matches = _matches(db, url)
    match = next(matches, None)
    if not match or next(matches, None):
        return None
    key, draft, receipt = match
    if (draft.get("content_id") or draft.get("debug_id") or draft.get("visibility", "public") != "public"
            or not draft.get("trial_started") or not receipt.get("account_id")
            or draft.get("platform") != receipt.get("platform")
            or draft.get("candidate_id") != receipt.get("candidate_id")
            or ("publication_key" in receipt and receipt["publication_key"] != publication_key(url))):
        return None
    try:
        expected = fingerprint({"path": urlsplit(url).path, "title": draft.get("title"), "text": draft.get("body")})
    except ValueError:
        return None
    return key, receipt, expected, _reference(draft, receipt)


def binding(db, url):
    target = _target(db, url)
    if target:
        _, receipt, _, reference = target
        return identity(reference, receipt["revision"])
    return None


def compare(store, db, url, decision, *, byline=None):
    target = _target(db, url)
    if not target:
        raise ValueError(STALE)
    key, receipt, expected, reference = target
    if decision.get("trial") != identity(reference, receipt["revision"]):
        raise ValueError(STALE)
    check = {"state": "same" if expected == decision["digest"] else "different",
             "observed_at": decision["observed"]}
    if byline is not None:
        from .trial_byline import verdicts
        check["byline"] = verdicts(receipt, decision["challenge"], byline)
    receipt.setdefault("publication_key", publication_key(url))
    previously_held = bool(trial_attribution.issues(receipt.get("web_check", {})))
    trial_attribution.reconcile(store, db, receipt, check)
    receipt["web_check"] = {**check, "reference": reference}
    if check.get("disputes"):
        receipt["web_check"]["isolated"] = True
    elif previously_held:
        receipt["web_check"]["disputes"] = []
    receipt["revision"] += 1
    db.execute("UPDATE objects SET data=? WHERE id=? AND kind='platform_receipt'",
               (encoded(receipt), "receipt:" + key))
    if previously_held != bool(check.get("disputes")):
        from .trial_rollback import sync
        sync(db)
    return check
