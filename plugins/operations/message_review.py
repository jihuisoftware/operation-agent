"""Human-reviewed notification proposals and durable, single-use execution commands."""

import json
import time
import uuid

from . import messages
from .message_storage import initialize, owner, table
from .policy import local_day, now_iso
from .store import encoded
from .interaction import authorization

SOURCES = ("reply", "follow", "zhihu:reply", "zhihu:follow")
HANDOVER = "手机接管期间可能已人工处理，请先重新核验原通知。不会自动重发。"
WEB_HANDOVER = "网页接管或登录变化后可能已人工处理，请先只读核对原通知。"
DISPLAY = """CASE WHEN kind NOT IN ('reply','follow','zhihu:reply','zhihu:follow') THEN NULL
 WHEN phone_recheck>0 THEN 'verify'
 WHEN state IN ('handled','ignored','followed','replied') THEN 'done'
 WHEN state='needs_answer' THEN 'question'
 WHEN state IN ('working','follow_up','phone_assigned') THEN 'tracking'
 WHEN state='review_pending' THEN 'review'
 WHEN state='review_approved' THEN 'execute'
 WHEN state='review_queued' THEN 'executing'
 WHEN state IN ('review_verify','sending','verify') OR action_id!='' THEN 'verify'
 WHEN state='archived' THEN NULL ELSE 'generate' END"""
STAGES = ("question","tracking","generate", "review", "execute", "executing", "verify", "done")


def hand_back(db, revision):
    """Persist the verification gate in terms understood by pre-phone schedulers."""
    from .message_storage import exists

    if not exists(db, "inbound_messages"):
        return
    # The trailing event invalidates both a negative check and the command
    # binding of an unclaimed request. Earlier per-step evidence stays intact.
    at = now_iso()
    db.execute("""
        UPDATE inbound_messages SET status='review_verify', revision=revision+1, reason=?, updated=?,
            history=json_insert(history,'$[#]',json_object('event','phone_handover','at',?,'text',?))
        WHERE slot IN (SELECT slot FROM phone_control_slots WHERE revision=?)
          AND action_id='' AND kind IN (SELECT value FROM json_each(?))
          AND status IN ('review_approved','review_verify','review_queued')
    """, (HANDOVER, at, at, HANDOVER, revision, json.dumps(SOURCES)))


def web_takeover(db, account, prefix):
    """Fence the whole shared inbox when the hold starts, including eventual lease expiry."""
    if not db.execute(f"SELECT 1 FROM {prefix}sqlite_master WHERE name='inbound_messages'").fetchone():
        return
    # A sibling topic's command file isn't attached here. Detach unclaimed
    # requests in the inbox, retaining the ID only for a live receipt.
    at = now_iso()
    db.execute(f"""
        UPDATE {prefix}inbound_messages AS m
        SET status='review_verify', revision=revision+1, reason=?, updated=?,
            history=json_insert(history,'$[#]',json_object(
                'event','web_handover','at',?,'text',?,'web_recheck_at',?,
                'phone_revision',(SELECT coalesce(max(revision),0) FROM {prefix}phone_control_slots WHERE slot=m.slot),
                'command',(SELECT command_id FROM {prefix}account_leases
                    WHERE account_id=m.slot AND topic_id=m.topic
                    AND command_id=json_extract(m.history,'$[#-1].command'))))
        WHERE slot=? AND action_id='' AND kind IN (SELECT value FROM json_each(?))
          AND status IN ('review_approved','review_verify','review_queued')
          AND json_extract(history,'$[#-1].web_recheck_at') IS NULL
    """, (WEB_HANDOVER, at, at, WEB_HANDOVER, at, account, json.dumps(SOURCES)))


def current_request(store, db, command, payload):
    if "phone_check" in payload:
        from .phone_reply_checks import current
        return current(store, db, command, payload)
    return db.execute(f"""SELECT 1 FROM {table(store)} WHERE id=? AND topic=? AND status='review_queued'
                         AND action_id='' AND json_extract(history,'$[#-1].command')=?""",
                      (payload.get("message_id"), owner(store), command)).fetchone() is not None


def display_state(kind, state, action_id):
    if kind == "reaction" or state == "archived":
        return None
    if state in ("replied", "handled", "ignored", "followed"):
        return "done"
    if state == "needs_answer":
        return "question"
    if state in ("working","follow_up","phone_assigned"):
        return "tracking"
    if state == "review_pending":
        return "review"
    if state == "review_approved":
        return "execute"
    if state == "review_queued":
        return "executing"
    if action_id or state in ("review_verify", "sending", "verify"):
        return "verify"
    return "generate"


