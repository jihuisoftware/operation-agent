"""Commit only the approved, versioned operation using the existing domain services."""

from datetime import UTC, datetime
import json
import uuid

from .assistant_scope import record, receipt
from .store import encoded
from .policy import local_day, now_iso, validate_policy
from . import assistant_settings, assistant_flow


def writing_copy(store, data, key, *, kanban_link=None):
    from . import writing_drafts as drafts
    from .writing_origin import initial
    from .writing_document import from_plain

    identity = uuid.uuid5(uuid.NAMESPACE_URL, key).hex
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if kanban_link:
            link = {**kanban_link, "draft": identity}
            db.execute("INSERT OR IGNORE INTO directory.preferences VALUES (?,?)", (key, encoded(link)))
            bound = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id=?", (key,)).fetchone()[0])
            if bound["topic"] != store.scope["id"]:
                raise ValueError("此卡片已交给其他主题，不能重复提交")
        if db.execute(
            "SELECT 1 FROM objects WHERE id=?", (drafts.key(identity),)
        ).fetchone():
            return {"draft_id": identity}
        value = initial(db, {"from_content": data.get("content_id")})
        if "title" in data:
            value["title"] = data["title"]
        if "text" in data:
            if not isinstance(data["text"], str) or not data["text"].strip():
                raise ValueError("稿件正文不能为空")
            value["document"] = from_plain(data["text"])
        if "cover_asset_id" in data:
            value["cover_asset_id"] = data["cover_asset_id"]
        if "source_ids" in data:
            value["source_ids"] = list(
                dict.fromkeys(value.get("source_ids", []) + data["source_ids"])
            )
        if not data.get("content_id"):
            value["original"] = data.get("original") is True
            value["origin"] = {"kind": "original" if value["original"] else "derived"}
        drafts.fields(value)
        stamp = now_iso()
        value.update(
            id=identity,
            revision=1,
            created=stamp,
            updated=stamp,
            archived=False,
            folder_revision=bool(data.get("content_id")),
            assistant_authored=True,
            input_digest=drafts.input_digest(value),
        )
        if kanban_link:
            value["kanban_target"] = link["target"]
            db.execute("INSERT INTO objects VALUES (?, 'kanban_publication', ?, ?)", (key, encoded(link), stamp))
        drafts.store_draft(db, value)
    return {
        "draft_id": identity,
        "revision": 1,
        "path": "/content/write?draft=" + identity,
    }


def perform(store, p, key, actor):
    from . import plan_controls, model_budget_settings

    action, data, version = p["action"], p["parameters"], p["version"]
    if action in ("pause", "resume"):
        return plan_controls.control(
            store,
            {"version": version, "action": action},
            approved_queues=p["queue_impact"],
        )
    if action == "link_account":
        from .workspace_execution import link_account

        link_account(
            store.workspace,
            store.scope["business_id"],
            data["account"],
            expected=p["current_account"],
        )
        return {"linked": data["account"]}
    if action in ("topic_budget", "shared_budget"):
        save_budget = (
            model_budget_settings.save_topic
            if action == "topic_budget"
            else model_budget_settings.save
        )
        return save_budget(
            store,
            {"version": p["budget"]["version"], "config": {"tokens": data["tokens"]}},
        )
    if action == "activate_plan":
        from .runtime import ensure_schedule

        v, policy = store.policy()
        if v != version:
            raise ValueError("规则版本冲突")
        updated = store.configure(
            validate_policy(
                {**policy, **data["patch"], "enabled": True, "paused": False}
            ),
            v,
            activation=True,
            request_id=key,
            request_hash=key,
            approved_queues=p["queue_impact"],
        )
        return {"version": updated, "job_id": ensure_schedule(store)}
    if action in ("strategy", "permissions"):
        v, policy = store.policy()
        if v != version:
            raise ValueError("规则版本冲突")
        return {
            "version": store.configure(
                validate_policy({**policy, **data["patch"]}),
                version,
                approved_queues=p["queue_impact"],
            )
        }
    from .assistant_commands import FIELDS

    if action in FIELDS["revise"]:
        return revise(store, p, key, actor)
    return control(store, p, key, actor)


