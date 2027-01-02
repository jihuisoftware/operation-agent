"""Operator trial readings with an explicit observation day and a read-only recovery query."""
from datetime import UTC, date, datetime
import json
from math import isfinite
from zoneinfo import ZoneInfo

from . import metric_samples, trial_byline, trial_publication
from .manual_platforms import private_link
from .metric_basis import duration, publication_key
from .operator_memory import identity
from .policy import now_iso
from .store import encoded

FIELDS = trial_publication.CHECK | {"revision", "day", "name", "value", "definition", "unit", "window_hours",
                                    "surface", "clock", "clock_day", "clock_zone"}
READING = ("day", "name", "value", "definition", "unit", "window_hours", "surface", "observed_at", "observation_timezone",
           "content_id", "account_id", "platform", "publication_key", "candidate_id", "topic_id")
STALE = "原作品、试运营或观察时区已变化，请刷新后核对读数"


def _publication(receipt):
    return [receipt.get(k) for k in ("content_id", "candidate_id", "platform", "account_id", "publication_key",
                                     "url", "reported_at", "day", "publication_timezone")]


def review(store, db, key, draft, candidate, receipt, today, zone):
    base = trial_publication.review(store, db, key, draft, candidate, {}, today, zone)
    return {**base, "version": identity("trial-sample", base["version"], receipt["revision"], _publication(receipt))}


def _time(body, receipt, zone):
    if body["surface"] == "":
        if any(body[k] != "" for k in ("clock", "clock_day", "clock_zone")):
            raise ValueError("只记日期时请勿填写采样时刻")
        return {}
    if body["surface"] not in ("web", "app"):
        raise ValueError("请核对采样端")
    metric_samples.calendar_day(body["clock_day"])
    stamp = metric_samples.local_minute(body["clock_day"], body["clock"], body["clock_zone"])
    try:
        actual = stamp.astimezone(ZoneInfo(zone)).date().isoformat()
        original = stamp.astimezone(ZoneInfo(trial_byline.declared_zone(receipt) or zone)).date().isoformat()
    except OverflowError as exc:
        raise ValueError("采样时间超出可用范围") from exc
    if actual != body["day"]:
        raise ValueError(f"该采样时刻在主题时区是 {actual}，请核对观察日期")
    if original < receipt["day"]:
        raise ValueError("采样时刻早于登记的实际发布日期")
    if stamp > datetime.now(UTC):
        raise ValueError("采样时刻不能晚于现在")
    return metric_samples.fields({"surface": body["surface"], "observed_at": stamp.isoformat()})


def _validate(store, db, key, draft, candidate, receipt, body, today, zone, account):
    fields = FIELDS | {"account_id"} if "account_id" in body else FIELDS
    trial_publication.validate_request(store, db, body, fields)
    if (type(body["revision"]) is not int or receipt.get("after_handoff")
            or body["report_version"] != review(store, db, key, draft, candidate, receipt, today, zone)["version"]):
        raise ValueError(STALE)
    if not account or private_link(account) or "://" in account:
        raise ValueError("请核对实际发布账号")
    if not all(isinstance(body[k], str) for k in ("name", "definition", "unit")):
        raise ValueError("请填写指标名称、单位和统计口径")
    metric_samples.calendar_day(body["day"])
    if body["window_hours"] is None:
        raise ValueError("请填写观察时长")
    return _time(body, receipt, zone)


def _reading(body, day, receipt, observed):
    fields = {k: str(body.get(k) or "").strip() for k in ("name", "definition", "unit")}
    if not fields["name"] or not fields["definition"] or any(len(v) > 200 for v in fields.values()):
        raise ValueError("请填写指标名称与统计口径，每项不超过 200 字")
    observed_day = date.fromisoformat(body["day"]).isoformat()
    if not receipt["day"] <= observed_day <= day:
        raise ValueError("请填写登记发布日至今天之间的观察日期")
    value = reading_value(body["value"], bound=body["action"] == "sample")
    return {**fields, **observed, "value": value, "day": observed_day,
            "window_hours": duration(body.get("window_hours"))}


