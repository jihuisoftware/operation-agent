"""Setup readiness is independent of authorization and execution receipts."""
import json
from datetime import datetime, UTC

from .modules import TIMES, EXTERNAL
from .policy import local_day, now_iso


def web_held(db):
    return bool(web_block_reason(db))


def web_block_reason(db):
    from .web_control import block_reason
    return block_reason(db)


def takeover(store, worker, active, *, only_if_idle=False):
    from .store import encoded
    if not isinstance(worker, str) or not 1 <= len(worker) <= 128 or type(active) is not bool:
        raise ValueError('执行器或接管状态无效')
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if only_if_idle and browser_work_pending(store, db):
            return {'held': False, 'needs_confirmation': True}
        if store.workspace:
            from .workspace_broker import takeover as account_takeover
            account_takeover(store, db, worker, active)
            db.execute("DELETE FROM objects WHERE kind='web_hold'")
        else:
            from .web_control import legacy_holds
            if any(data['worker'] != worker for _, data in legacy_holds(db)):
                raise ValueError('另一执行窗口正在人工接管，请在该窗口结束接管')
            db.execute("DELETE FROM objects WHERE kind='web_hold'")
            if active:
                import time
                db.execute("INSERT OR REPLACE INTO objects VALUES (?, 'web_hold', ?, ?)",
                           ('web-hold:' + worker, encoded({'worker': worker, 'active': True, 'seen': time.time()}), now_iso()))
        if active:
            db.execute("UPDATE commands SET state='cancelled' WHERE state='queued'")
            db.execute("UPDATE actions SET state='cancelled' WHERE state='queued'")
            from .workspace_execution import sync_actions
            sync_actions(store, db)
    refresh(store)
    return {'held': active}


def _topic_pending(db):
    return bool(db.execute("SELECT 1 FROM commands WHERE state IN ('queued','running') LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM actions WHERE state='queued' LIMIT 1").fetchone())


def browser_work_pending(store, db):
    from contextlib import closing
    import sqlite3
    import time
    if _topic_pending(db):
        return True
    if not store.workspace:
        return False
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]
    if db.execute("SELECT 1 FROM directory.account_leases WHERE account_id=? AND expires>?", (account, time.time())).fetchone():
        return True
    # The account lease starts only at claim. The user's idle-only request also
    # needs to see unclaimed work before interrupting a different topic.
    for row in db.execute("SELECT file FROM directory.topics WHERE business_id=? AND id!=? AND archived=0",
                          (store.scope["business_id"], store.scope["id"])):
        path = store.workspace.root / row["file"]
        if path.parent != store.workspace.root / "topics" or path.resolve() != path:
            return True
        if path.is_file():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as peer:
                if peer.execute("SELECT 1 FROM sqlite_master WHERE name='commands'").fetchone() and _topic_pending(peer):
                    return True
    return False


def login_problems(stage, policy, platforms):
    from .interaction.authorization import automated_platforms
    keys = automated_platforms(policy) if stage in ("dm", "follow") else ["xiaohongshu"]
    for key in keys:
        login = platforms[key]
        mismatch = key == "xiaohongshu" and policy["account_id"] and login["account_id"] != policy["account_id"]
        if login["state"] != "logged_in" or mismatch or login["observed_state"] == "verification":
            yield f"登录并确认{login['name']}账号"


def conditions(store, policy):
    from .blueprints import requirements
    from .login_status import catalog
    assets = store.objects('asset')
    platforms = {p['id']: p for p in catalog(store)['platforms']}
    with store.connection() as db:
        from .web_control import task_conflict
        # Keep account checks and the topic scan on a read snapshot. Lease cleanup
        # would otherwise hold the directory write lock throughout the scan.
        db.execute('BEGIN')
        held = task_conflict(db)
        present = {r[0] for r in db.execute("SELECT DISTINCT kind FROM objects WHERE json_extract(data,'$.scope_topic') COLLATE ops_topic=?", (policy['topic'],))}
    upstream = {'organize': 'source', 'topics': 'organized_source', 'content': 'organized_source', 'publish': 'content', 'industry': 'analytics_report'}
    if policy["modules"].get("peer_study") and not policy["modules"]["research"]:
        upstream.update(topics="peer_insight", content="peer_insight")
        from .peer_study import insights
        if not insights(store, policy, local_day(policy)):
            present.discard("peer_insight")
    rows = {}
    for stage in TIMES:
        reasons = requirements(policy, stage, assets)
        if stage in EXTERNAL:
            if held:
                reasons.append(held)
            from .scheduled_inboxes import sources_for
            independent = stage == "dm" and any(
                sources_for(policy, site) for site in policy.get("scheduled_inboxes", {})
            )
            if not independent:
                reasons.extend(login_problems(stage, policy, platforms))
        waiting = stage in upstream and upstream[stage] not in present
        rows[stage] = {'waiting_upstream': waiting, 'selected': policy['modules'][stage], 'ready': not reasons, 'reasons': reasons,
                       'action': setup_action(stage, reasons)}
    return rows


def refresh(store, now=None):
    """Only user-supplied setup changes establish a future scheduling boundary."""
    from .store import encoded
    _, policy = store.policy()
    rows = conditions(store, policy)
    stamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        for stage, value in rows.items():
            key = 'readiness:' + stage
            old = db.execute('SELECT data FROM objects WHERE id=?', (key,)).fetchone()
            prior = json.loads(old[0]) if old else {}
            boundary = prior.get('after')
            if prior.get('ready') is False and value['ready']:
                boundary = stamp
            value['after'] = boundary
            db.execute("INSERT OR REPLACE INTO objects VALUES (?, 'readiness', ?, ?)", (key, encoded(value), stamp))
    return rows


def boundaries(store):
    with store.connection() as db:
        rows = list(db.execute("SELECT id,data FROM objects WHERE kind IN ('readiness','activation')"))
    values = {r['id']: json.loads(r['data']) for r in rows}
    activation = values.get('plan-activation', {}).get('after')
    return {stage: max(filter(None, [activation, values.get('readiness:' + stage, {}).get('after')]), default='', key=datetime.fromisoformat) for stage in TIMES}


def model_setup():
    """Credential presence only; never probe a model or a cloud metadata service."""
    from hermes_cli.config import load_config_readonly
    from hermes_cli.auth import get_active_provider, get_api_key_provider_status
    from providers import get_provider_profile
    settings = load_config_readonly()
    config = settings.get('model', {})
    name = config.get('default', '') if isinstance(config, dict) else config
    provider = config.get('provider', '') if isinstance(config, dict) else ''
    provider = provider or get_active_provider()
    if not name or not provider:
        return False
    profile = get_provider_profile(provider)
    if profile and profile.name == 'custom':
        # Named endpoints may use scoped secrets or require no key at all.
        from hermes_cli.runtime_provider_custom import named_custom_provider_config_path
        if (isinstance(config, dict) and config.get('base_url')) or named_custom_provider_config_path(provider, settings):
            return None
    if profile and profile.auth_type == 'api_key':
        return bool(get_api_key_provider_status(provider).get('configured'))
    # OAuth/local providers perform their authoritative check in their existing setup UI.
    return None


def setup_action(stage, reasons):
    if any('登录' in reason or '接管' in reason for reason in reasons):
        return '/accounts'
    if stage == 'publish' and any('图片' in reason for reason in reasons):
        return '/materials?tab=assets'
    return '/operations/workspaces?view=plan'