def control(store, p, key, actor):
    from . import plan_controls, content_release

    action, data, version = p["action"], p["parameters"], p["version"]
    if action == "retry_action":
        from .service import retry_action

        return retry_action(store, data["action_id"], expected=p["evidence_version"])
    if action == "retry_step":
        from .assistant_retry import enqueue
        from .assistant_scope import writable_record, cutoff

        return enqueue(
            store,
            writable_record(store, "runs", data["run_id"], cutoff(store.workspace)),
        )
    if action == "retry_organize":
        return plan_controls.control(
            store, {**data, "action": action, "version": version}
        )
    if action == "skip_step":
        from .upcoming import cancel

        return cancel(store, {**data, "version": version})
    if action == "resume_run":
        from .runtime_resume import resume

        return resume(
            p["resume_key"],
            {"expected_revision": p["pause_revision"], "request_id": key},
            store,
        )
    if action == "calendar":
        from .account_calendar import configure

        return configure(store, {**data, **p["calendar_fence"]})
    if action == "schedule":
        from .runtime import ensure_schedule

        ensure_schedule(store)
        r = p["publication"]
        return content_release.review(
            store,
            data["content_id"],
            {
                **{
                    k: r[k]
                    for k in ("version", "content_revision", "expected_revision")
                },
                "confirmed_sources": r["source_signatures"],
                "confirmed_assets": r.get("asset_consent", {}),
                "confirmed_target": {
                    "account_id": r["account"],
                    "account_scope": r["account_scope"],
                    "publish_at": r["publish_at"],
                },
            },
            preview_at=r["preview_at"],
        )
    if action == "reschedule":
        from .assistant_calendar import apply

        return apply(store, data["content_id"], p["reschedule"])
    if action == "cancel_schedule":
        return content_release.cancel(
            store, data["content_id"], p["release"]["revision"]
        )
    if action == "recheck":
        from .review_queue import request_check

        return request_check(store, data["action_id"])
    if action == "conclude":
        from .action_history import resolve
        from .workspace_execution import sync_actions

        value = resolve(
            store,
            data["action_id"],
            data["state"],
            data["evidence"],
            actor="用户通过运营助手确认",
            expected=p["evidence_version"],
        )
        with store.connection() as db:
            sync_actions(store, db)
        return value
    if action == "interaction":
        from .message_review import decide

        return decide(
            store,
            data["message_id"],
            {"operation": data["operation"], "revision": p["interaction"]["revision"]},
        )
    raise ValueError("未知运行操作")


def revise(store, p, key, actor):
    action, data, version = p["action"], p["parameters"], p["version"]
    if action == "draft":
        return writing_copy(store, data, key)
    if action == "submit_draft":
        from .writing_submission import submit

        return submit(
            store,
            data["draft_id"],
            {
                "request_id": key,
                "expected_revision": p["draft_revision"],
                "version": version,
            },
        )
    if action == "cover":
        from .designer_apply import fill_missing

        return fill_missing(
            store,
            data["content_id"],
            {"version": version, "content_revision": p["content_revision"]},
        )
    if action == "generate":
        from .content_runs import generate

        store.assistant_draft_request = key
        try:
            return generate(store, {"version": version, "request_id": key, **data})
        finally:
            store.assistant_draft_request = None
    if action == "recheck_review":
        from .automatic_review import recheck

        return recheck(
            store,
            data["content_id"],
            {
                "version": version,
                "content_revision": p["content_revision"],
                "request_id": key,
            },
        )
    if action == "report":
        return revise_report(store, data, actor, key)
    raise ValueError("未知执行操作")


def revise_report(store, data, actor, key):
    from .report import daily_report

    with store.connection() as db:
        row = db.execute(
            "SELECT kind,data FROM objects WHERE kind IN ('report','analytics_report','industry_report') AND id=?",
            (data["report_id"],),
        ).fetchone()
        source = json.loads(row["data"])
    if not data.get("reason") or (not data.get("text") and not data.get("recalculate")):
        raise ValueError("请填写修订原因及内容")
    if data.get("recalculate") and row["kind"] == "report":
        source = daily_report(store, source["day"], revision_id=key)
    elif data.get("recalculate"):
        from .analysis_runs import run

        outcome = run(
            store,
            "analytics" if row["kind"] == "analytics_report" else "industry",
            {"request_id": key, "version": store.policy()[0]},
        )
        if outcome["state"] not in ("completed", "needs_attention"):
            raise ValueError(outcome["detail"])
        from .analysis_views import export

        with store.connection() as db:
            report = db.execute(
                "SELECT id,data FROM objects WHERE kind=? AND json_extract(data,'$.run_id')=? ORDER BY rowid DESC LIMIT 1",
                (row["kind"], outcome["id"]),
            ).fetchone()
        if not report:
            raise ValueError("本次运行没有生成报告，请查看运行记录")
        source = {
            **json.loads(report["data"]),
            "id": report["id"],
            "markdown": export(store, report["id"], "markdown")["content"],
        }
    value = {
        "parent": data["report_id"],
        "markdown": data.get("text") or source["markdown"],
        "reason": data["reason"],
        "calculation": source.get("id") if data.get("recalculate") else None,
        "day": source["day"],
        "actor": "运营助手",
        "session_id": actor,
        "at": now_iso(),
    }
    record_id = store.put("report_revision", value, "report-revision:" + key)
    return {"id": record_id, "report_id": value["parent"], "day": value["day"]}