def review_record(row):
    return next(
        (
            entry
            for entry in reversed(json.loads(row["history"]))
            if entry.get("event") == "proposal"
        ),
        {},
    )


def owned(store, db, ident):
    row = messages.lookup(store, db, ident, account_view=True)
    if row["topic"] != owner(store) or row["kind"] not in SOURCES:
        raise ValueError("请在这条消息的办理主题操作")
    return row


def expected(store, db, ident, revision, statuses):
    row = owned(store, db, ident)
    if (
        row["status"] not in statuses
        or row["action_id"]
        or messages.present(row)["revision"] != revision
    ):
        raise messages.Conflict("消息已变化，请刷新后重试")
    return row


def update(store, db, row, status, event, reason):
    if store.workspace and event["event"] == "approved" and status == "review_approved":
        from .phone_control import revision
        from .web_control import account_state
        control = account_state(db, row["slot"], cleanup=False)
        if not control.get("phone"):
            event = {**event, "phone_revision": revision(store, db)}
            if control["held"]:
                event["web_recheck_at"] = now_iso()
                status, reason = "review_verify", WEB_HANDOVER
    if status in ("needs_answer","follow_up"):
        from .operator_notices import enqueue
        enqueue(store,db,status,[row["id"],row["revision"]],"有互动需要确认" if status=="needs_answer" else "有已承诺的答复需要跟进")
    from .execution import phone_quality
    at = now_iso()
    history = json.loads(row["history"]) + [{**phone_quality.record(db, event, at), "at": at}]
    db.execute(
        f"UPDATE {table(store)} SET history=?,status=?,revision=revision+1,reason=?,updated=? WHERE id=?",
        (encoded(history), status, reason, at, row["id"]),
    )


def choices(kind, value):
    if not isinstance(value, dict):
        raise ValueError("AI 方案格式无效")
    allowed = {"follow": ("follow",)}.get(
        kind.split(":")[-1], ("like", "reply")
    )
    actions = value.get("actions")
    if (
        not isinstance(actions, list)
        or any(a not in allowed for a in actions)
        or len(set(actions)) != len(actions)
    ):
        raise ValueError("AI 返回了不适用于此消息的动作")
    reply = value.get("reply", "")
    reason = value.get("reason")
    if (
        not isinstance(reply, str)
        or len(reply) > 500
        or bool(reply.strip()) != ("reply" in actions)
    ):
        raise ValueError("回复动作须包含有效的回复原文")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("AI 方案缺少有效理由")
    return {
        "actions": [a for a in allowed if a in actions],
        "reply": reply.strip(),
        "reason": reason.strip(),
    }


