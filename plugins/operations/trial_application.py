"""A one-day trial needs both the cited assignment and a decision about the published work."""
from dataclasses import dataclass
import json

from . import operator_memory, platform_checks, trial_attribution, trial_basis, trial_handoffs
from .business_run import active
from .learning import account_scope
from .operator_memory import identity
from .policy import now_iso
from .store import encoded
from .web_control import scope_account

STALE = "试验、作品或账号已变化，请刷新后核对实际采用情况"
FIELDS = {"action", "epoch", "target_topic", "revision", "choice", "version"}


@dataclass(frozen=True)
class Evidence:
    row: dict
    basis: dict
    author: str
    stamp: str
    state: str


def _original(db, scope, row, revision):
    if row["revision"] == revision:
        return row
    # Reviews change the experience revision. Match the original experiment,
    # not a replacement with the same wording or a later assignment.
    past = db.execute("""SELECT data FROM directory.resources
                         WHERE business_id=? AND kind='experience_version' AND id=?""",
                      (scope["business_id"], row["id"] + ":" + str(revision))).fetchone()
    return json.loads(past[0]) if past else {}


def _assigned(db, scope, draft, refs):
    if not refs or not refs.get("task") or not draft.get("run_id"):
        return
    result = db.execute("""SELECT e.data FROM directory.resources e
        JOIN operator_tasks t ON t.id=json_extract(e.data,'$.trial_task_id')
        JOIN runs r ON r.day=t.day AND r.stage=t.stage AND r.slot=t.slot
        WHERE e.business_id=? AND e.kind='experience' AND json_extract(e.data,'$.topic_id')=?
          AND t.id=? AND t.stage='trial' AND r.id=? AND r.state='completed' AND t.day=?
          AND json_extract(e.data,'$.trial_epoch')=t.epoch""",
        (scope["business_id"], scope["id"], refs["task"], draft["run_id"], draft["day"])).fetchone()
    if not result:
        return
    row = json.loads(result[0])
    revision = refs["experience"].get(row["id"])
    if not revision or not row.get("experiment") or row["status"] not in ("observing", "adopted"):
        return
    prior = _original(db, scope, row, revision)
    # A preference decision clears trial_day without changing the publication.
    # Only the cited version can prove which day the experiment ran.
    if prior.get("revision") != revision or prior.get("trial_day") != draft["day"]:
        return
    if row.get("trial_day") not in (None, draft["day"]):
        return
    fields = ("trial_task_id", "trial_epoch", "experiment", "statement", "platform", "topic_id")
    if all(prior.get(k) == row.get(k) for k in fields):
        return row


def link(db, scope, key, draft, receipt, basis):
    if (draft.get("content_id") or draft.get("restored_trial") or draft.get("debug_id")
            or receipt.get("origin") != "operator" or receipt.get("after_handoff")
            or receipt.get("content_id") != key or receipt.get("platform") != draft["platform"]
            or receipt.get("candidate_id") != draft["candidate_id"]):
        return
    author = receipt.get("account_id")
    if not author or draft.get("account") not in ("人工发布", author):
        return
    refs = trial_basis.bound(scope, key, draft, basis)
    row = _assigned(db, scope, draft, refs)
    if not row or row.get("platform") not in ("", draft["platform"]) or not account_scope.matches(row, author):
        return
    stamp = identity("trial-application", basis["binding"], row["id"], author, receipt.get("publication_key"),
                     receipt.get("url"), receipt.get("day"), receipt.get("reported_at"))
    saved = basis.get("application", {})
    state = saved["state"] if saved.get("stamp") == stamp else "pending"
    return Evidence(row, basis, author, stamp, state)


def _permission(store, db, draft, candidate, receipt, evidence):
    if (not trial_handoffs.live(draft, candidate) or evidence.row.get("unverified_metric")
            or trial_attribution.issues(receipt.get("web_check", {}))):
        return None
    if draft["account"] == "人工发布":
        return "manual"
    if account_scope.current(db, store.scope, draft["platform"]) == evidence.author:
        return platform_checks.binding(store, db, draft["platform"])


