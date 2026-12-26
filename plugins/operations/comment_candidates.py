"""Read-only screening of one bounded public inventory before detail and model work."""
import json

from .execution import principals
from .workspace_inbox import claimed_elsewhere


def duplicate(reason, prior=None):
    result = {"state": "skipped", "reason": reason, "duplicate_target": True}
    if prior:
        result["prior_action_id"] = prior
    return result


def _local(db, account, targets, batch):
    # An explicit new batch may revisit a settled target. Never repeat its
    # own attempt or begin another while the outcome is unresolved.
    rows = db.execute("""SELECT id,json_extract(data,'$.target') AS note,
               state IN ('unknown','submitted','executing','queued') AS pending
        FROM actions WHERE kind='comment' AND json_extract(data,'$.account_id')=?
        AND json_extract(data,'$.target') IN (SELECT value FROM json_each(?))
        AND (? IS NULL OR pending OR json_extract(data,'$.manual_run_id')=?)
        ORDER BY pending,rowid""", (account, json.dumps(targets), batch, batch))
    return {row["note"]: duplicate("原评论仍待核对，请勿重复发送" if row["pending"] else
                                   "已有该账号的处理记录，请查看原评论", row["id"]) for row in rows}


def prior_notes(store, account, items):
    from .web_control import scope_account
    from .session_authority import STALE

    targets = list(dict.fromkeys(item["id"] for item in items))
    with store.connection() as db:
        db.execute("BEGIN")
        prior = _local(db, account, targets, store.manual_run_id or None)
        if not store.workspace:
            return prior
        slot = scope_account(store, db)
        if slot != store.scope["account"]:
            raise ValueError(STALE)
        for target in claimed_elsewhere(db, slot, store.scope["id"], "comment", targets):
            prior.setdefault(target, duplicate("该笔记已由共用账号的其他主题负责"))
        for target in targets:
            if target in prior:
                continue
            # Reuse the indexed, account-scoped admission rules. These checks
            # cannot replace their revalidation inside the reservation transaction.
            try:
                principals.check(db, slot, {"kind": "comment", "account_id": account, "target": target})
            except principals.ReservedEffect as exc:
                prior[target] = duplicate(str(exc))
        return prior
