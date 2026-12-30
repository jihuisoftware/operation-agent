"""Profile-local SQLite ledger. Every claim/limit/lease change is transactional."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

from plugins.plugin_storage import plugin_db
from .collection_failures import INDEXES as COLLECTION_FAILURE_INDEXES
from .operator_plan_schema import SCHEMA as OPERATOR_SCHEMA
from .execution.endpoints import TOPIC_SCHEMA as READ_SCHEMA
from .execution.writes import TOPIC_SCHEMA as WRITE_SCHEMA
from .execution.observations import SCHEMA as OBSERVATION_SCHEMA
from .execution.quality import SCHEMA as QUALITY_SCHEMA
from .execution.layout_holds import SCHEMA as LAYOUT_SCHEMA
from .worker_rotation import TOPIC_SCHEMA as POLL_SCHEMA
from .storage_locks import lock_wait
from .planning.revisions import TOPIC as PLAN_REVISIONS
from .run_scope import CALL_INDEX
from .run_outputs import SCHEMA as RUN_OUTPUT_SCHEMA
from .site_tracking import SCHEMA as SITE_TRACKING_SCHEMA
from .policy import DEFAULT, local_day, now_iso, permitted, stored_policy, validate_policy

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS topic_model_budget (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, tokens INTEGER, explicit INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS objects (id TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS objects_kind_created ON objects(kind,created DESC);
CREATE TABLE IF NOT EXISTS assistant_command_birth(id TEXT PRIMARY KEY,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS collection_fingerprints (topic TEXT NOT NULL, digest TEXT NOT NULL, source_id TEXT NOT NULL,
 PRIMARY KEY(topic,digest));
CREATE TABLE IF NOT EXISTS collection_read_claims (topic TEXT NOT NULL, url TEXT NOT NULL, token TEXT NOT NULL,
 expires REAL NOT NULL, PRIMARY KEY(topic,url));
CREATE TABLE IF NOT EXISTS collection_urls (
 topic TEXT NOT NULL, url TEXT NOT NULL, last_day TEXT NOT NULL, next_day TEXT NOT NULL, digest TEXT NOT NULL,
 unchanged INTEGER NOT NULL, source_id TEXT NOT NULL, feed_updated TEXT, origins TEXT NOT NULL,
 title TEXT, author TEXT, published_at TEXT, PRIMARY KEY(topic,url));
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, day TEXT NOT NULL, stage TEXT NOT NULL, slot TEXT NOT NULL,
 version INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
 UNIQUE(day, stage, slot));
CREATE TABLE IF NOT EXISTS plan_reruns (
 id TEXT PRIMARY KEY, day TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL,
 detail TEXT NOT NULL, created TEXT NOT NULL, ended TEXT);
CREATE INDEX IF NOT EXISTS reruns_by_day ON plan_reruns(day,state);
CREATE INDEX IF NOT EXISTS active_closing_runs ON runs(day) WHERE stage='report' AND state='running';
CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, day TEXT NOT NULL, version INTEGER NOT NULL,
 kind TEXT NOT NULL, target TEXT NOT NULL, state TEXT NOT NULL, data TEXT NOT NULL, result TEXT NOT NULL,
 created TEXT NOT NULL, UNIQUE(kind, target));
CREATE INDEX IF NOT EXISTS actions_content ON actions(kind,json_extract(data,'$.content.id'));
CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, action_id TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL,
 state TEXT NOT NULL, worker TEXT, expires REAL NOT NULL, result TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS commands_action ON commands(action_id);
CREATE TABLE IF NOT EXISTS platform_logins (platform TEXT NOT NULL, worker TEXT NOT NULL, state TEXT NOT NULL,
 account_id TEXT NOT NULL, checked REAL NOT NULL, PRIMARY KEY(platform, worker));
CREATE TABLE IF NOT EXISTS platform_login_evidence (platform TEXT NOT NULL, worker TEXT NOT NULL, state TEXT NOT NULL,
 account_id TEXT NOT NULL, checked REAL NOT NULL, PRIMARY KEY(platform, worker));
CREATE TABLE IF NOT EXISTS workers (id TEXT PRIMARY KEY, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS wake_workers (id TEXT PRIMARY KEY, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS leases (id TEXT PRIMARY KEY, token TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS assistant_command_insert AFTER INSERT ON commands BEGIN
 INSERT OR IGNORE INTO assistant_command_birth VALUES (NEW.id,strftime('%Y-%m-%dT%H:%M:%f+00:00','now')); END;
CREATE INDEX IF NOT EXISTS events_run_progress ON events(json_extract(data,'$.run_id'),id DESC) WHERE kind='progress';
CREATE INDEX IF NOT EXISTS events_debug_progress ON events(json_extract(data,'$.debug_id'),json_extract(data,'$.step_id'),id) WHERE kind='progress';
""" + COLLECTION_FAILURE_INDEXES + OPERATOR_SCHEMA + PLAN_REVISIONS + READ_SCHEMA + OBSERVATION_SCHEMA + WRITE_SCHEMA + POLL_SCHEMA + QUALITY_SCHEMA + LAYOUT_SCHEMA + CALL_INDEX + RUN_OUTPUT_SCHEMA + SITE_TRACKING_SCHEMA


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


