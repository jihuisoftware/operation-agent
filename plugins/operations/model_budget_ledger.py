"""Durable token receipts and in-flight reservations across all topics in a Profile."""
from datetime import datetime
import json
import sqlite3
from zoneinfo import ZoneInfo

from .storage_locks import lock_wait

SCHEMA = '''
CREATE TABLE IF NOT EXISTS {prefix}model_budget_usage (
 id TEXT PRIMARY KEY, topic_id TEXT NOT NULL, day TEXT NOT NULL, profile_day TEXT NOT NULL,
 state TEXT NOT NULL, tokens INTEGER NOT NULL DEFAULT 0, exempt INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS {prefix}model_budget_day ON model_budget_usage(profile_day,topic_id,day);
CREATE TABLE IF NOT EXISTS {prefix}model_budget_imports (topic_id TEXT PRIMARY KEY);
'''


def prefix(store):
    return 'directory.' if store.workspace else ''


def topic_id(store):
    return store.scope['id'] if store.scope else ''


def known_tokens(usage):
    if hasattr(usage, 'model_dump'):
        usage = usage.model_dump()
    if not isinstance(usage, dict):
        return None
    for input_key, output_key in (('prompt_tokens', 'completion_tokens'), ('input_tokens', 'output_tokens')):
        if all(type(usage.get(key)) is int and usage[key] >= 0 for key in (input_key, output_key)):
            total = usage[input_key] + usage[output_key]
            if input_key == 'input_tokens':
                cached = [usage.get(key, 0) for key in ('cache_read_input_tokens', 'cache_creation_input_tokens')]
                if any(type(value) is not int or value < 0 for value in cached):
                    return None
                total += sum(cached)
            return total
    total = usage.get('total_tokens')
    return total if type(total) is int and total >= 0 else None


def initialize(store, db):
    from hermes_constants import get_hermes_home
    # A late callback may run under another active Profile. Pin this Store's ledger now.
    if store.usage_db_path is None:
        store.usage_db_path = get_hermes_home() / "state.db"
    name = prefix(store)
    with db:
        from .storage_schema import ready
        from .model_budget_recovery import OWNER_SCHEMA
        from .model_budget_receipts import SCHEMA as RECEIPT_SCHEMA
        from .model_auth import SCHEMA as AUTH_SCHEMA
        schema = (SCHEMA + OWNER_SCHEMA + RECEIPT_SCHEMA + AUTH_SCHEMA).format(prefix=name)
        if not ready(db, schema, 'directory' if store.workspace else 'main'):
            db.executescript(schema)
        imported = {row[0] for row in db.execute(f'SELECT topic_id FROM {name}model_budget_imports')}
        timezone = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0]).get('_timezone', 'Asia/Shanghai') if store.workspace else store.policy()[1]['timezone']
        topics = [(topic_id(store), store.path)]
        if store.workspace:
            topics = [(row['id'], store.workspace.root / row['file']) for row in db.execute('SELECT id,file FROM directory.topics')]
    for identity, path in topics:
        if identity in imported or not path or not path.exists():
            continue
        rows = legacy_rows(path, identity, timezone)
        with db:
            db.executemany(f'INSERT OR IGNORE INTO {name}model_budget_usage VALUES (?,?,?,?,?,?,?)', rows)
            db.execute(f'INSERT OR IGNORE INTO {name}model_budget_imports VALUES (?)', (identity,))

    from .model_budget_recovery import recover
    recover(store, connection=db)


def legacy_rows(path, identity, timezone):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait())
    try:
        events = db.execute("SELECT id,at,kind,data FROM events WHERE kind IN ('model_call','usage') ORDER BY id").fetchall()
    finally:
        db.close()
    groups = {}
    for event_id, at, kind, raw in events:
        data = json.loads(raw)
        if data.get('budget_id') or data.get('quota_exempt'):
            continue
        group = groups.setdefault((data.get('day'), data.get('run_id')), {'model_call': [], 'usage': []})
        group[kind].append((event_id, at, data))
    rows = []
    for (day, _), group in groups.items():
        usages = [known_tokens(item[2].get('tokens')) for item in group['usage']]
        matched = len(usages) == len(group['model_call']) and all(value is not None for value in usages)
        for index, (event_id, at, _) in enumerate(group['model_call']):
            try:
                shared_day = datetime.fromisoformat(at).astimezone(ZoneInfo(timezone)).date().isoformat()
            except ValueError:
                shared_day = day
            tokens = usages[index] if matched else sum(value or 0 for value in usages) if index == 0 else 0
            rows.append((f'legacy:{identity}:{event_id}', identity, day, shared_day, 'confirmed' if matched else 'unknown', tokens, 0))
    return rows