def generate_plan(store, ident, revision, *, draft_only=False):
    from .conversation_owner import propose_reply, previous_business

    initialize(store)
    with store.connection() as db:
        row = expected(
            store, db, ident, revision, ("auto", "manual", "working", "review_generate", "phone_returned")
        )
        from .conversation_owner import require_agent
        require_agent(store,db,row)
        item = json.loads(row['item'])
        thread = item.get('thread_id')
        ambiguous = previous_business(store,db,row,thread)
        from .thread_notes import read as thread_note
        note=thread_note(db,row)
        previous = []
        if thread and note['enabled'] and not ambiguous:
            previous = [dict(r) for r in db.execute(
                f"SELECT json_extract(item,'$.text') AS message,reply FROM {table(store)} "
                "WHERE topic=? AND account=? AND kind=? AND id!=? AND json_extract(item,'$.thread_id')=? "
                "AND status IN ('handled','replied','follow_up') ORDER BY updated DESC LIMIT 4",
                (row['topic'],row['account'],row['kind'],ident,thread))]
            if note['text']:
                previous.insert(0,{'operator_note':note['text']})
    version, policy = store.policy()
    authorization.require(policy,row["kind"],manual=True)
    from .operator_memory import faq
    with store.connection() as db:
        answer = None if ambiguous else faq(store, db, item, policy, row, report_conflict=True)
    conflict = answer and answer.get("conflict")
    if answer and not conflict:
        with store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = expected(store, ident=ident, db=db, revision=revision, statuses=("auto","manual","review_generate","phone_returned"))
            require_agent(store,db,row)
            if store.policy()[0] != version or faq(store, db, item, policy, row) != answer:
                raise messages.Conflict('回复依据已变化，请刷新')
            from .business_run import active
            if not active(store,db):
                raise messages.Conflict('业务已停止')
            proposal = {'actions':['reply'],'reply':answer['statement'],'reason':'使用运营人员授权的问答'}
            update(store,db,row,'review_pending',{'event':'proposal',**proposal,'version':version},proposal['reason'])
            if draft_only or policy.get('manual_confirmation') or row["status"] == "phone_returned":
                return {"ok": True}
            approved = messages.lookup(store,db,ident)
            update(store,db,approved,'review_approved',{'event':'approved','faq_id':answer['id'],'revision':answer['revision']},proposal['reason'])
        return {'ok':True}
    allowed = ["follow"] if row["kind"].endswith("follow") else ["like", "reply"]
    if conflict:
        proposal = {"question":"同一个问题有不同的授权答复，请在运营经验中核对并停用过期版本",
                    "actions":[],"reply":"","reason":"已确认的答复互相冲突"}
    elif ambiguous:
        proposal = {"question":"这条追问涉及旧业务，请确认当前业务可以给出的答复",
                    "actions":[],"reply":"","reason":"同一讨论曾由其他业务处理"}
    else:
        proposal = propose_reply(store,policy,row,item,previous,allowed)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if thread_note(db,row)['revision']!=note['revision']:
            raise messages.Conflict('跟进记录已变化，请重新生成')
        row = expected(
            store, db, ident, revision, ("auto", "manual", "working", "review_generate", "phone_returned")
        )
        require_agent(store,db,row)
        from .business_run import active
        if not active(store,db) or db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]!=version:
            raise messages.Conflict("业务或规则已变化，请重新生成方案")
        update(
            store,
            db,
            row,
            "needs_answer" if proposal.get("question") else "review_pending",
            {"event": "proposal", **proposal, "version": version},
            proposal["reason"],
        )
    return {"ok": True}


def command_for(store, db, row, proposal, verify, *, phone_check=None, edited=None):
    from .workspace_execution import check_running
    from .readiness import web_block_reason

    from .web_control import release_for_task
    release_for_task(store, db)
    check_running(store, web=True, db=db)
    block = web_block_reason(db)
    if block:
        raise ValueError(block)
    cfg = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(cfg["data"])
    kind = row["kind"].split(":")[-1]
    module = {"reply": "dm", "follow": "follow"}[kind]
    from .policy import stored_policy
    policy = stored_policy(policy)
    authorization.require(policy,row["kind"],writing=not verify,manual=True)
    if not policy["enabled"] or policy["paused"] or not policy["modules"].get(module):
        raise ValueError("当前计划或模块已变更，请重新核对")
    item = json.loads(row["item"])
    command = uuid.uuid4().hex
    from .conversation_owner import require_agent
    require_agent(store,db,row)
    payload = {
        "policy_version": cfg["version"],
        "message_id": row["id"],
        "account_id": row["account"],
        "platform": "zhihu" if row["kind"].startswith("zhihu:") else "xiaohongshu",
        "source": kind,
        "target": row["target"],
        "item": item,
        "proposal": proposal,
        "verify_only": verify,
        "previously_verified": verified_since_approval(row),
    }
    if phone_check:
        if not verify:
            raise messages.Conflict("手机回复只允许只读核对")
        payload.update(phone_check=phone_check, previously_verified={})
        if edited:
            payload["edited"] = edited
    return enqueue(store, db, row, payload, policy, command)


def enqueue(store, db, row, payload, policy, command):
    from .workspace_execution import charge
    verify = payload["verify_only"]
    kind = payload.get("kind", payload["source"])
    if not verify and kind == 'reply' and not policy['allowed']['reply']:
        raise ValueError('计划未授权回复通知')
    if not verify:
        day = local_day(policy)
        used = db.execute(
            "SELECT count(*) FROM commands WHERE kind='message_review' AND json_extract(payload,'$.day')=? "
            "AND coalesce(json_extract(payload,'$.kind'),json_extract(payload,'$.source'))=? AND json_extract(payload,'$.verify_only')=0",
            (day, kind),
        ).fetchone()[0]
        used += db.execute(
            "SELECT count(*) FROM actions WHERE day=? AND kind=? AND state!='cancelled'",
            (day, kind),
        ).fetchone()[0]
        if used >= policy["limits"][kind]:
            raise ValueError("达到主题每日互动额度")
        charge(store, db, day, kind, identity=command, account=row["slot"], payload=payload)
        payload["day"] = day
    from .phone_control import stamp
    db.execute(
        "INSERT INTO commands VALUES (?,NULL,'message_review',?,'queued',NULL,?,'{}')",
        (command, encoded(stamp(store, db, payload, writing=not verify)), time.time() + 120),
    )
    return command


