"""Validated operations the conversational manager can preview and commit."""

from datetime import UTC, datetime
import json

from . import assistant_flow as flow
from . import assistant_settings as settings
from .assistant_scope import cutoff, fingerprint, writable_record
from .policy import local_day, now_iso, validate_policy
from .store import encoded

STRATEGY = {
    "modules",
    "work_start",
    "work_end",
    "deadline",
    "draft_goal",
    "inbox_interval",
    "priority",
    "times",
}
PERMISSIONS = {"allowed", "receive", "limits", "publish_method"}
FIELDS = {
    "configure": {
        "create_topic": {"name"},
        "rename_topic": {"name"},
        "update_settings": {"patch"},
        "restore_settings": {"version"},
        "strategy": {"patch"},
        "activate_plan": {"patch"},
        "permissions": {"patch"},
        "topic_budget": {"tokens"},
        "shared_budget": {"tokens"},
        "link_account": {"account"},
    },
    "control": {
        "pause": set(),
        "resume": set(),
        "archive": set(),
        "retry_organize": {"failed_id", "day"},
        "skip_step": {"day", "stage", "slot", "execution_id"},
        "resume_run": {"run_id"},
        "retry_step": {"run_id"},
        "retry_action": {"action_id"},
        "schedule": {"content_id"},
        "cancel_schedule": {"content_id"},
        "reschedule": {"content_id", "publish_at"},
        "calendar": {"slots", "timezone", "limit"},
        "recheck": {"action_id"},
        "conclude": {"action_id", "state", "evidence"},
        "interaction": {"message_id", "operation"},
    },
    "workflow": {"publish_version": {"nodes"}, "restore_version": {"version"}},
    "revise": {
        "draft": {
            "title",
            "text",
            "content_id",
            "cover_asset_id",
            "original",
            "source_ids",
        },
        "submit_draft": {"draft_id"},
        "generate": set(),
        "cover": {"content_id"},
        "recheck_review": {"content_id"},
        "report": {"report_id", "text", "reason", "recalculate"},
    },
}
LOW = {
    "create_topic",
    "rename_topic",
    "update_settings",
    "draft",
    "submit_draft",
    "retry_organize",
    "retry_step",
    "recheck",
    "recheck_review",
    "cover",
    "generate",
    "report",
}


def checked_args(tool, action, data):
    allowed = FIELDS.get(tool, {}).get(action)
    if allowed is None or not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("未知操作或包含越权字段")
    if len(encoded(data).encode()) > 64000:
        raise ValueError("单次变更过大，请分次处理")
    if action in ("create_topic", "rename_topic"):
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("主题名需为 1 至 120 字")
    if action in ("update_settings", "strategy", "permissions", "activate_plan"):
        fields = {
            "update_settings": settings.FIELDS - {"topic"},
            "strategy": STRATEGY,
            "activate_plan": STRATEGY | PERMISSIONS,
            "permissions": PERMISSIONS,
        }[action]
        if (
            not isinstance(data.get("patch"), dict)
            or not data["patch"]
            or set(data["patch"]) - fields
        ):
            raise ValueError("补丁包含未授权字段或为空")


def reviewed(store, identity, boundary, action_requires_review, *, preview_at=None):
    from . import content_release as release
    from . import asset_consent
    from .account_calendar import allocation

    writable_record(store, "objects", identity, boundary, "content")
    content = release.manuscript(store, identity)
    version, policy = store.policy()
    account, scope = release.account(store, policy)
    with store.connection() as db:
        previous = release.load(db, identity) or {}
        payload = {
            "content_id": identity,
            "account_scope": scope,
            "account_id": account,
            "reviewed_at": preview_at or now_iso(),
        }
        stamp, reason = allocation(store, db, policy, datetime.now(UTC), payload)
    return {
        "title": content["title"],
        "text": content["body"],
        "images": content.get("asset_ids", []),
        "account": account,
        "account_scope": scope,
        "preview_at": payload["reviewed_at"],
        "publish_at": stamp,
        "timing": reason,
        "version": version,
        "expected_revision": previous.get("revision", 0),
        "content_revision": release.fingerprint(content),
        "asset_consent": asset_consent.observe(store, content) if action_requires_review else {},
        "source_signatures": release.validate(store, content)
        if action_requires_review
        else {},
    }


def preview(store, action, data, *, preview_at=None):
    version, policy = store.policy()
    result = {
        "topic_id": store.scope["id"],
        "business_id": store.scope["business_id"],
        "run_epoch": store.scope["run_epoch"],
        "topic": policy["topic"],
        "version": version,
        "action": action,
        "parameters": data,
    }
    since = cutoff(store.workspace)
    settings_preview(store, action, data, policy, since, result)
    controls_preview(store, action, data, policy, since, result, preview_at=preview_at)
    output_preview(store, action, data, since, result)
    target_preview(store, action, data, policy, since, result)
    return result


