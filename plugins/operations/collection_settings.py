"""A focused editor for the owning topic's daily source-read allowance."""
import json

from .collection_ledger import budget
from .policy import local_day, now_iso

GUARD = "collection_request_guard"


def request_guard(db):
    row = db.execute("SELECT data FROM objects WHERE kind=? AND id=?", (GUARD, GUARD)).fetchone()
    return json.loads(row[0]) if row else {"limit": None, "revision": 0}


def save_guard(store, body):
    """Keep this local cost setting independent of the plan and queued submissions."""
    limit, revision = body.get("limit"), body.get("revision")
    if set(body) != {"limit", "revision"} or type(revision) is not int or revision < 0:
        raise ValueError("采集请求设置无效，请重新读取")
    if limit is not None and (type(limit) is not int or not (limit == 0 or 2 <= limit <= 100)):
        raise ValueError("请选择不限次数、仅常规采集，或输入 2 至 100 的整数")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if request_guard(db)["revision"] != revision:
            raise ValueError("采集请求上限已变化，请重新读取")
        data = {"revision": revision + 1, "limit": limit}
        db.execute("INSERT OR REPLACE INTO objects VALUES (?,?,?,?)", (GUARD, GUARD, json.dumps(data), now_iso()))
    return data


def read(store):
    version, policy = store.policy()
    with store.connection() as db:
        guard = request_guard(db)
    day = local_day(policy)
    used = budget(store, day)
    shared_limit, shared_used, shared_day = None, None, None
    if store.workspace:
        with store.connection() as db:
            limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
            shared_limit = limits['source']
            shared_day = local_day({'timezone': limits.get('_timezone', 'Asia/Shanghai')})
            shared_used = db.execute("SELECT coalesce(sum(amount),0) FROM directory.charges WHERE day=? AND kind='source' AND account_id=''", (shared_day,)).fetchone()[0]
    remaining = max(0, policy['limits']['source'] - used)
    if shared_limit is not None:
        remaining = min(remaining, max(0, shared_limit - shared_used))
    return {'version': version, 'limit': policy['limits']['source'], 'day': day, 'used': used, 'request_guard': guard,
            'shared_limit': shared_limit, 'shared_used': shared_used, 'shared_day': shared_day, 'remaining': remaining}


def save(store, body):
    value = body.get('limit')
    version = body.get('version')
    if type(value) is not int or not 100 <= value <= 10_000:
        raise ValueError('每日采集上限必须为100到10000之间的整数')
    if type(version) is not int or version < 0:
        raise ValueError('设置版本无效，请重新读取')
    _, policy = store.policy()
    store.configure({**policy, 'limits': {**policy['limits'], 'source': value}}, version)
    return read(store)