def _verification_target(store, db, ident, revision, operation):
    row = expected(store, db, ident, revision, ("review_verify", "review_approved"))
    if row["status"] == "review_approved" and not row["phone_recheck"]:
        raise messages.Conflict("此方案尚未执行，请刷新原通知")
    if operation == "retry_review" and not retry_available(row):
        raise messages.Conflict("请先重新核验，确认动作未完成后再执行")
    return row


def decide(store, ident, body):
    operation, revision = body["operation"], body.get("revision")
    if operation == "stop_preparation":
        from .execution.lost_window import stop_notification
        initialize(store)
        return stop_notification(store, ident, body)
    if operation == "generate":
        return generate_plan(store, ident, revision)
    if operation not in ("approve", "execute", "reject", "verify_review", "retry_review"):
        raise ValueError("互动操作无效")
    initialize(store)
    if operation in ("verify_review", "retry_review"):
        from .execution_pause import block
        from .execution_preflight import recoverable, verify_for_start
        with store.connection() as db:
            row = _verification_target(store, db, ident, revision, operation)
            previous = block(store, db)
        # An explicit read-only recheck can probe the XHS account before queueing.
        # Release the DB connection while Desktop collects the probe receipt.
        if not row["kind"].startswith("zhihu:") and previous and recoverable(previous):
            verify_for_start(store, store.policy()[0])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if operation == "reject":
            row = expected(store, db, ident, revision, ("review_pending",))
            update(
                store,
                db,
                row,
                "review_generate",
                {"event": "rejected"},
                "方案已退回，等待重新生成",
            )
            return {"ok": True}
        if operation == "approve":
            from .business_run import active
            if not active(store,db):
                raise messages.Conflict("业务已切换，请重新审核")
            row = expected(store, db, ident, revision, ("review_pending",))
            plan = choices(row["kind"], review_record(row))
            if plan["actions"]:
                authorization.live(db,row["kind"],writing=True,manual=True,approval=True)
                event = {"event": "approved"}
                if row["kind"] == "reply" and "reply" in plan["actions"] and store.workspace:
                    from .phone_reply_drafts import approval
                    event["reply_source"] = approval(row)
                update(
                    store,
                    db,
                    row,
                    "review_approved",
                    event,
                    "方案已通过，等待执行",
                )
            else:
                update(
                    store,
                    db,
                    row,
                    "handled",
                    {"event": "approved"},
                    "已审核通过：不做处理",
                )
            return {"ok": True}
        if operation == "execute":
            row = expected(store, db, ident, revision, ("review_approved",))
            if row["phone_recheck"]:
                raise messages.Conflict(HANDOVER)
            if not any(
                entry.get("event") == "approved"
                for entry in json.loads(row["history"])
            ):
                raise messages.Conflict("请先审核通过方案")
            plan = choices(row["kind"], review_record(row))
            if not plan["actions"]:
                raise messages.Conflict("此方案无需执行")
            command = command_for(store, db, row, plan, False)
            update(
                store,
                db,
                row,
                "review_queued",
                {"event": "execution_requested", "command": command},
                "已通过，等待网页执行",
            )
            return {"ok": True}
        row = _verification_target(store, db, ident, revision, operation)
        last = json.loads(row["history"])[-1].get("command")
        if (
            last
            and db.execute(
                "SELECT 1 FROM commands WHERE id=? AND state IN ('queued','running') AND expires>?",
                (last, time.time()),
            ).fetchone()
        ):
            raise messages.Conflict("已有网页任务正在执行，请稍后再试")
        event, reason = {
            "verify_review": ("verify_requested", "等待平台逐项核验"),
            "retry_review": ("retry_requested", "等待重新执行并核验"),
        }[operation]
        command = command_for(
            store,
            db,
            row,
            choices(row["kind"], review_record(row)),
            operation == "verify_review",
        )
        update(
            store,
            db,
            row,
            "review_queued",
            {"event": event, "command": command},
            reason,
        )
    return {"ok": True}


def retry_available(row):
    if row["phone_recheck"]:
        return False
    history = json.loads(row["history"])
    return bool(row["status"] == "review_verify" and history and history[-1].get("retry_available") is True)


