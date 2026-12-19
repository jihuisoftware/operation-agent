"""Profile-scoped, persistent authentication failures for operations model calls."""

from datetime import datetime, UTC
import hashlib
import json
import time
import uuid

from .model_budget_ledger import prefix
from .model_errors import ModelServiceUnavailable

SCHEMA = """CREATE TABLE IF NOT EXISTS {prefix}model_auth_state(
    route TEXT PRIMARY KEY, lane TEXT NOT NULL, generation TEXT NOT NULL, blocked INTEGER NOT NULL,
    changed TEXT NOT NULL, probe_until REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS {prefix}model_auth_runs(run_id TEXT PRIMARY KEY,route TEXT NOT NULL)"""


def route_key(lane):
    from agent.auxiliary_client import (
        _main_route_target,
        _normalize_main_runtime,
        _resolve_task_provider_model,
    )
    from agent.auxiliary_task_config import _get_auxiliary_task_config
    from hermes_cli.config import load_config

    task = "vision" if lane == "vision" else None
    provider, model, url, _, mode = _resolve_task_provider_model(task)
    main = (
        _main_route_target(_normalize_main_runtime(None), task)
        if provider in ("auto", "", None)
        else None
    )
    config = load_config()
    main_config = config.get("model") or {}
    explicit = _get_auxiliary_task_config(task) if task else {}
    # Hash route selectors only. Rotating the key for this route still requires a successful probe.
    providers = config.get("providers") or {}
    named = (
        providers.get(provider if not main else main[0], {})
        if isinstance(providers, dict)
        else {}
    )
    fallback = [
        [item.get(field) for field in ("model", "provider", "base_url", "api_mode")]
        if isinstance(item, dict)
        else str(item)
        for item in explicit.get("fallback_chain") or []
    ]
    key = [
        main[0] if main else provider,
        model or (main[1] if main else ""),
        url or (main[2] if main else ""),
        mode or (main[4] if main else ""),
        named.get("base_url") if isinstance(named, dict) else "",
        main_config.get("base_url") if main and isinstance(main_config, dict) else "",
        lane if explicit.get("api_key") or explicit.get("key_env") else "",
        fallback,
    ]
    return hashlib.sha256(
        json.dumps(key, sort_keys=True, default=str).encode()
    ).hexdigest()


def remember_run(store, db, key):
    if store.current_run_id:
        db.execute(
            f"INSERT OR REPLACE INTO {prefix(store)}model_auth_runs VALUES (?,?)",
            (store.current_run_id, key),
        )


def released_run(store, db, run_id):
    table = prefix(store)
    return (
        db.execute(
            f"""SELECT 1 FROM {table}model_auth_runs r JOIN {table}model_auth_state s
        ON s.route=r.route WHERE r.run_id=? AND s.blocked=0""",
            (run_id,),
        ).fetchone()
        is not None
    )


def guard(store, lane, probe=None, *, route=None):
    key = route if route is not None else route_key(lane)
    with store.connection() as db:
        row = db.execute(
            f"SELECT generation,blocked FROM {prefix(store)}model_auth_state WHERE route=?",
            (key,),
        ).fetchone()
        if row and row["blocked"] and probe is None:
            remember_run(store, db, key)
    generation = row["generation"] if row else ""
    if probe is not None and probe != (key, generation):
        raise ValueError("模型配置已变化，请刷新后验证")
    if row and row["blocked"] and probe is None:
        raise ModelServiceUnavailable("模型凭据不可用，请在今日任务中验证并继续")
    return key, generation


def rejected(exc):
    return (
        getattr(exc, "status_code", None) == 401
        or getattr(getattr(exc, "response", None), "status_code", None) == 401
    )


class AuthenticationRefused(ModelServiceUnavailable):
    """The model transport rejected this request before returning a completion."""


