"""Explicitly replace an operator-entered value. Dates, scope and sampling precision stay fixed."""
import json

from . import metric_basis, metric_corrections, trial_attribution, trial_publication, trial_samples
from .operator_memory import identity
from .policy import now_iso
from .store import encoded

FIELDS = trial_publication.CHECK | {"revision", "metric_id", "value", "confirmed"}
STALE = "原读数、作品或登记范围已变化，请刷新后核对"
SAMPLE = ("name", "day", "value", "unit", "definition", "window_hours", "surface", "observed_at", "observation_timezone")


def _matches(store, key, receipt, item, metric):
    return (metric.get("origin") == "operator" and metric.get("content_id") == key
            and metric.get("topic_id") == store.scope["id"] and metric_basis.basis(metric) is not None
            and metric.get("source") == receipt.get("url") and metric_basis.numeric(metric.get("value"))
            and all(metric.get(k) == receipt.get(k) for k in ("platform", "candidate_id", "account_id", "publication_key"))
            and all(metric.get(k) == item.get(k) for k in SAMPLE))


def _entries(store, db, key, draft, receipt, version):
    if (receipt.get("after_handoff") or not receipt.get("account_id") or receipt.get("content_id") != key
            or receipt.get("origin") != "operator" or draft.get("account") not in ("人工发布", receipt["account_id"])
            or any(draft.get(k) != receipt.get(k) for k in ("platform", "candidate_id"))):
        return
    items = {item["id"]: item for item in receipt["measurements"]}
    if not items:
        return
    rows = db.execute("""SELECT id,data FROM objects WHERE kind='metric'
                       AND id IN (SELECT value FROM json_each(?)) AND """ + trial_attribution.ELIGIBLE,
                      (encoded(list(items)),))
    for ident, raw in rows:
        metric = json.loads(raw)
        item = items[ident]
        if _matches(store, key, receipt, item, metric):
            yield item, metric, identity("trial-correction", version, item, metric)


def review(store, db, key, draft, candidate, receipt, today, zone):
    view = trial_samples.review(store, db, key, draft, candidate, receipt, today, zone)
    view["corrections"] = {item["id"]: token for item, _, token in _entries(store, db, key, draft, receipt, view["version"])}
    return view


def correct(store, db, key, draft, candidate, receipt, body, today, zone):
    trial_publication.validate_request(store, db, body, FIELDS)
    if type(body["revision"]) is not int or body["confirmed"] != "yes":
        raise ValueError("请先核对原读数和更正后的数值")
    version = trial_samples.review(store, db, key, draft, candidate, receipt, today, zone)["version"]
    entry = next(((item, metric) for item, metric, stamp in _entries(store, db, key, draft, receipt, version)
                  if item["id"] == body["metric_id"] and stamp == body["report_version"]), None)
    if not entry:
        raise ValueError(STALE)
    item, previous = entry
    value = trial_samples.reading_value(body["value"])
    if value == previous["value"]:
        raise ValueError("更正值与原读数相同，无需保存")

    # Keep the old ID occupied so even a downgraded client cannot reinsert the original sample.
    original = item["id"]
    replacement = "metric:" + identity("corrected-trial", key, original, body["report_version"], value)
    metric = {**previous, "value": value}
    db.execute("UPDATE objects SET kind='retired_trial_metric' WHERE id=? AND kind='metric'", (original,))
    db.execute("""INSERT INTO objects SELECT ?, 'metric', ?, created FROM objects
                  WHERE id=? AND kind='retired_trial_metric'""", (replacement, encoded(metric), original))
    trial_samples.remember(store, db, key, draft, receipt, body, metric, replacement)
    metric_corrections.retire_advice(store, db, metric, replacement, previous={**previous, "id": original})
    trial_attribution.retire_findings(store, db, {original}, "试运营读数已更正，原判断已停用")
    item.setdefault("corrections", []).append({"before": previous["value"], "after": value, "at": now_iso()})
    item.update(id=replacement, value=value)
