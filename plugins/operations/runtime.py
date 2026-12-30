"""A cron-owned tick; no plugin polling thread or separate scheduling authority."""
from contextlib import contextmanager
from datetime import datetime, UTC
from pathlib import Path
import logging
import uuid

from .policy import local_day, now_iso
from .modules import EXTERNAL
from .store import encoded
from .report import daily_report
from .store import Store
from . import workflow


def ensure_schedule(store):
    from cron.jobs import create_job, get_job, list_jobs, resume_job
    from hermes_constants import get_hermes_home
    import hermes_constants
    script = get_hermes_home() / "scripts" / "operations_tick.py"
    # The database lock serializes Desktop/CLI saves; matching the durable script recovers
    # a crash between cron creation and writing the local receipt.
    from .scheduling import schedule_id, save_schedule
    with (store.workspace.connection() if store.workspace else store.connection()) as db:
        db.execute("BEGIN IMMEDIATE")
        identity = schedule_id(store, db)
        job = get_job(identity) if identity else None
        if not job:
            job = next((j for j in list_jobs(include_disabled=True) if j.get("script") == str(script) and j.get("no_agent")), None)
        if not job:
            script.parent.mkdir(parents=True, exist_ok=True)
            root = str(Path(hermes_constants.__file__).resolve().parent)
            script.write_text(f"import sys\nsys.path.insert(0, {root!r})\nimport hermes_bootstrap\nfrom plugins.operations.runtime import tick\nprint(tick())\n", encoding="utf-8")
            job = create_job(None, "every 1m", name="每日运营调度", script=str(script), no_agent=True, deliver="local", managed_by="operations")
        if not job.get("enabled", True):
            job = resume_job(job["id"])
        save_schedule(store, db, job["id"])
    from .progress import sync_plan
    sync_plan(store, job['id'])
    return job["id"]


def schedule_state(store):
    from cron.jobs import get_job
    from .scheduling import schedule_id
    identity = schedule_id(store)
    job = get_job(identity) if identity else None
    if not job:
        return "missing"
    return "ready" if job.get("enabled", True) else "paused"


def tick(store=None, now=None, *, request_id=None, scheduled=False):
    if store is None:
        from .workspace_runtime import dispatch
        return dispatch(now)
    from .manual import cron_request_id
    now = now or datetime.now(UTC)
    request_id = request_id or (None if scheduled else cron_request_id(store))
    with execution_lease(store, now) as token:
        if not token:
            return BUSY
        return leased_step(store, now, request_id, scheduled)[1]


BUSY = "已有运营任务执行中"


@contextmanager
def execution_lease(store, now):
    from .workspace_execution import check_running

    store.execution_now = now
    check_running(store)
    token = uuid.uuid4().hex
    if not store.lease(token):
        yield None
        return
    try:
        yield token
    finally:
        store.execution_id = None
        store.release(token)


def leased_step(store, now, request_id, scheduled):
    from .plan_reruns import drain as drain_rerun
    from .progress import bind
    from .assistant_retry import drain as drain_retry
    from .quick_start import drain
    from .assistant_flow import pin
    from .manual import advance

    if not request_id:
        rerun = drain_rerun(store, now)
        if rerun is not None:
            return "completed", rerun
    bind(store, now, request_id)
    retry = drain_retry(store, now) if not request_id else None
    if retry is not None:
        return "completed", retry
    quick = drain(store, now)
    if quick is not None:
        # A quick first run has its own batch ID. It cannot settle a queued request.
        return ("pending" if request_id else "completed"), quick
    day = local_day(store.policy()[1], now)
    pin(store, day, 'manual:' + request_id if request_id else 'day:' + day)
    if request_id:
        state, detail = advance(store, now, request_id, one_stage=scheduled)
        return ("pending" if state == "running" else "completed"), detail
    return "completed", _tick(store, now, one_stage=scheduled)