def projected_result(action, result, p):
    value = result if isinstance(result, dict) else {"detail": str(result or "已办理")}
    path = {
        "skip_step": "/cron?tab=queue",
        "retry_organize": "/cron?tab=today",
        "retry_step": "/cron?tab=queue",
        "resume_run": "/cron?tab=history&historyView=operations.ledger",
        "interaction": "/interactions?tab=messages",
        "topic_budget": "/token-usage",
        "shared_budget": "/token-usage",
        "calendar": "/content?tab=pending",
        "schedule": "/content?tab=pending",
        "reschedule": "/content?tab=pending",
        "cancel_schedule": "/content?tab=drafts",
        "generate": "/content?tab=drafts",
        "report": "/overview?tab=reports",
        "publish_version": "/operations/workspaces?view=plan",
    }.get(action, "/operations/workspaces?view=plan")
    from urllib.parse import quote

    if p["parameters"].get("action_id"):
        path = "/content?tab=published&record=" + quote(
            p["parameters"]["action_id"], safe=""
        )
    if p["parameters"].get("content_id") and action not in (
        "draft",
        "schedule",
        "reschedule",
    ):
        path = "/content?tab=drafts&record=" + quote(
            p["parameters"]["content_id"], safe=""
        )
    if value.get("content_id") and action == "submit_draft":
        path = "/content?tab=drafts&record=" + quote(value["content_id"], safe="")
    if action == "report":
        if p["report_kind"] in ("analytics_report", "industry_report"):
            path = "/analysis?tab=" + p["report_kind"].removesuffix("_report")
        path += "&record=" + quote(p["parameters"]["report_id"], safe="")
    queued = action in {
        "schedule",
        "retry_step",
        "retry_organize",
        "retry_action",
        "recheck",
        "interaction",
    }
    status = "accepted" if queued else "completed"
    if value.get("state") in ("failed", "unknown", "needs_attention"):
        status = "needs_review"
    return {"path": path, **value, "operation_state": status}


def execute(store, p, key, actor, signature):
    from .assistant_commands import preview, patch_for

    # A delayed publication must be rechecked against the exact instant shown for consent.
    preview_at = p.get("publication", {}).get("preview_at")
    if preview(store, p["action"], p["parameters"], preview_at=preview_at) != p:
        raise ValueError("确认后对象或权限已变化，请重新预览")
    action, data = p["action"], p["parameters"]
    if action == "create_topic":
        return assistant_settings.copy_topic(
            store.workspace,
            store.scope,
            data["name"].strip(),
            p["version"],
            key,
            actor,
            signature,
            p["source_workflow_version"],
        )
    if action in ("rename_topic", "update_settings", "restore_settings"):
        return assistant_settings.edit(
            store, patch_for(store, action, data), p["version"], key, actor, signature
        )
    table = "directory.assistant_receipts"
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        prior = receipt(db, key, signature, table)
        if prior:
            return {**prior["result"], "operation_state": prior["state"]}
        if action in ("restore_version", "publish_version", "archive"):
            if action == "archive":
                result = archive(store, db, p)
            else:
                result = assistant_flow.save(
                    db, p["nodes"], p["previous_flow"]["version"]
                )
            store.write_event(
                db,
                "assistant_change",
                {
                    "session_id": actor,
                    "action": action,
                    "request_id": key,
                    "version": result["version"],
                },
            )
            record(
                db, table, key, actor, store.scope["id"], signature, "completed", result
            )
            return result
        record(db, table, key, actor, store.scope["id"], signature, "executing", p)
    try:
        result = projected_result(action, perform(store, p, key, actor), p)
    except Exception as exc:
        # A partial external execution must never be replayed after a lost response.
        with store.connection() as db:
            record(
                db,
                table,
                key,
                actor,
                store.scope["id"],
                signature,
                "needs_review",
                {"detail": str(exc)},
            )
        raise
    with store.connection() as db:
        record(
            db,
            table,
            key,
            actor,
            store.scope["id"],
            signature,
            result["operation_state"],
            result,
        )
        store.write_event(
            db,
            "assistant_change",
            {
                "session_id": actor,
                "request_id": key,
                "action": action,
                "target": p["topic_id"],
            },
        )
    return result


def archive(store, db, approved):
    from .assistant_commands import queue_impact

    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    impact = approved["queue_impact"]
    if version != approved["version"] or queue_impact(db, impact["since"]) != impact:
        raise ValueError("规则或待执行任务已变化，请重新确认")
    if (
        db.execute("SELECT 1 FROM runs WHERE state='running'").fetchone()
        or db.execute(
            "SELECT 1 FROM actions WHERE state IN ('queued','executing','submitted','unknown')"
        ).fetchone()
    ):
        raise ValueError("存在运行中或待核对的动作")
    db.execute(
        "UPDATE directory.topics SET archived=1 WHERE id=?", (store.scope["id"],)
    )
    return {"archived": True, "version": version}