def queue_impact(db, since):
    actions = list(
        db.execute("SELECT id,created FROM actions WHERE state='queued' ORDER BY id")
    )
    commands = list(
        db.execute("""SELECT c.id,b.created FROM commands c LEFT JOIN assistant_command_birth b ON b.id=c.id
        WHERE c.state='queued' ORDER BY c.id""")
    )
    if any(not created or created < since for _, created in actions + commands):
        raise ValueError("存在上线前的排队操作，请先在原工作台处理")
    return {
        "actions": [r[0] for r in actions],
        "commands": [r[0] for r in commands],
        "since": since,
    }


def settings_preview(store, action, data, policy, since, result):
    if action in (
        "update_settings",
        "rename_topic",
        "strategy",
        "permissions",
        "restore_settings",
        "activate_plan",
    ):
        patch = patch_for(store, action, data)
        if action == "activate_plan":
            patch = {**patch, "enabled": True, "paused": False}
        after = validate_policy({**policy, **patch})
        result["changes"] = {k: {"before": policy[k], "after": after[k]} for k in patch}
        if action in ("strategy", "permissions", "activate_plan"):
            with store.connection() as db:
                result["queue_impact"] = queue_impact(db, since)
    if action == "create_topic":
        with store.connection() as db:
            result["source_workflow_version"] = flow.current(db)["version"]
    if action in ("publish_version", "restore_version"):
        with store.connection() as db:
            result["previous_flow"] = flow.current(db)
            result["nodes"] = (
                flow.validate(data["nodes"])
                if action == "publish_version"
                else old_flow(db, data["version"])
            )
        for n in result["nodes"] or []:
            if n["type"] not in flow.CUSTOM and not policy["modules"].get(n["id"]):
                raise ValueError("请先启用流程中包含的内置模块")


def controls_preview(store, action, data, policy, since, result, *, preview_at=None):
    if action == "reschedule":
        from .assistant_calendar import inspect

        writable_record(store, "objects", data["content_id"], since, "content")
        with store.connection() as db:
            result["reschedule"] = inspect(
                store, data["content_id"], data["publish_at"], db
            )
        from .content_release import manuscript

        post = manuscript(store, data["content_id"])
        result["publication"] = {
            "account": result["reschedule"]["account"],
            "publish_at": result["reschedule"]["after"],
            "title": post["title"],
            "text": post["body"],
            "images": post.get("asset_ids", []),
        }
    if action == "cancel_schedule":
        from .content_release import load

        writable_record(store, "objects", data["content_id"], since, "content")
        with store.connection() as db:
            release = load(db, data["content_id"])
        if not release:
            raise ValueError("稿件没有排期")
        result["release"] = release
    if action == "schedule":
        result["publication"] = reviewed(store, data["content_id"], since, True, preview_at=preview_at)
        if not result["publication"]["publish_at"]:
            raise ValueError(result["publication"]["timing"] or "没有可确认的发送时段")
    if action == "calendar":
        from .account_calendar import settings as calendar, account_key

        with store.connection() as db:
            result["current_calendar"] = calendar(store, db, policy)
            result["calendar_fence"] = {
                "account": account_key(store, db),
                "revision": result["current_calendar"]["revision"],
            }
    if action == "link_account":
        result["current_account"] = store.scope["account"]
    if action in ("pause", "archive", "resume"):
        with store.connection() as db:
            result["queue_impact"] = queue_impact(db, since)
        result["current_state"] = {
            "enabled": policy["enabled"],
            "paused": policy["paused"],
        }
        with store.connection() as db:
            if db.execute(
                "SELECT 1 FROM actions WHERE state='queued' AND created<?", (since,)
            ).fetchone():
                raise ValueError("存在上线前的排队动作，请在原工作台处理")
    if action in ("topic_budget", "shared_budget"):
        from .model_budget_settings import read_topic, read, validate

        snapshot = read_topic(store) if action == "topic_budget" else read(store)
        result["budget"] = {k: snapshot[k] for k in ("config", "version")}
        validate({"tokens": data["tokens"]})