def request(store, lane, stamp, send, **kwargs):
    try:
        return send(**kwargs)
    except Exception as exc:
        if not rejected(exc):
            raise
        block(store, lane, stamp)
        raise AuthenticationRefused("模型鉴权失败（401），已暂停此配置") from None


def block(store, lane, stamp):
    key, generation = stamp
    with store.connection() as db:
        remember_run(store, db, key)
        db.execute(
            f"""INSERT INTO {prefix(store)}model_auth_state VALUES (?,?,?,1,?,0)
            ON CONFLICT(route) DO UPDATE SET generation=excluded.generation,blocked=1,lane=excluded.lane,
            changed=excluded.changed,probe_until=0 WHERE generation=?""",
            (key, lane, uuid.uuid4().hex, datetime.now(UTC).isoformat(), generation),
        )


def active(store, db):
    rows = db.execute(
        f"SELECT lane,route,changed FROM {prefix(store)}model_auth_state WHERE blocked=1 ORDER BY changed DESC"
    )
    keys = {}
    for original_lane, key, at in rows:
        for lane in (original_lane, "text", "vision"):
            if lane not in keys:
                keys[lane] = route_key(lane)
            if keys[lane] == key:
                return {
                    "kind": "verify_model",
                    "stage": "",
                    "detail": "模型鉴权失败，相关模型请求已暂停",
                    "at": at,
                    "lane": lane,
                }
    return None


def verified_since(store, db, at):
    rows = db.execute(
        f"""SELECT route,lane FROM {prefix(store)}model_auth_state
        WHERE blocked=0 AND julianday(changed)>=julianday(?)""",
        (at,),
    )
    return any(key == route_key(lane) for key, lane in rows)


def verify(store, lane, version):
    from .model import generate
    from .policy import local_day

    if lane not in ("text", "vision"):
        raise ValueError("未知模型配置")
    current, policy = store.policy()
    if current != version:
        raise ValueError("计划已变化，请刷新")
    key = route_key(lane)
    table = prefix(store) + "model_auth_state"
    generation = uuid.uuid4().hex
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            lane == "text"
            and not db.execute(
                f"SELECT 1 FROM {table} WHERE route=? AND blocked=1", (key,)
            ).fetchone()
        ):
            from .topic_summary import current_blocker

            legacy = current_blocker(store, db, policy, datetime.now(UTC))
            if legacy and legacy["kind"] == "providers":
                db.execute(
                    f"""INSERT INTO {table} VALUES (?,?,?,1,?,0)
                    ON CONFLICT(route) DO UPDATE SET blocked=1, generation=excluded.generation""",
                    (key, lane, generation, datetime.now(UTC).isoformat()),
                )
        got = db.execute(
            f"""UPDATE {table} SET generation=?,probe_until=? WHERE route=? AND blocked=1 AND probe_until<?""",
            (generation, time.time() + 480, key, time.time()),
        ).rowcount
    if not got:
        raise ValueError("当前配置无需验证或正在验证，请刷新")
    try:
        result = generate(
            store,
            policy,
            local_day(policy),
            '只返回 {"ok":true}。',
            {},
            manual=True,
            probe=(key, generation),
            lane=lane,
        )
        if route_key(lane) != key:
            raise ValueError("验证期间配置已变化，请刷新")
        if result.get("ok") is not True:
            raise ValueError("模型未返回有效验证结果")
        with store.connection() as db:
            if not db.execute(
                f"UPDATE {table} SET blocked=0,generation=?,changed=?,probe_until=0 WHERE route=? AND generation=?",
                (uuid.uuid4().hex, datetime.now(UTC).isoformat(), key, generation),
            ).rowcount:
                raise ValueError("验证期间状态已变化，请刷新")
    finally:
        with store.connection() as db:
            db.execute(
                f"UPDATE {table} SET probe_until=0 WHERE route=? AND generation=?",
                (key, generation),
            )
    return {"detail": "模型验证成功，已恢复该配置的运营模型请求"}