def verified_since_approval(row):
    evidence = {}
    for event in json.loads(row["history"]):
        if event.get("event") == "approved":
            evidence.clear()
        if event.get("event") == "checked":
            evidence.update(event.get("evidence") or {})
    return evidence


def _lost_control(store, db, command):
    if not store.workspace:
        return False
    return db.execute("""SELECT 1 FROM directory.principal_leases l
                       JOIN directory.invalid_write_leases v ON l.fence=v.fence
                       WHERE l.topic=? AND l.command_id=? AND l.worker=?""",
                      (store.scope["id"], command["id"], command["worker"])).fetchone() is not None


def accept_receipt(store, db, command, result):
    payload = json.loads(command["payload"])
    if payload.get("source") == "site_reply":
        from .site_delivery import accept
        return accept(store, db, command, payload, result)
    if "phone_check" in payload:
        from .phone_reply_checks import accept
        return accept(store, db, command, payload, result)
    row = db.execute(
        f"SELECT * FROM {table(store)} WHERE id=? AND topic=?",
        (payload["message_id"], owner(store)),
    ).fetchone()
    if not row or row["status"] not in ("review_queued", "review_verify"):
        return
    request = json.loads(row["history"])[-1]
    if request.get("command") != command["id"]:
        return
    reported = result.get("verified", {})
    evidence = dict(payload.get("previously_verified", {}))
    if isinstance(reported, dict):
        evidence.update({key: value for key, value in reported.items()
                         if key in payload["proposal"]["actions"] and isinstance(value, str) and value.strip()})
    done = (
        result.get("state") == "confirmed"
        and all(
            isinstance(evidence.get(a), str) and evidence[a]
            for a in payload["proposal"]["actions"]
        )
        if isinstance(evidence, dict)
        else False
    )
    reason = (
        "所有批准动作均已核验"
        if done
        else result.get("error") or "尚未获得完整平台回执"
    )
    status = "handled" if done else "review_verify"
    if done and "reply" in evidence:
        follow_up=review_record(row).get("follow_up")
        if follow_up:
            status,reason="follow_up",follow_up
        db.execute(f"UPDATE {table(store)} SET reply=? WHERE id=?", (payload["proposal"]["reply"],row["id"]))
    lost = not done and (bool(request.get("web_recheck_at")) or _lost_control(store, db, command))
    if lost:
        reason = WEB_HANDOVER
    elif (
        not done and not payload["verify_only"]
        and row["status"] == "review_queued"
        and result.get("submitted") is False
    ):
        status = "review_approved"
    remaining = [action for action in payload["proposal"]["actions"] if action not in evidence]
    retry = request.get("event") == "retry_requested"
    confirmed_absent = result.get("state") == "failed" and result.get("not_applied") == remaining
    can_retry = bool(remaining and ((retry or payload["verify_only"]) and confirmed_absent
                                    or retry and result.get("submitted") is False))
    update(
        store,
        db,
        row,
        status,
        {"event": "checked", "command": command["id"], "evidence": evidence, "retry_available": can_retry and not lost,
         **({"web_recheck_at": request.get("web_recheck_at") or now_iso()} if lost else {}),
         "phone_revision": payload.get("phone_revision", 0)},
        reason,
    )


def generate_visible(store, account, kind, visible):
    # Limit automatic model work per scheduler pass. Operators can generate any pending item directly.
    for target in sorted(visible):
        with store.connection() as db:
            ident = messages.message_id(
                messages.slot_for(store, db), account, kind, target
            )
            row = messages.lookup(store, db, ident)
            if row["status"] != "auto" or row["action_id"]:
                continue
        generate_plan(store, ident, messages.present(row)["revision"])
        return ["AI 方案已生成，等待人工审核"]
    return []