def totals(store, db, day, *, profile=False):
    where, args = ('profile_day=?', [day]) if profile else ('topic_id=? AND day=?', [topic_id(store), day])
    row = db.execute(f"SELECT coalesce(sum(tokens),0),coalesce(sum(state='pending'),0),coalesce(sum(state='unknown'),0) FROM {prefix(store)}model_budget_usage WHERE exempt=0 AND {where}", args).fetchone()
    return {'tokens': row[0], 'pending': row[1], 'unknown': row[2]}


class TokenBudgetReached(ValueError):
    """The next operation can start once daily headroom is available."""


def running_stage(store, db):
    return bool(store.current_run_id) and db.execute(
        "SELECT 1 FROM runs WHERE id=? AND state='running'", (store.current_run_id,)
    ).fetchone() is not None


def check_limit(store, db, day, limit, *, profile=False):
    if limit is not None:
        tokens = totals(store, db, day, profile=profile)['tokens']
        if tokens >= limit:
            label = '全部主题共享' if profile else '当前主题'
            raise TokenBudgetReached(f'达到{label}每日 Token 预算（{tokens}/{limit}）')


def budget_days(store, db, policy, *, enforce):
    from .model_budget_settings import effective_topic_limit, profile_config
    from .policy import local_day

    # Delayed work can belong to an older plan. Charge the day it actually runs.
    now = getattr(store, 'execution_now', None)
    day = local_day(policy, now)
    if enforce:
        check_limit(store, db, day, effective_topic_limit(db, policy))
    if not store.workspace:
        return day, day
    limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    shared_day = local_day({'timezone': limits.get('_timezone', 'Asia/Shanghai')}, now)
    if enforce:
        check_limit(store, db, shared_day, profile_config(limits)['tokens'], profile=True)
    return day, shared_day


def admit_stage(store, db, stage):
    from .model_budget import quota_exempt
    from .policy import stored_policy
    if not quota_exempt(store, stage):
        policy = stored_policy(json.loads(db.execute('SELECT data FROM settings WHERE id=1').fetchone()[0]))
        budget_days(store, db, policy, enforce=True)


def reserve(store, db, policy, identity, exempt):
    day, shared_day = budget_days(store, db, policy, enforce=not exempt and not running_stage(store, db))
    db.execute(f'INSERT INTO {prefix(store)}model_budget_usage VALUES (?,?,?,?,?,0,?)',
               (identity, topic_id(store), day, shared_day, 'pending', int(exempt)))
    from .model_budget_recovery import own
    own(db, prefix(store), identity)


def marker(context):
    if not context:
        return 0
    from agent.token_ledger import connection
    with connection(context['path']) as db:
        return db.execute('SELECT coalesce(max(rowid),0) FROM token_usage_calls WHERE task_id=?', (context['task_id'],)).fetchone()[0]


def settle(store, identity, response, context, after, *, auth_refused=False):
    from .model_budget_receipts import MISMATCH, Receipt, apply, binding, price, read_runtime
    name = prefix(store)
    current = binding(store, context)
    with store.connection() as db:
        row = db.execute(f"""SELECT o.context,o.after_row FROM {name}model_budget_owners o
                            JOIN {name}model_budget_usage u ON u.id=o.id
                            WHERE o.id=? AND u.topic_id=?""", (identity, topic_id(store))).fetchone()
    if not row or row["after_row"] != after or binding(store, json.loads(row["context"] or "null")) != current:
        raise ValueError(MISMATCH)
    receipt = read_runtime(store, current, after, auth_refused=auth_refused)
    usage = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    if hasattr(usage, "model_dump"):
        usage = usage.model_dump()
    if not receipt.attempts:
        tokens = known_tokens(usage)
        receipt = Receipt(tokens or 0, tokens is not None or auth_refused)
    if receipt.complete:
        reason = "refused" if auth_refused else "confirmed"
    else:
        reason = "partial" if receipt.attempts > 1 else "missing"
    cost = price(response) if isinstance(response, dict) and "cost" in response else price(usage)
    apply(store, identity, topic_id(store), receipt, reason, cost=cost)