def describe(store, db, draft, candidate, receipt, evidence):
    from .session_authority import revision

    permission = _permission(store, db, draft, candidate, receipt, evidence)
    experiment = evidence.row["experiment"]
    stamp = identity(evidence.stamp, evidence.basis.get("application"), evidence.row["revision"],
                     store.scope["run_epoch"], candidate.get("revision"), receipt["revision"],
                     revision(db, "binding", store.scope["business_id"]), permission)
    return dict(version=stamp, state=evidence.state, can_confirm=bool(permission),
                variable=experiment["variable"], metric=experiment["metric"])


def _retire(db, scope, row):
    if not row.get("observations"):
        return
    # Preserve old comparisons in experience_version, never reactivate them
    # merely because someone later confirms the change again.
    row.update(observations=[], comparisons=[], guidance="observe", metric_ids=[], conclusion="",
               outcome="采用情况已调整，待重新验证", revision=row["revision"] + 1)
    operator_memory.save(db, scope["business_id"], "experience", row)


def decide(store, db, key, body):
    scope = store.scope
    if (body.keys() != FIELDS or type(body["epoch"]) is not int or body["epoch"] != scope["run_epoch"]
            or body["target_topic"] != scope["id"] or type(body["revision"]) is not int
            or not active(store, db) or scope_account(store, db) != scope["account"]):
        raise ValueError(STALE)
    source = db.execute("""SELECT d.data,p.data,b.data FROM objects d
        JOIN objects p ON p.kind='platform_receipt' AND p.id='receipt:'||d.id
        JOIN objects b ON b.kind='trial_basis' AND b.id='trial-basis:'||d.id
        WHERE d.kind='platform_draft' AND d.id=?""", (key,)).fetchone()
    if not source:
        raise ValueError(STALE)
    draft, receipt, basis = map(json.loads, source)
    evidence = link(db, scope, key, draft, receipt, basis)
    if not evidence or receipt["revision"] != body["revision"]:
        raise ValueError(STALE)
    candidate = trial_handoffs.candidate(store, db, draft)
    view = describe(store, db, draft, candidate, receipt, evidence)
    choice = body["choice"]
    if (view["version"] != body["version"] or choice == evidence.state
            or choice not in ("applied", "skipped", "withdrawn")
            or (choice == "withdrawn" and evidence.state not in ("applied", "skipped"))
            or (choice != "withdrawn" and not view["can_confirm"])):
        raise ValueError(STALE)
    sequence = basis.get("application", {}).get("sequence", 0) + 1
    basis["application"] = dict(state=choice, stamp=evidence.stamp, sequence=sequence, at=now_iso())
    db.execute("UPDATE objects SET data=? WHERE kind='trial_basis' AND id=?",
               (encoded(basis), "trial-basis:" + key))
    _retire(db, scope, evidence.row)
    trial_attribution.advance_generation(db, scope["business_id"])
    store.write_event(db, "trial_application", dict(content_id=key, experience_id=evidence.row["id"],
                      state=choice, sequence=sequence, previous=evidence.state))
    return {"state": choice}


def reviewable(db, scope, row):
    """Old clients can have recorded comparisons without an adoption decision."""
    task = row.get("trial_task_id")
    if not task:
        return True
    records = db.execute("""SELECT d.id,d.data,p.data,b.data FROM operator_tasks t
        JOIN runs r ON t.slot=r.slot AND t.day=r.day AND t.stage=r.stage
        JOIN objects d ON d.kind='platform_draft' AND json_extract(d.data,'$.run_id')=r.id
        LEFT JOIN objects p ON p.kind='platform_receipt' AND p.id='receipt:'||d.id
        LEFT JOIN objects b ON b.kind='trial_basis' AND b.id='trial-basis:'||d.id
        WHERE t.id=? AND t.stage='trial' AND json_extract(d.data,'$.content_id') IS NULL""", (task,))
    for key, raw, publication, basis in records:
        if not publication or not basis:
            return False
        receipt = json.loads(publication)
        evidence = link(db, scope, key, json.loads(raw), receipt, json.loads(basis))
        if (not evidence or evidence.row["id"] != row["id"] or evidence.state != "applied"
                or trial_attribution.issues(receipt.get("web_check", {}))):
            return False
    return True