def verify_command(store, db, command_id, payload):
    """Use the caller's transaction for both the worker permit and the notification check."""
    from .assistant_settings import compatible
    from .workspace_execution import check_running

    if payload.get("source") == "site_reply":
        from .site_delivery import verify_command as verify_site
        return verify_site(store, db, command_id, payload)
    row = owned(store, db, payload["message_id"])
    from .conversation_owner import require_agent
    require_agent(store,db,row)
    entry = json.loads(row["history"])[-1]
    if "phone_check" in payload:
        if not current_request(store, db, command_id, payload):
            raise messages.Conflict("手机回复核对已失效，请刷新原通知")
    elif (
        row["status"] not in ("review_queued", "review_verify")
        or entry.get("command") != command_id
    ):
        raise messages.Conflict("审核已过期或执行已结束")
    check_running(store, web=True, db=db)
    cfg = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(cfg["data"])
    authorization.live(db,row["kind"],writing=not payload["verify_only"],manual=True)
    if not payload['verify_only']:
        approval = next((entry for entry in reversed(json.loads(row['history'])) if entry.get('event')=='approved'), {})
        if approval.get('faq_id'):
            if policy.get('manual_confirmation'):
                raise messages.Conflict('当前需要人工确认回复，请重新审核')
            from .operator_memory import faq
            approved = faq(store, db, json.loads(row['item']), policy, row)
            if not approved or (approved['id'],approved['revision']) != (approval['faq_id'],approval['revision']):
                raise messages.Conflict('自动回复依据已撤回或修订')
    if (
        not compatible(db,payload["policy_version"],cfg["version"])
        or not policy["enabled"]
        or policy["paused"]
    ):
        raise messages.Conflict("计划已暂停或版本已变化")


def check_execution(store, command_id, worker, submitting=False, *, write_attempt=None, step=None):
    """Recheck ownership, approval and plan revision immediately before each platform operation."""
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if submitting else "BEGIN")
        command = db.execute(
            "SELECT * FROM commands WHERE id=? AND kind='message_review' AND state='running' "
            "AND worker=? AND expires>?",
            (command_id, worker, time.time()),
        ).fetchone()
        if not command:
            raise messages.Conflict("执行窗口或任务已变化")
        payload = json.loads(command["payload"])
        if submitting and payload["verify_only"]:
            raise messages.Conflict("核验任务只能读取平台结果")
        permit = None
        if submitting and store.workspace:
            from .business_run import permit_submit
            permit = permit_submit(store, db, command_id, worker, store.scope['run_epoch'],
                                   write_attempt=write_attempt, step=step)
        else:
            verify_command(store, db, command_id, payload)
    return {"ok": True, **({"permit": permit} if permit else {})}


def prepare_notifications(store, policy, day, version, *, sources=None, draft_only=False):
    """Draft plans for received notifications in their owning topic, with no platform actions."""
    from .batch_cancellation import check

    initialize(store)
    with store.connection() as db:
        source, args = messages.account_query(store)
        keys=authorization.eligible(policy,sources)
        if not draft_only and not policy["allowed"]["follow"]:
            keys=[key for key in keys if authorization.route(key)[1]!="follow"]
        if not keys:
            return "没有新的已授权通知需要生成方案"
        rows = db.execute(
            "SELECT *" + source + " AND topic=? AND kind IN (SELECT value FROM json_each(?))"
            " AND status IN ('manual','auto','review_generate') AND action_id='' ORDER BY cursor DESC LIMIT 3",
            (*args, owner(store), json.dumps(keys)),
        ).fetchall()
    generated = 0
    for row in rows:
        check(store)
        if store.policy()[0] != version:
            raise messages.Conflict("运营规则已变化，请重新生成")
        try:
            generate_plan(store, row["id"], messages.present(row)["revision"], draft_only=draft_only)
        except messages.Conflict:
            continue
        generated += 1
    return f"已为 {generated} 条通知生成待审核方案" if generated else "没有新的评论、@ 或关注通知需要生成方案"

def execute_approved_notifications(store, policy, day, version, *, sources=None):
    """Queue approved notification plans for Desktop execution."""

    from .batch_cancellation import check

    initialize(store)
    keys=authorization.eligible(policy,sources,writing=True)
    if not keys:
        return "没有可执行的已通过通知"

    with store.connection() as db:
        source, args = messages.account_query(store, state="flow_execute")
        rows = db.execute(
            "SELECT *"
            + source
            + " AND topic=? AND status='review_approved'"
            " AND action_id=''"
            " AND kind IN (SELECT value FROM json_each(?))"
            " ORDER BY cursor LIMIT 3",
            (*args, owner(store), json.dumps(keys)),
        ).fetchall()

    executed = 0
    for row in rows:
        check(store)
        if store.policy()[0] != version:
            raise messages.Conflict("运营规则已变化，请重新执行")

        revision = messages.present(row)["revision"]
        try:
            decide(
                store,
                row["id"],
                {"operation": "execute", "revision": revision},
            )
        except messages.Conflict:
            continue

        executed += 1

    return (
        f"已提交执行 {executed} 条已通过通知"
        if executed
        else "没有可执行的已通过通知"
    )
