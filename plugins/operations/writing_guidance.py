"""Bind the actual business guidance used by a writing proposal to its review."""
import json

from . import operator_experiments, operator_memory, platform_evidence, platform_summary, source_library
from .operator_targets import account_identity
from .policy import local_day


def _research(store, db, policy, platform, day):
    scope = store.scope
    row = db.execute("""SELECT id,data FROM directory.resources WHERE business_id=? AND kind='candidate'
                     AND json_extract(data,'$.topic_id')=? AND json_extract(data,'$.platform')=?
                     ORDER BY created DESC,id LIMIT 1""", (scope["business_id"], scope["id"], platform)).fetchone()
    if not row:
        return [], None
    candidate = platform_evidence.project(db, policy, day, json.loads(row["data"]))
    if not candidate.get("findings"):
        return [], None
    sources = source_library.available_sources(store, policy, day, include_history=True, db=db)
    findings = platform_summary.supported_findings(sources, policy, candidate, day)[:5]
    if not findings:
        return [], None
    cited = {finding["source_id"] for finding in findings}
    # A replacement can keep both the old URL and the source identifier.
    editions = {s["id"]: operator_memory.identity(s.get("title"), s["text"], s.get("day"))
                for s in sources if s["id"] in cited}
    return [f["text"][:240] for f in findings], (row["id"], candidate.get("revision"), findings, editions)


def _trials(store, db, platform, day):
    account = account_identity(db, store.scope["account"], platform)
    if not account:
        return [], []
    rows = operator_experiments.verified_trials(db, store.scope, day)
    items, refs = [], []
    for row, trial in zip(rows, operator_experiments.trial_inputs(rows), strict=True):
        if all(o.get("platform") == platform and o.get("account_id") == account for o in trial["observations"]):
            items.append({k: trial[k] for k in ("variable", "metric", "guidance")})
            refs.append((row["id"], row["revision"], trial["observations"]))
    return items, refs


def capture(store, db, policy, platform):
    if not store.workspace:
        return {}, None
    day = local_day(policy)
    query = "长期偏好 写作口吻 标题 受众反馈 封面 " + policy["topic"]
    choices = operator_memory.retrieve(store, day, query, platform=platform, db=db)
    used = [row for row in choices if not row["stale"]]
    findings, sources = _research(store, db, policy, platform, day)
    trials, observations = _trials(store, db, platform, day)
    fields = {"已采用经验": list(dict.fromkeys(row["statement"][:240] for row in used)),
              "平台研究": findings, "已验证试验": trials}
    # Identifiers, readings and source material must stay out of the model input.
    stamp = operator_memory.identity(fields, [(row["id"], row["revision"]) for row in used], sources, observations)
    return fields, stamp