def output_preview(store, action, data, since, result):
    if data.get("content_id") and action not in ("schedule", "cancel_schedule"):
        from .content_release import fingerprint as revision

        row = writable_record(store, "objects", data["content_id"], since, "content")
        result["content_revision"] = revision(json.loads(row["data"]))
    if data.get("draft_id"):
        from .writing_drafts import key

        draft = json.loads(
            writable_record(
                store, "objects", key(data["draft_id"]), since, "writing_draft"
            )["data"]
        )
        result["draft_revision"] = draft["revision"]
        parent = draft.get("origin", {}).get("content_id")
        if parent and (
            draft.get("last_submission")
            or not (draft.get("copied_from") or draft.get("folder_revision"))
        ):
            from .content_release import load

            writable_record(store, "objects", parent, since, "content")
            with store.connection() as db:
                result["previous_release"] = load(db, parent)

    if action == "report":
        row = writable_record(store, "objects", data["report_id"], since)
        if row["kind"] not in ("report", "analytics_report", "industry_report"):
            raise ValueError("请指定运营或分析报告")
        result["report_kind"] = row["kind"]
        result["source_revision"] = fingerprint(row["data"])


def require_new_batch(store, day, slot, since):
    if slot.startswith("manual:"):
        writable_record(store, "objects", slot.split(":retry:")[0], since, "manual_run")
    elif slot.startswith(("daily:", "poll:")):
        with store.connection() as db:
            old = db.execute(
                "SELECT 1 FROM runs WHERE day=? AND started<? AND (slot LIKE 'daily:%' OR slot LIKE 'poll:%') LIMIT 1",
                (day, since),
            ).fetchone()
        if old:
            raise ValueError("上线前已开始的批次只读")


def target_preview(store, action, data, policy, since, result):
    if "action_id" in data:
        row = writable_record(store, "actions", data["action_id"], since)
        result["platform_action"] = {
            k: row[k] for k in ("kind", "state", "target", "created")
        }
        result["evidence_version"] = fingerprint(row)
    if "failed_id" in data or "run_id" in data:
        row = writable_record(
            store, "runs", data.get("failed_id") or data["run_id"], since
        )
        result["run_state"] = row["state"]
        require_new_batch(store, row["day"], row["slot"], since)
    if action == "resume_run":
        from .execution_pause import load

        pause = load(store, row["id"]) or load(store, row["slot"])
        if not pause or pause["state"] != "paused":
            raise ValueError("指定运行没有可恢复的暂停记录")
        result.update(resume_key=pause["id"], pause_revision=pause["revision"])
    if action == "skip_step":
        from .upcoming import upcoming

        view = upcoming(store)
        match = next(
            (
                s
                for s in [*view["steps"], *view["manual"]]
                if all(
                    s.get(k) == data.get(k)
                    for k in ("day", "stage", "slot", "execution_id")
                )
            ),
            None,
        )
        if not match or match["day"] < since[:10]:
            raise ValueError("步骤不存在、属于旧批次或已开始")
        require_new_batch(store, match["day"], match["slot"], since)
        result["step"] = match
    if action == "retry_step":
        from .assistant_retry import check

        check(store, row, policy, datetime.now(UTC))
    if (
        action == "retry_action"
        and result["platform_action"]["state"] != "confirmed_not_published"
    ):
        raise ValueError("须先核验原动作并确认尚未执行")
    if action == "retry_action":
        from .resume_actions import _proved_unsubmitted

        with store.connection() as db:
            if not _proved_unsubmitted(db, row, json.loads(row["result"])):
                raise ValueError("缺少未提交的执行证据，请先复核原动作")
        payload = json.loads(row["data"])
        result["external_target"] = {
            "account": payload.get("account_id"),
            "content": payload.get("content"),
            "target": payload.get("target"),
        }
    if action == "interaction":
        if data.get("operation") not in (
            "generate",
            "approve",
            "execute",
            "reject",
            "verify_review",
            "retry_review",
        ):
            raise ValueError("互动操作无效")
        from .message_review import initialize, owned, review_record

        initialize(store)
        with store.connection() as db:
            row = owned(store, db, data["message_id"])
            # Persisted intake timestamp belongs to the local inventory row.
            if not row["created"] or row["created"] < since:
                raise ValueError("上线前的互动只读")
            result["interaction"] = {
                "account": row["account"],
                "target": row["target"],
                "revision": row["revision"],
                "proposal": review_record(row),
            }


def patch_for(store, action, data):
    if action == "rename_topic":
        return {"topic": data["name"].strip()}
    if action == "restore_settings":
        with store.connection() as db:
            row = db.execute(
                "SELECT data FROM objects WHERE kind='policy' AND id=?",
                (f"policy:{data['version']}",),
            ).fetchone()
        if not row:
            raise ValueError("找不到设置快照")
        saved = json.loads(row[0])["policy"]
        return {k: saved[k] for k in settings.FIELDS}
    return data["patch"]


def old_flow(db, version):
    if version == 0:
        return None
    row = db.execute(
        "SELECT data FROM objects WHERE kind='workflow_version' AND id=?",
        (f"workflow:{version}",),
    ).fetchone()
    if not row:
        raise ValueError("流程版本不存在")
    return json.loads(row[0])["nodes"]
