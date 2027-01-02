"""Transfer the minimum public evidence for unresolved trials. Never restore enrollment."""
import json
from urllib.parse import urlsplit

from . import trial_attribution, trial_web_check
from .article_sources import fingerprint
from .manual_platforms import private_link
from .metric_basis import publication_key
from .policy import public_url
from .store import encoded

INVALID = "试运营差异记录与指标不一致，请在原电脑使用新版重新备份"
DRAFT = {"platform", "candidate_id", "trial_started", "title", "body", "day"}
RECEIPT = {"account_id", "revision", "platform", "candidate_id", "reported_at", "day",
           "publication_timezone", "after_handoff", "url", "publication_key", "content_id", "origin"}
CHECK = {"reference", "state", "observed_at", "byline", "disputes", "isolated"}
MEASURE = {"id", "day", "name", "value", "definition", "unit", "window_hours", "surface", "observed_at",
           "observation_timezone"}


def _only(value, fields):
    return {key: value[key] for key in fields if key in value}


def _protect_snapshot(db, objects, checks):
    # Export opens topic files directly. A topic not yet opened by this build
    # can still have legacy comparisons and fully visible readings.
    available = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='trial_visibility'").fetchone()
    explicit = dict(db.execute("SELECT metric,explicit FROM trial_visibility")) if available else {}
    reports = [item["receipt"] for item in checks]
    keys = {(r["platform"], r["content_id"]) for r in reports}
    posts = {(r["platform"], r["publication_key"]) for r in reports}
    for row in objects:
        if row["kind"] != "metric":
            continue
        data = row["data"]
        platform = data.get("platform")
        if row["id"] in explicit and data.get("visibility") == "trial_disputed":
            row["public_before_hold"] = bool(explicit[row["id"]])
        elif data.get("visibility", "public") == "public" and (
            (platform, data.get("content_id")) in keys or (platform, data.get("publication_key")) in posts
        ):
            row["public_before_hold"] = "visibility" in data
            data["visibility"] = "trial_disputed"


def capture(db, objects):
    checks = []
    for raw, report in db.execute("""SELECT d.data,r.data FROM objects r
            JOIN objects d ON r.id='receipt:'||d.id
            WHERE r.kind='platform_receipt' AND d.kind='platform_draft'
              AND json_type(r.data,'$.web_check')='object'"""):
        draft, receipt = json.loads(raw), json.loads(report)
        issues = trial_attribution.issues(receipt["web_check"])
        if not issues:
            continue
        if draft.get("debug_id") or draft.get("content_id") or draft.get("visibility", "public") != "public":
            raise ValueError(INVALID)
        receipt.setdefault("publication_key", publication_key(receipt["url"]))
        checks.append(dict(draft=_only(draft, DRAFT), receipt=_only(receipt, RECEIPT),
                           check=dict(_only(receipt["web_check"], CHECK), isolated=True, disputes=issues),
                           samples=[item["id"] for item in receipt.get("measurements", [])]))
    if not checks:
        return {}
    _protect_snapshot(db, objects, checks)
    return {"trial_checks": checks}


def _check_fields(check):
    if "byline" in check:
        metadata = check["byline"]
        if set(metadata) != {"author", "day"} or not set(metadata.values()) <= {"unknown", "same", "different"}:
            raise ValueError(INVALID)
    if not isinstance(check["observed_at"], str) or check["isolated"] is not True:
        raise ValueError(INVALID)


def _validate(item):
    if not isinstance(item, dict) or set(item) != {"draft", "receipt", "check", "samples"}:
        raise ValueError(INVALID)
    draft, receipt, check = item["draft"], item["receipt"], item["check"]
    _check_fields(check)
    if (set(draft) != DRAFT or set(receipt) - RECEIPT or set(check) - CHECK
            or receipt["origin"] != "operator" or not receipt["account_id"]
            or receipt["platform"] != draft["platform"] or receipt["candidate_id"] != draft["candidate_id"]
            or receipt["content_id"] != "trial:" + draft["candidate_id"] + ":" + draft["day"]):
        raise ValueError(INVALID)
    url = public_url(receipt["url"])
    if private_link(url) or receipt.get("publication_key") != publication_key(url):
        raise ValueError(INVALID)
    fingerprint(dict(path=urlsplit(url).path, title=draft["title"], text=draft["body"]))
    view = trial_web_check.display(draft, {**receipt, "web_check": check})
    if (not view or not view.get("disputes") or check.get("disputes") != view["disputes"]
            or not set(view["disputes"]).issubset(trial_attribution.FIELDS)
            or not isinstance(item["samples"], list)):
        raise ValueError(INVALID)


def _verify(topic, checks, schema):
    if not isinstance(checks, list) or (checks and schema < 4):
        raise ValueError(INVALID)
    posts, keys = set(), set()
    samples = {r["id"]: r["data"] for r in topic["objects"] if r["kind"] == "metric"}
    for item in checks:
        _validate(item)
        report = item["receipt"]
        platform, key = report["platform"], report["content_id"]
        if (platform, key) in keys or len(set(item["samples"])) != len(item["samples"]):
            raise ValueError(INVALID)
        keys.add((platform, key))
        posts.add((platform, report["publication_key"]))
        if any(samples[s]["content_id"] != key or samples[s]["platform"] != platform for s in item["samples"]):
            raise ValueError(INVALID)
    for row in topic["objects"]:
        if row["kind"] != "metric":
            continue
        data = row["data"]
        platform = data.get("platform")
        held = bool(checks) and ((platform, data.get("content_id")) in keys or
                                 (platform, data.get("publication_key")) in posts)
        masked = data.get("visibility") == "trial_disputed"
        if (masked != ("public_before_hold" in row) or masked and (not held or type(row["public_before_hold"]) is not bool)
                or held and data.get("visibility", "public") == "public"):
            raise ValueError(INVALID)


def verify(topic, schema):
    try:
        _verify(topic, topic.get("trial_checks", []), schema)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(INVALID) from exc


def rebuild(db, topic):
    checks = topic.get("trial_checks")
    if not checks:
        return
    samples = {r["id"]: r["data"] for r in topic["objects"] if r["kind"] == "metric"}
    for item in checks:
        draft = dict(item["draft"], restored_trial=True, account="人工发布")
        receipt = dict(item["receipt"], web_check=item["check"])
        receipt["measurements"] = [{**_only(samples[key], MEASURE), "id": key} for key in item["samples"]]
        key, stamp = receipt["content_id"], receipt["reported_at"]
        db.execute("INSERT INTO objects VALUES (?,'platform_draft',?,?)", (key, encoded(draft), stamp))
        db.execute("INSERT INTO objects VALUES (?,'platform_receipt',?,?)", ("receipt:" + key, encoded(receipt), stamp))
    for row in topic["objects"]:
        if "public_before_hold" in row and row["kind"] == "metric":
            db.execute("INSERT INTO trial_visibility VALUES (?,?)", (row["id"], row["public_before_hold"]))
