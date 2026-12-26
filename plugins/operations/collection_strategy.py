"""Topic-local collection plans. Keep ownership checks inside short SQLite transactions."""
import json
import time
from uuid import uuid4

from .collection_ledger import check_persisted, write


def _read(db, key):
    row = db.execute("SELECT data FROM objects WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def _cooldowns(cache, now):
    return {key: until for key, until in cache.get("cooldown", {}).items() if until > now}


def acquire(store, policy, key, rubric, seconds, *, allow_model):
    # A second window may have finished while we were loading history and language.
    # Inspect its plan in the transaction that decides whether to start a paid turn.
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if allow_model else "BEGIN")
        check_persisted(db, policy)
        now = time.time()
        cache = _read(db, key)
        cooldown = _cooldowns(cache, now)
        if cache.get("rubric") != rubric:
            cache = {"rubric": rubric}
        cache["cooldown"] = cooldown
        cache["scores"] = {k: v for k, v in cache.get("scores", {}).items() if v[1] > now}
        if cache.get("until", 0) > now:
            return cache, None
        cache.pop("plan", None)
        lease = key + ":lease"
        if not allow_model or _read(db, lease).get("expires", 0) > now:
            return cache, None
        token = uuid4().hex
        write(store, db, "collection_strategy_lease", lease, {"expires": now + seconds, "token": token})
        return cache, token


def current(db, key, token):
    lease = _read(db, key + ":lease")
    return bool(token and lease.get("token") == token and lease["expires"] > time.time())


def publish(store, policy, key, token, cache, plan, scores, lifetime):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        check_persisted(db, policy)
        if not current(db, key, token):
            return False
        now = time.time()
        # A failed read in another window may have extended a cooldown during scoring.
        cache.update(plan=plan, until=now + lifetime, cooldown=_cooldowns(_read(db, key), now))
        cache["scores"] = {k: v for k, v in {**cache["scores"], **scores}.items() if v[1] > now}
        write(store, db, "collection_strategy", key, cache)
        return True


def defer(store, db, key, address, delay):
    # Called inside the same transaction as the failed read, before another
    # window can claim this URL. A timeout cannot shorten an earlier 404.
    now = time.time()
    cache = _read(db, key)
    cooldown = _cooldowns(cache, now)
    cooldown[address] = max(cooldown.get(address, 0), now + delay)
    write(store, db, "collection_strategy", key, {**cache, "cooldown": cooldown})


def available(db, key, address, candidate, score, deadline):
    # Recheck only this URL and candidate at the read reservation boundary.
    cooldown, actual, until = db.execute(
        """SELECT json_extract(data,?),json_extract(data,?),json_extract(data,'$.until')
           FROM objects WHERE id=?""",
        (f'$.cooldown."{address}"', f'$.scores."{candidate}"', key)).fetchone() or (None, None, None)
    now = time.time()
    if cooldown and cooldown > now:
        return False
    if deadline is not None and (deadline != until or deadline <= now):
        return False
    if score is None:
        return actual is None or json.loads(actual)[1] <= now
    return bool(actual and json.loads(actual) == score and score[1] > now)