class Store:
    def __init__(self, path=None, *, workspace=None, scope=None, usage_db_path=None):
        if path is None:
            from .workspaces import ACTIVE_SCOPE, Workspaces
            workspace = Workspaces()
            scope = workspace.resolve(*(ACTIVE_SCOPE.get() or (None, None)))
            path = workspace.root / scope['file']
        self.workspace, self.scope = workspace, scope
        self.usage_db_path = usage_db_path
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lease_token = None
        self.manual_run_id = None
        self.run_options = None
        self.execution_id = None
        self.current_run_id = None
        from .storage_schema import initialize_topic
        initialize_topic(self)
        from .business_run import cleanup
        from .operator_targets import synchronize as sync_login
        from .workspace_resources import synchronize
        from .model_budget_ledger import initialize
        # Open after schema creation, so ownership triggers are installed even
        # on the first load. Each phase still has its own commit boundary.
        with self.connection() as db:
            cleanup(self, db)
            sync_login(self, db)
            changed_policy = synchronize(self, db)
            initialize(self, db)
        if changed_policy:
            from .progress import sync_plan
            sync_plan(self)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=lock_wait(15)) if self.path else plugin_db("operations")
        db.row_factory = sqlite3.Row
        try:
            if self.workspace:
                db.execute('ATTACH DATABASE ? AS directory', (str(self.workspace.path),))
                db.execute('ATTACH DATABASE ? AS operator', (str(self.workspace.operator_db),))
                from .worker_rotation import install
                install(db)
            from .assistant_settings import install_labels
            install_labels(db, self.scope)
            with db:
                yield db
        finally:
            db.close()

    def policy(self):
        with self.connection() as db:
            row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
            return row["version"], stored_policy(json.loads(row["data"]))

    def configure(self, value, expected_version, *, request_id=None, request_hash=None, first_run=None, activation=False, approved_queues=None):
        if self.workspace and (self.scope['archived'] or self.scope['business_archived']):
            raise ValueError('已归档主题配置为只读')
        policy = validate_policy(value)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if request_id:
                saved = db.execute("SELECT data FROM objects WHERE id=?", ("apply:" + request_id,)).fetchone()
                if saved:
                    receipt = json.loads(saved[0])
                    if receipt["hash"] != request_hash:
                        raise ValueError("同一请求 ID 不能用于不同配置")
                    return receipt["version"]
            row = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
            if row[0] != expected_version:
                raise ValueError("配置已变更，请刷新后重新保存")
            if approved_queues is not None:
                from .assistant_commands import queue_impact
                if approved_queues != queue_impact(db,approved_queues['since']):
                    raise ValueError('排队操作已变化，请重新确认影响范围')
            previous = stored_policy(json.loads(row['data']))
            from .scheduled_inboxes import validate_changes
            validate_changes(self, db, previous, policy)
            from .assistant_settings import FIELDS, save as save_metadata
            if not first_run and all(
                previous[k] == policy[k] for k in previous.keys() - FIELDS
            ):
                version=save_metadata(db,self,previous,policy,expected_version)
                if request_id:
                    db.execute("INSERT INTO objects VALUES (?,'application',?,?)",
                               ('apply:'+request_id,encoded({'version':version,'hash':request_hash}),now_iso()))
                return version
            from .model_budget_settings import sync_legacy_topic
            sync_legacy_topic(db, previous, policy)
            if self.workspace:
                if previous['topic'] != policy['topic']:
                    db.execute('INSERT OR IGNORE INTO directory.assistant_aliases VALUES (?,?)',(self.scope['id'], previous['topic']))
                from .model_budget_settings import single_topic, synchronize
                if single_topic(db):
                    synchronize(db, policy, topic_budget_changed=any(previous[key] != policy[key] for key in
                                ('model_budget_mode', 'model_calls', 'model_tokens')))
            first_activation = activation and not db.execute("SELECT 1 FROM objects WHERE kind='policy' AND json_extract(data,'$.policy.enabled')=1").fetchone()
            if first_activation:
                db.execute("INSERT OR REPLACE INTO objects VALUES ('plan-activation','activation',?,?)", (encoded({'after': now_iso()}), now_iso()))
            version = expected_version + 1
            from .workspace_resources import save_policy
            save_policy(self, db, policy)
            db.execute("UPDATE settings SET version=?,data=? WHERE id=1", (version, encoded(policy)))
            db.execute("UPDATE actions SET state='cancelled' WHERE state='queued'")
            db.execute("UPDATE commands SET state='cancelled' WHERE state='queued'")
            from .workspace_execution import sync_actions
            sync_actions(self, db)
            db.execute("INSERT INTO objects VALUES (?, 'policy', ?, ?)",
                       (f"policy:{version}", encoded({"version": version, "policy": policy}), now_iso()))
            db.execute("INSERT INTO events(at,kind,data) VALUES (?, 'policy', ?)",
                       (now_iso(), encoded({"version": version, "enabled": policy["enabled"], "paused": policy["paused"]})))
            if request_id:
                db.execute("INSERT INTO objects VALUES (?, 'application', ?, ?)",
                           ("apply:" + request_id, encoded({"version": version, "hash": request_hash}), now_iso()))
            if first_run is not None:
                db.execute("INSERT INTO objects VALUES (?, 'quick_run', ?, ?)",
                           ('quick:' + request_id, encoded({'version': version, 'options': first_run, 'activation_boundary': first_activation, 'state': 'pending', 'created': now_iso()}), now_iso()))
            if self.workspace:
                db.execute('UPDATE directory.topics SET name=? WHERE id=?', (policy['topic'] or '未设置主题', self.scope['id']))
        from .progress import sync_plan
        sync_plan(self)
        return version

    def event(self, kind, data):
        with self.connection() as db:
            self.write_event(db, kind, data)

    def write_event(self, db, kind, data):
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,?,?)", (now_iso(), kind, encoded(self._record(data))))

    def _record(self, data):
        from .run_scope import annotate
        data = annotate(self, data)
        if self.scope:
            data.update(business_id=self.scope["business_id"], topic_id=self.scope["id"])
        return data

    def put(self, kind, data, identity=None, *, report_detail=None, organization_plan=None):
        data = self._record(data)
        if kind=='content' and getattr(self,'assistant_draft_request',None):
            data['require_operator_release']=True
        identity = identity or uuid.uuid4().hex
        with self.connection() as db:
            from .folder_files import KINDS, image_record_key, queue
            if self.workspace and (kind == "metric" or (kind in KINDS and kind != 'asset')):
                # Reserve both databases before checking advice or the shared folder binding.
                db.execute('BEGIN IMMEDIATE')
            key = image_record_key(db, kind, identity, data) if kind in ('asset','source_image') else identity
            changed = db.execute("INSERT OR IGNORE INTO objects VALUES (?,?,?,?)", (key, kind, encoded(data), now_iso())).rowcount
            if changed and organization_plan is not None:
                organization_plan.commit(db, kind)
            if changed and report_detail is not None:
                from .daily_close import check_owner
                check_owner(self, db, key, data)
                db.execute("INSERT INTO objects VALUES (?,'report_detail',?,?)",
                           (data["details_id"], encoded(self._record(report_detail)), now_iso()))
            if changed and kind == "brief" and data.get("result", {}).get("organized_evidence"):
                from .research import apply_brief
                apply_brief(self, db, data)
            if changed and kind == "metric":
                from .metric_corrections import retire_advice
                retire_advice(self, db, data, key)
            if changed and kind == "report" and self.workspace and not data.get("debug_id"):
                from .operator_notices import enqueue
                enqueue(self, db, "report", [self.scope["id"], identity],
                        f"{self.scope['name']} · {data.get('day','')} 运营日报已生成", report_id=identity)
            pending = changed and kind != 'asset' and queue(self, db, kind, identity, data)
        if pending:
            from .folder_files import flush
            flush(self, kind, identity)
        if changed and self.current_run_id:
            from .progress import saved
            saved(self, kind, identity, data)
        return identity

    def objects(self, kind, day=None, *, limit=None):
        from .store_reads import objects
        return objects(self, kind, day, limit=limit)

    def online(self):
        from .store_reads import online
        return online(self)

    def start_run(self, day, stage, slot, version):
        from .batch_cancellation import check
        check(self)
        from .model_budget_ledger import admit_stage
        from .model_budget_recovery import recover
        recover(self)
        identity = uuid.uuid4().hex
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            from .operator_plan import approve_claim
            from .execution.layout_holds import warning
            # A hold can arrive after the due scan. Leave the approved slot unclaimed.
            if stage == "publish" and warning(db, "publish"):
                return None
            if not approve_claim(self, db, day, stage, slot, version):
                return None
            if slot.startswith(('daily:', 'poll:')):
                from .plan_reruns import day_owner
                if day_owner(db, day):
                    return None
            if stage == "report":
                from .daily_close import RETRY, can_retry
                if slot.startswith(RETRY) and not can_retry(self, db, day, slot, version):
                    return None
            changed = db.execute("INSERT OR IGNORE INTO runs VALUES (?,?,?,?,?,'running','',?,NULL)",
                                 (identity, day, stage, slot, version, now_iso())).rowcount
            if changed:
                admit_stage(self, db, stage)
        if changed:
            self.current_run_id = identity
            from .usage_context import begin
            begin(self, identity)
            self.progress("开始执行")
        return identity if changed else None

    def finish_run(self, identity, state, detail="", *, result=None):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT id,day,version,stage,state,detail FROM runs WHERE id=?', (identity,)).fetchone()
            if row and row['stage'] == 'report' and state == 'failed':
                from .daily_close import reconcile
                if reconcile(self, db, identity):
                    state, detail = "completed", "恢复时已核对原日报"
            if row and (row['state'] in ('cancelled','interrupted')
                        or (row['stage'] == 'report' and row['state'] == 'completed')):
                state, detail = row['state'], row['detail']
            if row and self.current_run_id == identity and row["state"] == "running" and state in ("completed", "needs_attention"):
                from .run_outputs import capture
                capture(db, row, result)
            db.execute("UPDATE runs SET state=?,detail=?,ended=? WHERE id=?", (state, detail, now_iso(), identity))
        from .progress import update
        update(self, identity, state, detail)
        from .usage_context import finish
        finish(self, identity, state)
        self.current_run_id = None
        self.plan_task_id = None
        self.plan_instruction = ""

    def progress(self, detail, data=None):
        if self.current_run_id:
            from .progress import update
            update(self, self.current_run_id, "running", detail, data)

    def lease(self, token, ttl=1800):
        from .batch_cancellation import recover_lease
        from .workspace_execution import check_running
        check_running(self)
        recover_lease(self)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            from .business_run import active
            if not active(self,db):
                return False
            row = db.execute("SELECT * FROM leases WHERE id='account'").fetchone()
            if row and row["expires"] > time.time():
                return False
            db.execute("INSERT OR REPLACE INTO leases VALUES ('account',?,?)", (token, time.time() + ttl))
            from .daily_close import reconcile
            reconcile(self, db)
            db.execute("UPDATE runs SET state='interrupted',detail='执行进程中断，外部动作需核对' WHERE state='running'")
            self.lease_token = token
            return True

    def renew(self):
        from .batch_cancellation import check
        check(self)
        if self.lease_token is None:
            return
        from .workspace_execution import check_running
        check_running(self)
        with self.connection() as db:
            changed = db.execute("UPDATE leases SET expires=? WHERE id='account' AND token=? AND expires>?",
                                 (time.time() + 1800, self.lease_token, time.time())).rowcount
            if not changed:
                raise ValueError("账号执行租约已过期，停止旧执行进程")

    def release(self, token):
        with self.connection() as db:
            db.execute("DELETE FROM leases WHERE id='account' AND token=?", (token,))
        self.lease_token = None

    def reserve_action(self, action, version, day=None, *, follow_request=None, dm_request=None):
        from .browser_evidence import command_context
        from . import messages
        if action['kind'] in messages.KINDS:
            messages.initialize(self)
        action = {**action, **command_context(self)}
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            from .batch_cancellation import check
            check(self, db=db)
            row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
            policy = json.loads(row["data"])
            from .readiness import web_block_reason
            blocked = web_block_reason(db)
            if blocked:
                raise ValueError(blocked)
            from .debug_authorization import reservation_policy
            effective = reservation_policy(self, db, policy, action, version)
            error = permitted(effective, action)
            if error or row["version"] != version:
                raise ValueError(error or "运营规则已变更")
            from .browser_failures import active_block
            if active_block(self, db, action['kind'], version):
                raise ValueError("该能力已暂停，请查看原动作记录并按提示恢复")
            day = day or local_day(policy)
            from .analysis_publication import check
            check(db, action, policy, day)
            if not messages.admit(self, db, action, dm_request=dm_request, follow_request=follow_request):
                return None
            target = action["target"]
            if self.manual_run_id:
                target = f"manual:{self.manual_run_id}:{target}"
                action = {**action, "manual_run_id": self.manual_run_id}
            elif action["kind"] != "publish" and db.execute("SELECT 1 FROM actions WHERE kind=? AND json_extract(data,'$.target')=? AND json_extract(data,'$.account_id')=?",
                            (action["kind"], target, action["account_id"])).fetchone():
                return None
            if action["kind"] == "publish":
                from .publication_attempts import execution_target
                target = execution_target(self, action)
            scoped_target = encoded([action["account_id"], target])
            identity = hashlib.sha256(encoded([action["kind"], action["account_id"], target]).encode()).hexdigest()
            if db.execute("SELECT 1 FROM actions WHERE kind=? AND target=? AND json_extract(data,'$.account_id')=?",
                          (action["kind"], scoped_target, action["account_id"])).fetchone():
                return None
            from .action_admission import check_pending
            if action['kind'] == 'publish':
                from .publication_attempts import guard
                guard(db, action)
            else:
                check_pending(db, action)
            count = db.execute("SELECT count(*) FROM actions WHERE day=? AND kind=? AND state!='cancelled'",
                               (day, action["kind"])).fetchone()[0]
            reused = False
            if action['kind'] == 'publish':
                from .publication_attempts import quota
                count, reused = quota(db, action, day, identity)
                from .account_calendar import enforce_limit
                if not reused:
                    enforce_limit(self, db, policy)
            from .account_calendar import action_limit
            limit = min(policy["limits"][action["kind"]], action_limit(self, db, action["kind"], policy["limits"]))
            if count >= limit and not (reused and 0 < count <= limit):
                raise ValueError("达到每日动作额度")
            from .publication_snapshot import capture
            action = capture(db, action, version, policy)
            from .workspace_execution import reserve_action
            if not reserve_action(self, db, action, identity, day):
                return None
            if self.scope:
                action = {**action, 'business_id': self.scope['business_id'], 'topic_id': self.scope['id']}
            changed = db.execute("INSERT OR IGNORE INTO actions VALUES (?,?,?,?,?,'queued',?,'{}',?)",
                (identity, day, version, action["kind"], scoped_target, encoded(action), now_iso())).rowcount
            if changed:
                reserved = messages.reserve(self, db, action, identity, operator=follow_request is not None or dm_request is not None)
                if dm_request is not None and not reserved:
                    raise messages.Conflict("私信状态已变化，请刷新")
                kind = "publish" if action["kind"] == "publish" else "interact"
                from .phone_control import stamp
                payload = stamp(self, db, {**action, "policy_version": version}, writing=True)
                db.execute("INSERT INTO commands VALUES (?,?,?,?,'queued',NULL,?,'{}')",
                           (uuid.uuid4().hex, identity, kind, encoded(payload), time.time() + 120))
            return identity if changed else None

    def blocked(self, kind, version):
        from .browser_failures import active_block
        with self.connection() as db:
            return active_block(self, db, kind, version)

    def enqueue(self, kind, payload, action_id=None):
        from .browser_evidence import command_context
        if action_id:
            with self.connection() as db:
                row = db.execute("SELECT id FROM commands WHERE action_id=? AND kind=? ORDER BY rowid DESC LIMIT 1",
                                 (action_id, kind)).fetchone()
            if not row:
                raise ValueError("动作缺少原子入队记录，请核对后重新发起")
            return row["id"]
        from .execution.intents import intent_of
        intent = intent_of(kind, payload)
        if intent is None or intent.may_submit or kind in ("message_review","site_publish") or intent.name == "publication.metrics":
            raise ValueError("不支持的读取任务；外部动作须通过专用审核与预留流程")
        identity = uuid.uuid4().hex
        version, _ = self.policy()
        if payload.get("intake_version",version)!=version:
            raise ValueError("接收范围已变化，请刷新")
        if self.blocked(payload.get("kind", kind), version):
            raise ValueError("该能力已暂停，请查看原动作记录并按提示恢复")
        payload = {**command_context(self), **payload, "policy_version": version}
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            from .web_control import block_reason, retry_login_check
            from .outcomes import StageSkipped
            from .batch_cancellation import check
            from .business_run import active
            if not active(self, db):
                raise ValueError('当前业务已停止')
            if kind != 'verify':
                check(self, db=db, batch=payload.get('manual_run_id'))
            blocked = block_reason(db, login_check=retry_login_check(kind, payload))
            if blocked:
                raise StageSkipped(blocked)
            if intent.name == "content.collect":
                from .execution.xhs_read import validate_binding
                current = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
                payload.update(validate_binding(self, db, payload, json.loads(current["data"]), current["version"]))
            if kind not in {'account', 'verify'} or intent.name == "content.collect":
                from .execution_pause import guard
                guard(self, web=True, db=db)
            if not intent.account_probe:
                from .phone_control import stamp
                payload.pop("phone_revision", None)
                payload = stamp(self, db, payload)
            db.execute("INSERT INTO commands VALUES (?,?,?,?,'queued',NULL,?,'{}')",
                       (identity, action_id, kind, encoded(payload), time.time() + 120))
        return identity

    def claim(self, worker, busy=False, *, takeover=None, wake_only=False, read_endpoint=None, turn=None, web_protocol=None):
        from .execution.claim import claim
        return claim(self, worker, busy, takeover=takeover, wake_only=wake_only,
                     read_endpoint=read_endpoint, turn=turn, web_protocol=web_protocol)

    def _expire(self, db):
        if not db.execute("SELECT 1 FROM commands WHERE state IN ('queued','running') AND expires<? LIMIT 1", (time.time(),)).fetchone():
            return
        # Expiry writes both topic and account ledgers. Acquire their locks together before reading/modifying either.
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        from .review_queue import accept, retire_stale
        expired = db.execute("SELECT * FROM commands WHERE kind='verify' AND state IN ('queued','running') AND expires<?", (time.time(),)).fetchall()
        from .review_recovery import TIMEOUT
        from .workspace_execution import release_account
        for command in expired:
            if retire_stale(self, db, command):
                continue
            db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (encoded(TIMEOUT), command['id']))
            accept(db, command, TIMEOUT)
            release_account(self, db, command['id'], command['worker'])
        from .command_interruptions import expire
        expire(self, db)
        from .workspace_execution import sync_actions
        sync_actions(self, db)

    def acknowledge(self, identity, worker, result, *, read_attempt=None, write_attempt=None, interruption=False):
        from .publication_status import normalize
        result = normalize(result)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._expire(db)
            from .execution.endpoints import check_receipt
            check_receipt(self, db, identity, worker, read_attempt, result, interruption=interruption)
            from .execution.writes import guarded_result
            result = guarded_result(self, db, identity, worker, write_attempt, result, interruption)
            if result is None:
                return
            row = db.execute("SELECT * FROM commands WHERE id=? AND worker=? AND state='running'", (identity, worker)).fetchone()
            if not row:
                from .late_receipts import recover
                row = recover(db, identity, worker, result)
                if not row:
                    from .command_interruptions import late
                    row = late(db, identity, worker, result)
            if not row:
                duplicate = db.execute("SELECT result FROM commands WHERE id=? AND worker=? AND state='done'", (identity, worker)).fetchone()
                from .late_receipts import same
                if duplicate and same(duplicate[0], result):
                    return
                raise ValueError("任务已过期或执行者不匹配，请核对执行结果")
            from .command_interruptions import receipt
            from .batch_cancellation import receipt as cancellation_receipt
            result = cancellation_receipt(db, row, result)
            from .execution.writes import normalize_readback
            result = normalize_readback(self, db, row, result, write_attempt)
            from .business_run import active
            live = active(self, db) and (not self.workspace or json.loads(row['payload']).get('run_epoch') == self.scope['run_epoch'])
            if live:
                from . import login_history
                login_history.receipt(self, db, row, result)
                receipt(self, db, row, result)
            if json.loads(row['payload']).get('wake_probe'):
                result.setdefault('wake_checked_at', time.time())
            db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (encoded(result), identity))
            from .web_activity import finish
            finish(db, identity)
            if row['kind'] == 'site_publish':
                from .site_publication_receipts import accept
                accept(self,db,row,result)
            if row['kind'] == 'message_review':
                # A lost approval must be reconciled before dropping its lease evidence.
                from .message_review import accept_receipt
                accept_receipt(self, db, row, result)
            from .workspace_execution import release_account
            release_account(self, db, identity, worker)
            if self.workspace:
                db.execute("DELETE FROM operator.submissions WHERE command=?", (identity,))
            from .browser_failures import should_pause
            from .execution.layout_holds import DRIFT, message
            if live and should_pause(db, row, result):
                payload = json.loads(row["payload"])
                block = {"kind": payload.get("kind", row["kind"]), "version": payload["policy_version"],
                         "error": result.get("error"), "error_code": result.get("error_code"), "day": local_day(self.policy()[1])}
                key = f"block:{block['version']}:{block['kind']}"
                if block["error_code"] in DRIFT.values():
                    key = block["kind"] + "-layout:" + identity
                    # Legacy clients infer transient errors by matching a command's
                    # error string. Keep the hold reason distinct from its receipt.
                    block.update(action_id=row["action_id"], command_id=identity, error=message(block["kind"]))
                db.execute("INSERT INTO objects VALUES (?, 'block', ?, ?) ON CONFLICT(id) DO UPDATE SET kind='block',data=excluded.data,created=excluded.created",
                           (key, encoded(block), now_iso()))
            if row['kind'] == 'verify':
                from .review_queue import accept
                published = accept(db, row, result)
                if published:
                    from .publication_completion import settle
                    settle(self, db, published)
            if row["action_id"]:
                state = result.get("state", "unknown")
                if state not in {"published", "submitted", "confirmed", "failed", "unknown", "blocked", "cancelled"}:
                    state = "unknown"
                if state in {"published", "confirmed"} and not result.get("evidence"):
                    state = "unknown"
                db.execute("UPDATE actions SET state=?,result=? WHERE id=?", (state, encoded(result), row["action_id"]))
                if live and state in {'submitted', 'unknown'} and json.loads(row['payload']).get('kind')!='dm':
                    from .review_queue import schedule, queue
                    schedule(db, row['action_id'], result, initial=True)
                    action = db.execute('SELECT * FROM actions WHERE id=?', (row['action_id'],)).fetchone()
                    version = db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0]
                    queue(db, action, version, store=self, from_receipt=True)
            from .daily_receipts import record
            record(db,row)
            from .workspace_execution import sync_actions
            sync_actions(self, db)

            if live and row['kind'] == 'account' and result.get('account_id') and result.get('state', 'logged_in') == 'logged_in':
                from .workspace_execution import observe_account
                observe_account(self, {'platform': 'xiaohongshu', 'state': 'logged_in', 'worker': worker, 'account_id': result['account_id']}, db)

    def command(self, identity):
        with self.connection() as db:
            self._expire(db)
            row = db.execute("SELECT * FROM commands WHERE id=?", (identity,)).fetchone()
            if self.workspace and row["state"] == "running" and row["kind"] == "account":
                from .execution.endpoints import retire_disconnected
                if retire_disconnected(self, db, identity):
                    row = db.execute("SELECT * FROM commands WHERE id=?", (identity,)).fetchone()
            return {**dict(row), "result": json.loads(row["result"])}

    def snapshot(self):
        from .store_reads import snapshot
        return snapshot(self)

    def add_asset(self, filename, content, authorized, *, cover_metadata=None):
        from plugins.plugin_storage import plugin_data_dir
        if not authorized or not content or len(content) > 20 * 1024 * 1024:
            raise ValueError("素材必须确认使用授权，且文件不超过 20 MB")
        digest = hashlib.sha256(content).hexdigest()
        suffix = Path(filename).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError("首版支持 PNG、JPEG、WebP 图片")
        from io import BytesIO
        from PIL import Image
        try:
            with Image.open(BytesIO(content)) as picture:
                if picture.format not in {"PNG", "JPEG", "WEBP"} or picture.width * picture.height > 40_000_000:
                    raise ValueError("图片格式不支持或像素数量超过 4000 万")
                expected = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}[suffix]
                if picture.format != expected:
                    raise ValueError("图片扩展名与实际格式不一致")
                picture.verify()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError("无法验证图片文件") from exc
        directory = plugin_data_dir("operations") / "assets"
        directory.mkdir(exist_ok=True)
        from utils import atomic_write_bytes
        atomic_write_bytes(directory / (digest + suffix), content)
        identity = self.put("asset", {"name": Path(filename).name, "file": digest + suffix,
                                     "authorized": True, "sha256": digest, **(cover_metadata or {})}, digest)
        if cover_metadata is not None:
            from .workspace_resources import save_generated_cover
            if not save_generated_cover(self, identity, cover_metadata):
                return None
        else:
            from .workspace_resources import save_uploaded_asset
            save_uploaded_asset(self, identity)
        if self.workspace:
            from .folder_files import flush
            flush(self, 'asset', identity)
        return identity
