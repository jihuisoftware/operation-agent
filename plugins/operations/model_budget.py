"""Keep debug and information collection receipts outside normal-run quotas."""
import json
from math import inf

from .run_scope import belongs, runs_for_batch


def quota_exempt(store, role=None):
    return role == 'research' or bool(getattr(store, 'debug_id', None))


def remaining_calls(store, policy, day, *, role=None):
    """Only a run allowance is denominated in calls; token headroom cannot predict their cost."""
    from .model_budget_ledger import TokenBudgetReached, budget_days, running_stage
    if quota_exempt(store, role):
        return inf
    with store.connection() as db:
        if not running_stage(store, db):
            try:
                budget_days(store, db, policy, enforce=True)
            except TokenBudgetReached:
                return 0
        return remaining_batch_calls(store, day, db)


def remaining_batch_calls(store, day, db):
    if quota_exempt(store):
        return inf
    allowance = (store.run_options or {}).get('model_calls')
    if type(allowance) is not int or allowance < 0:
        return inf
    rows = [json.loads(row[0]) for row in db.execute(
        "SELECT data FROM events WHERE kind IN ('model_call','agent_followups') AND json_extract(data,'$.day')=? "
        "AND COALESCE(json_extract(data,'$.quota_exempt'),0)!=1", (day,))]
    batch = store.manual_run_id
    if batch:
        ids = {row['id'] for row in runs_for_batch(db, day, batch)}
        used = sum(row.get('count', 1) for row in rows if belongs(row, batch, ids))
    else:
        used = sum(row.get('count', 1) for row in rows if row.get('run_id') == store.current_run_id)
    return max(0, allowance - used)