def reading_value(raw, *, bound=True):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("请填写有效读数，没有读数时请勿填零") from exc
    if not isfinite(value) or isinstance(raw, bool) or (bound and abs(value) >= 2**53):
        raise ValueError("指标必须是有效数值")
    return value


def _metric_id(key, sample):
    dimensions = [key, sample["day"], sample["name"], sample["definition"], sample["unit"]]
    if sample["window_hours"] is not None:
        dimensions.append(sample["window_hours"])
    if sample.get("observed_at"):
        dimensions.extend([sample.get("surface"), sample["observed_at"]])
    return "metric:" + identity(*dimensions)


def _request_key(store, body):
    scope = store.scope
    return "trial-sample:" + identity(scope["business_id"], scope["id"], scope["account"], body["report_id"])


def _proof(key, draft, receipt, body, metric):
    digest = identity(key, draft, _publication(receipt), body["report_version"], [metric.get(k) for k in READING])
    if body["action"] in ("correct_sample", "correct_sample_status"):
        return identity("trial-correction", digest)
    return digest


def remember(store, db, key, draft, receipt, body, metric, ident):
    proof = {"metric": ident, "digest": _proof(key, draft, receipt, body, metric)}
    if not db.execute("INSERT OR IGNORE INTO objects VALUES (?,'trial_sample_receipt',?,?)",
                      (_request_key(store, body), encoded(proof), now_iso())).rowcount:
        raise ValueError("本次指标登记已有回执，请刷新后核对")


def append(store, db, key, draft, candidate, receipt, body, today, zone, account):
    from .metric_corrections import retire_advice

    dated = body["action"] == "sample"
    if dated:
        observed = _validate(store, db, key, draft, candidate, receipt, body, today, zone, account)
    else:
        if {"report_version", "report_id", "clock", "clock_day", "clock_zone"}.intersection(body):
            raise ValueError(STALE)
        observed = metric_samples.fields(body)
    sample = _reading(body, today, receipt, observed)
    if dated:
        sample["observation_timezone"] = zone
    receipt["account_id"] = account
    ident = _metric_id(key, sample)
    metric = {**sample, "source": receipt["url"], "publication_key": publication_key(receipt["url"]),
              "platform": draft["platform"], "content_id": key, "candidate_id": draft["candidate_id"],
              "account_id": account, "topic_id": store.scope["id"], "origin": "operator"}
    if not db.execute("INSERT OR IGNORE INTO objects VALUES (?,'metric',?,?)",
                      (ident, encoded(metric), now_iso())).rowcount:
        raise ValueError("同一稿件已有该口径、时长和采样时刻的记录")
    if dated:
        remember(store, db, key, draft, receipt, body, metric, ident)
    retire_advice(store, db, metric, ident)
    receipt["measurements"].append({**sample, "id": ident})


def status(store, key, body):
    with store.connection() as db:
        db.execute("BEGIN")
        trial_publication.validate_request(store, db, body, trial_publication.CHECK)
        result = db.execute("""SELECT s.data,d.data,r.data,m.data FROM objects s
                            LEFT JOIN objects d ON d.kind='platform_draft' AND d.id=?
                            LEFT JOIN objects r ON r.kind='platform_receipt' AND r.id='receipt:'||d.id
                            LEFT JOIN objects m ON m.kind='metric' AND m.id=json_extract(s.data,'$.metric')
                            WHERE s.kind='trial_sample_receipt' AND s.id=?""", (key, _request_key(store, body))).fetchone()
        if not result:
            return {"state": "unconfirmed"}
        if not all(result):
            return {"state": "conflict"}
        proof, draft, receipt, metric = map(json.loads, result)
        matches = proof["digest"] == _proof(key, draft, receipt, body, metric) and any(
            item.get("id") == proof["metric"] for item in receipt["measurements"]
        )
        return {"state": "recorded" if matches else "conflict"}