def _tick(store, now, *, one_stage=False):
    from .evidence_storage import maybe_cleanup
    maybe_cleanup(store, now)
    version, policy = store.policy()
    if not policy["enabled"]:
        return "运营已暂停"
    if policy["paused"]:
        return "主题运营计划已暂停"
    from .readiness import refresh
    readiness = refresh(store, now)
    day = local_day(policy, now)
    from .daily_tasks import remember_day
    remember_day(store,day,policy)
    from .collection_ledger import load
    intent = load(store,'daily-continue:'+day) or {}
    store.daily_continue = intent.get('request') if intent.get('version')==version else None
    if not policy["paused"] and store.online():
        from .recovery import reconcile_pending
        reconcile_pending(store, policy, day)
    from .automatic_schedule import schedule_pending
    schedule_pending(store, now)
    from .publication_plan import publish_due
    from .assistant_flow import eligible, daily_steps
    nodes = getattr(store, 'workflow_nodes', None)
    from .plan_reruns import day_owner
    with store.connection() as db:
        takeover = day_owner(db, day)
    permits_publish = takeover or nodes is None or any(node['id']=='publish' for node in eligible(store,day))
    from .site_publications import due as site_due
    if policy.get("web_distribution") and site_due(store, now) and one_stage:
        return "已处理一项跨平台分发排期"
    from .publication_recovery import retry_due
    if permits_publish and one_stage and retry_due(store, policy, now, version):
        return '本轮已处理暂停的图文排期'
    if permits_publish and publish_due(store, now) and one_stage:
        return '本轮已处理审核排期'
    from .operator_plan import steps
    from .business_strategy import FLEXIBLE
    idle = True
    for scheduled_day, stage, slot in steps(store, policy, now, daily_steps(store, policy, now)):
        if stage in FLEXIBLE and getattr(store,'defer_optional',False):
            continue
        if (stage in readiness and not readiness[stage]['ready']) or (stage in EXTERNAL and not store.online()):
            continue
        identity = store.start_run(scheduled_day, stage, slot, version)
        if identity:
            idle = False
            store.claimed_optional = stage in FLEXIBLE
            store.daily_slot = slot
            store.collection_stage = stage
            store.daily_writing = stage == 'content'
            try:
                _execute(store, policy, scheduled_day, version, stage, identity, delayed=scheduled_day < day)
            finally:
                store.daily_writing = False
                store.daily_slot = None
                store.collection_stage = None
                store.trial_research = None
            if one_stage:
                break
    if idle and not takeover:
        from .review_retries import retry_next
        retry_next(store, now)
    from .publication_waiting import pending_detail
    waiting = pending_detail(store, now) if policy['modules']['publish'] else None
    return waiting or "本轮运营检查完成"


def _execute(store, policy, day, version, stage, identity, *, delayed=False):
    from .outcomes import StageSkipped, describe
    from .analysis_runs import AnalysisCancelled
    from .execution_pause import ExecutionPaused
    try:
        view = store
        if delayed and stage == "report":
            from .assistant_flow import queue_view
            view = queue_view(store, day, "day:" + day)
        node = next((n for n in getattr(view,'workflow_nodes',None) or [] if n['id']==stage),None)
        from .plan_controls import check_cancelled
        check_cancelled(store)
        if stage in EXTERNAL:
            from .execution_preflight import verify_for_start
            verify_for_start(store, version)
            from .execution_pause import guard
            guard(store, web=True)
        current_version, current = store.policy()
        if current_version != version or current["paused"] or not current["enabled"]:
            store.finish_run(identity, "cancelled", "规则发生变更")
            return
        if policy["deadline"] and day > policy["deadline"][:10] and stage != "report":
            store.finish_run(identity, "skipped", "目标已超过期限")
            return
        from functools import partial
        from .peer_study import study_peers
        handlers = {"peer_study": study_peers, "research": workflow.research, "organize": workflow.organize, "analytics": workflow.analytics, "industry": workflow.industry, "topics": workflow.topics, "content": workflow.produce, "publish": workflow.publish,
                    "comments": partial(workflow.interact, kinds=("comment",)),
                    "dm": partial(workflow.interact, kinds=("dm",)), "follow": partial(workflow.interact, kinds=("follow",))}
        if node:
            from .assistant_flow import CUSTOM, execute_custom, previous_outputs
            store.flow_inputs = [] if node['type'] in CUSTOM else previous_outputs(view,node)
            store.event('workflow_step', {'run_id':identity,'batch':view.workflow_batch,'node':stage,'workflow_version':view.workflow_version})
            if node['type'] in CUSTOM:
                result = execute_custom(store,policy,day,node)
                store.finish_run(identity,'completed',result)
                return
        from .resume_actions import continue_actions
        continued = continue_actions(store, stage, policy, day, version)
        if continued is not None:
            result = continued
        elif stage in {"study", "trial", "browse", "replan", "platform_study", "learn"}:
            from .operator_research import study, trial, browse, replan
            from .platform_discovery import research as platform_study
            from .operator_learning import learn
            result = {"learn":learn,"platform_study": platform_study, "study": study, "trial": trial, "browse": browse, "replan": replan}[stage](store, policy, day)
        elif stage == "report":
            daily_report(store, day, delayed=delayed)
            result = "日报已生成"
        else:
            result = handlers[stage](store, policy, day, version)
        state, detail = describe(stage, result)
        from .resume_artifacts import produced
        produced(store, stage, result)
        store.finish_run(identity, state, detail, result=result)
    except ExecutionPaused as exc:
        store.finish_run(identity, 'paused', str(exc))
        previous = getattr(store, 'report_phase', 'completed')
        store.report_phase = 'paused'
        try:
            daily_report(store, day)
        finally:
            store.report_phase = previous
    except AnalysisCancelled as exc:
        store.finish_run(identity, "cancelled", str(exc))
    except StageSkipped as exc:
        store.finish_run(identity, "skipped", str(exc))
        if getattr(exc, 'result', None):
            store.event('action_deferred', exc.result)
    except Exception as exc:
        # A stage failure is durable and does not prevent the independent daily report.
        logging.getLogger(__name__).exception("Operations stage failed: %s", stage)
        store.finish_run(identity, "failed", str(exc)[:1500])
        store.event("stage_error", {"day": day, "stage": stage, "run_id": identity, "error": str(exc)[:1500]})
    finally:
        store.flow_inputs = []
