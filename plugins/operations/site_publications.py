"""Per-site publication approvals and schedules, independent of the XHS calendar."""

from datetime import datetime, timedelta, UTC
import json
import time
from uuid import uuid4

from . import (
    account_calendar,
    phone_control,
    site_approval_receipts,
    site_manuscript as manuscript,
    site_tracking,
    web_control,
)
from .execution import principals
from .metric_samples import instant
from .policy import local_day
from .store import encoded
from .web_automation import digest
from .workspace_execution import charge, check_running

KIND = "site_release"
STALE = "原发布记录已变化，请刷新后核对"
SCHEDULE_GRACE = timedelta(minutes=30)
ACTIVE = {"scheduled", "queued", "running", "unknown", "published", "checking"}


def save(db, record):
    record["revision"] += 1
    db.execute(
        "INSERT INTO objects VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
        (record["id"], KIND, encoded(record), record["created"]),
    )


def load(db, key):
    row = db.execute(
        "SELECT data FROM objects WHERE kind=? AND id=?", (KIND, key)
    ).fetchone()
    if not row:
        raise ValueError(STALE)
    return json.loads(row[0])


def _permit(db, command, operation):
    return (
        db.execute(
            """SELECT 1 FROM write_permits p JOIN write_attempts w ON w.id=p.attempt
                         WHERE w.command_id=? AND p.operation=?""",
            (command, operation),
        ).fetchone()
        is not None
    )


def progress(db, row):
    """Project an elapsed command before the worker's next sweep, without writing on GET."""
    if not row.get("command"):
        return {"state": row["state"]}
    current = db.execute(
        "SELECT state,expires,worker FROM commands WHERE id=? AND kind='site_publish'", (row["command"],)
    ).fetchone()
    if current and current["state"] in ("queued", "running"):
        if current["expires"] > time.time():
            return {"state": "checking" if row["checking"] else current["state"]}
        if row["checking"]:
            if row.get("url"):
                return dict(state="published", timeout="check", detail="公开数据读取超时，保留上次核对记录")
            return dict(state="unknown", timeout="check", detail="只读核对超时，原发布结果仍未确认，勿重发")
        if (current["state"] == "queued" and current["worker"] is None
                and not _permit(db, row["command"], "site.publish")):
            return dict(state="blocked", timeout="pickup", detail="等待领取超时，网页尚未执行。可结束此任务后重新核对")
        # Expiry of a claimed write is uncertain even if only the upload was observed.
        return dict(state="unknown", timeout="send", detail="网页领取后超时，请只读核对原作品，勿重复发布")
    if row["checking"]:
        return {"state": "published" if row.get("url") else "unknown"}
    return {"state": "unknown" if _permit(db, row["command"], "site.publish") else "blocked"}


def _entries(db, identity):
    for (data,) in db.execute(
        """SELECT data FROM objects WHERE kind=? AND json_extract(data,'$.content_id')=?
                               ORDER BY rowid DESC""",
        (KIND, identity),
    ):
        row = json.loads(data)
        row.update(progress(db, row))
        yield row


def _public(row):
    return {
        key: row[key]
        for key in (
            "id",
            "site",
            "name",
            "account_id",
            "at",
            "revision",
            "state",
            "timeout",
            "detail",
            "url",
            "counts",
            "checked_at",
            "video",
            "title",
            "next_check",
            "reconcile_at",
            "content_id",
        )
        if key in row
    }


def _offer(option, entries, web_revision):
    # A stale approval dialog must not re-arm a cancelled or failed distribution.
    prior = [(r["id"], r["revision"]) for r in entries if r["site"] == option["site"]]
    # Bind the open dialog only. Confirmed schedules retain their independent account binding.
    return digest([option["binding"], prior, web_revision])


def catalog(store, identity):
    with store.connection() as db:
        db.execute("BEGIN")
        version, policy = manuscript.policy_for(store, db)
        view = {
            "approval_protocol": 1,
            "releases": [_public(row) for row in _entries(db, identity)],
            "options": [],
            "timezone": policy["timezone"],
            "limit": policy["limits"]["publish"],
        }
        try:
            current = manuscript.edition(store, db, identity, version, policy)
            _enabled(policy)
            if reason := web_control.block_reason(db):
                raise ValueError(reason)
        except ValueError as exc:
            return {**view, "problem": str(exc)}
        web_revision = web_control.revision(store, db)
        options = [
            {**option, "binding": _offer(option, view["releases"], web_revision)}
            for option in manuscript.options(store, db)
        ]
        from .site_inspection import results

        return {
            **view,
            **current,
            "options": options,
            "inspections": results(db, identity, current["review"], options),
        }


def _enabled(policy):
    if not policy["enabled"] or policy["paused"] or not policy["web_distribution"]:
        raise ValueError("请先启用工作计划，并在日常操作中开启跨平台分发")
    if policy["limits"]["publish"] < 1:
        raise ValueError("每日发布额度为零")


def _current(store, db, row, *, writing):
    version, policy = manuscript.policy_for(store, db)
    _enabled(policy)
    check_running(store, web=True, db=db)
    live = next(
        (o for o in manuscript.options(store, db) if o["site"] == row["site"]), None
    )
    if (
        not live
        or row["account_id"] != live["account_id"]
        or row["origin"] != live["origin"]
        or store.scope["account"] != row["slot"]
    ):
        raise ValueError(manuscript.ACCOUNT)
    if not writing:
        return policy, live
    if row["binding"] != live["binding"]:
        raise ValueError(manuscript.ACCOUNT)
    current = manuscript.edition(store, db, row["content_id"], version, policy)
    if current["review"] != row["review"]:
        raise ValueError(manuscript.STALE)
    if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
        raise ValueError("运营目标已过期")
    return policy, current


def _duplicate(store, db, row):
    previous = db.execute(
        """SELECT topic,record FROM directory.principal_targets
        WHERE platform=? AND principal=? AND operation=? AND target_hash=?""",
        principals.key(row, "publish"),
    ).fetchall()
    for topic, command in previous:
        if topic != store.scope["id"] or _permit(db, command, "site.publish"):
            raise ValueError("同账号已有相同作品的发布记录，请先核对，禁止重复提交")
        live = db.execute(
            "SELECT state FROM commands WHERE id=?", (command,)
        ).fetchone()
        if not live or live[0] in ("queued", "running"):
            raise ValueError("同账号已有相同作品的发布任务")


def _queue_seconds(db, row, now, checking):
    from .browser_timing import EXECUTION_SECONDS

    if checking:
        return 120
    # All selected sites share one browser slot. Only extend the admission
    # wait behind earlier work, never the actual upload or submit permit.
    ahead = db.execute(
        """SELECT count(*) FROM commands WHERE kind='site_publish'
           AND state IN ('queued','running') AND expires>?""",
        (time.time(),),
    ).fetchone()[0]
    remaining = (instant(row["at"]) + SCHEDULE_GRACE - now).total_seconds()
    if remaining <= 0:
        raise ValueError("已错过排期窗口，请重新批准")
    return min(remaining, 120 + ahead * EXECUTION_SECONDS)


def _enqueue(store, db, row, now, *, checking=False, reconcile=False):
    from .automatic_schedule import topic_capacity

    policy, checked = _current(store, db, row, writing=not checking)
    day = local_day(policy, now)
    key = uuid4().hex
    payload = {
        k: row[k]
        for k in (
            "account_id",
            "target",
            "origin",
            "media",
            "content_id",
            "title",
            "body",
            "video",
        )
    }
    payload.update(
        platform=row["site"],
        kind="publish",
        site_release=row["id"],
        verify_only=checking,
        policy_version=db.execute("SELECT version FROM settings").fetchone()[0],
        business_id=store.scope["business_id"],
        topic_id=store.scope["id"],
        run_epoch=store.scope["run_epoch"],
    )
    if checking:
        payload["read_binding"] = checked["binding"]
        if reconcile:
            payload["reconcile"] = True
        else:
            site_tracking.stop_recheck(row)
    if not checking:
        _duplicate(store, db, {**row, "platform": row["site"]})
        if topic_capacity(policy, day, db) < 1:
            raise ValueError("已达到主题每日发布额度")
        account_calendar.enforce_limit(store, db, policy)
        payload["day"] = day
        payload["formats"] = manuscript.formats(checked, row.get("video"))
        charge(
            store,
            db,
            day,
            "publish",
            identity=key,
            account=row["slot"],
            payload=payload,
        )
    elif row.get("url"):
        payload["url"] = row["url"]
        if hours := row.pop("sampling", None):
            payload["sampling"] = hours
    request = phone_control.stamp(store, db, payload, writing=not checking)
    db.execute(
        "INSERT INTO commands VALUES (?,NULL,'site_publish',?,'queued',NULL,?,'{}')",
        (key, encoded(request), time.time() + _queue_seconds(db, row, now, checking)),
    )
    row.update(
        command=key,
        checking=checking,
        state="checking" if checking else "queued",
        detail="等待读取原作品" if checking else "等待桌面执行",
    )
    if not checking:
        row["attempt"] = key
    save(db, row)


def selected_destinations(store, db, identity, body):
    if reason := web_control.block_reason(db):
        raise ValueError(reason)
    web_revision = web_control.revision(store, db)
    previous = list(_entries(db, identity))
    selected = body.get("targets")
    options = {item["site"]: item for item in manuscript.options(store, db)}
    if (
        not isinstance(selected, dict)
        or not selected
        or any(
            site not in options or token != _offer(options[site], previous, web_revision)
            for site, token in selected.items()
        )
    ):
        raise ValueError("分发平台、账号、排期或接管状态已变化，请刷新后重新核对")
    return selected, options, previous


def _approve(store, db, identity, body, now, video):
    version, policy = manuscript.policy_for(store, db)
    _enabled(policy)
    current = manuscript.edition(store, db, identity, version, policy)
    if body.get("confirmed") is not True or body.get("review") != current["review"]:
        raise ValueError(manuscript.STALE)
    at = instant(body["at"]) if body.get("at") else now
    if (
        not at
        or at < now
        or (policy["deadline"] and local_day(policy, at) > policy["deadline"][:10])
    ):
        raise ValueError("请选择有效且在目标期限内的发布时间")
    selected, options, previous = selected_destinations(store, db, identity, body)
    if len(selected) > policy["limits"]["publish"]:
        raise ValueError("所选平台数超过主题每日发布额度")
    if any(
        r["site"] in selected
        and r["account_id"] == options[r["site"]]["account_id"]
        and r["state"] in ACTIVE
        for r in previous
    ):
        raise ValueError("该稿件已有同一平台账号的排期或发布记录，请核对原任务")
    clip = video[0] if video else ""
    media = [clip] if clip else [f["id"] for f in current["files"]]
    if video:
        db.execute("INSERT OR IGNORE INTO site_clips VALUES (?,?)", video)
    target = digest(
        ["site_publish", current["title"].strip(), current["body"].strip(), media]
    )
    releases = []
    for site in selected:
        row = {
            **options[site],
            "id": "site-release:" + uuid4().hex,
            "content_id": identity,
            "review": current["review"],
            "title": current["title"],
            "body": current["body"],
            "media": media,
            "video": clip,
            "target": target,
            "slot": store.scope["account"],
            "track": body.get("track") is True,
            "auto_check": body.get("auto_check") is True,
            "state": "scheduled",
            "created": now.isoformat(),
            "revision": 0,
            "at": at.isoformat(),
            "detail": "已批准，等待排期",
        }
        if at <= now:
            _enqueue(store, db, row, now)
        else:
            _duplicate(store, db, {**row, "platform": site})
            save(db, row)
        releases.append(row["id"])
    return releases


def _cancel(db, row):
    status = progress(db, row)
    cancellable = status["state"] in ("scheduled", "queued", "running") or status.get("timeout") == "pickup"
    if not cancellable or _permit(db, row.get("command"), "site.publish"):
        raise ValueError("已进入提交或任务已结束，只能核对结果")
    if command := row.pop("command", None):
        db.execute(
            "UPDATE commands SET state='cancelled' WHERE id=? AND state='queued'",
            (command,),
        )
    detail = "已结束未领取的分发，网页未执行" if status.get("timeout") == "pickup" else "已取消后续发布，网站可能保留已上传的草稿"
    row.update(state="cancelled", detail=detail)
    save(db, row)
    release_clip(db, row)


def release_clip(db, row):
    if row.get("video"):
        db.execute(
            """DELETE FROM site_clips WHERE id=? AND NOT EXISTS(
          SELECT 1 FROM objects WHERE kind='site_release' AND json_extract(data,'$.video')=site_clips.id
            AND json_extract(data,'$.state') IN ('scheduled','queued'))""",
            (row["video"],),
        )


def _manual_check(store, db, row, now):
    from .command_interruptions import expire

    status = progress(db, row)
    if status["state"] not in ("unknown", "published"):
        raise ValueError(STALE)
    if status.get("timeout"):
        # Replacing the pointer first would orphan the original lease and
        # prevent a timed-out sample from advancing to its next window.
        expire(store, db, command_id=row["command"])
        settled = load(db, row["id"])
        if (settled["revision"] != row["revision"] + 1 or settled.get("command")
                or settled["state"] not in ("unknown", "published")):
            raise ValueError(STALE)
        row = settled
    _enqueue(store, db, row, now, checking=True)


def change(store, identity, body):
    action = body.get("action")
    video = (
        manuscript.video_file(body["video"])
        if action == "approve" and "video" in body
        else None
    )
    now = datetime.now(UTC)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        manuscript.policy_for(store, db)
        if action == "approve":
            fields = site_approval_receipts.prepare(db, body, video)
            releases = _approve(store, db, identity, body, now, video)
            site_approval_receipts.record(store, db, identity, fields, releases)
        elif action == "inspect":
            from .site_inspection import enqueue

            enqueue(store, db, identity, body)
        else:
            row = load(db, body["release"])
            if row["content_id"] != identity or row["revision"] != body.get("revision"):
                raise ValueError(STALE)
            if action == "cancel":
                _cancel(db, row)
            elif action == "stop_tracking" and row.get("track"):
                site_tracking.withdraw(db, row)
                row["detail"] = "已停止定时采样，保留上次核对结果"
                save(db, row)
            elif action == "stop_recheck" and row.get("reconcile_at"):
                site_tracking.withdraw(db, row, recheck=True)
                row["detail"] = "已停止自动核对，请只读核对原作品，勿重发"
                save(db, row)
            elif action == "check":
                _manual_check(store, db, row, now)
            else:
                raise ValueError(STALE)
    return catalog(store, identity)


def due(store, now):
    if not store.workspace:
        return False
    now = now.astimezone(UTC)
    with store.connection() as db:
        data = db.execute(
            """SELECT id FROM objects WHERE kind='site_release'
            AND json_extract(data,'$.state')='scheduled' AND json_extract(data,'$.at')<=?
            ORDER BY json_extract(data,'$.at'),rowid LIMIT 1""",
            (now.astimezone(UTC).isoformat(),),
        ).fetchone()
        if not data:
            return site_tracking.due(store, db, now)
        if not store.online():
            return False
        db.execute("BEGIN IMMEDIATE")
        row = load(db, data[0])
        if row["state"] != "scheduled" or web_control.block_reason(db):
            return False
        try:
            db.execute("SAVEPOINT dispatch_site")
            if now - instant(row["at"]) >= SCHEDULE_GRACE:
                raise ValueError("错过发布时间超过 30 分钟，请重新批准")
            _enqueue(store, db, row, now)
        except (ValueError, OSError) as exc:
            db.execute("ROLLBACK TO dispatch_site")
            row.update(state="blocked", detail=str(exc))
            save(db, row)
            release_clip(db, row)
    return True


def verify(store, db, command, payload):
    row = load(db, payload["site_release"])
    if (
        row.get("command") != command["id"]
        or row["checking"] != payload["verify_only"]
        or web_control.interruption(store, db, payload, writing=not row["checking"])
    ):
        raise ValueError(STALE)
    if any(
        payload.get(k) != row[k]
        for k in (
            "target",
            "origin",
            "account_id",
            "content_id",
            "body",
            "media",
            "video",
            "title",
        )
    ):
        raise ValueError(STALE)
    if row["site"] != payload.get("platform") or row["slot"] != store.scope["account"]:
        raise ValueError(STALE)
    if row["checking"]:
        site_tracking.verify_window(store, db, row, payload, datetime.now(UTC))
    if (
        not row["checking"]
        and time.time() >= (instant(row["at"]) + SCHEDULE_GRACE).timestamp()
    ):
        raise ValueError("已错过排期窗口，不能继续发布")
    _, current = _current(store, db, row, writing=not row["checking"])
    if row["checking"] and current["binding"] != payload.get("read_binding"):
        raise ValueError(manuscript.ACCOUNT)
    return row, current


def check(store, body):
    with store.connection() as db:
        db.execute("BEGIN")
        cmd = db.execute(
            """SELECT * FROM commands WHERE id=? AND kind='site_publish'
            AND worker=? AND state='running' AND expires>?""",
            (body["id"], body["worker"], time.time()),
        ).fetchone()
        if not cmd:
            raise ValueError(STALE)
        verify(store, db, cmd, json.loads(cmd["payload"]))
    return {"ok": True}


def prepare(store, body):
    from .business_run import permit_submit

    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        command = db.execute(
            "SELECT * FROM commands WHERE id=? AND kind='site_publish' AND worker=? AND state='running'",
            (body["id"], body["worker"]),
        ).fetchone()
        if not command:
            raise ValueError(STALE)
        payload = json.loads(command["payload"])
        row, current = verify(store, db, command, payload)
        if row["checking"]:
            raise ValueError("核对任务不能上传")
        permit = permit_submit(
            store,
            db,
            command["id"],
            body["worker"],
            store.scope["run_epoch"],
            write_attempt=body["write_attempt"],
            step="prepare",
        )
        files = manuscript.media_files(store, db, row, current)
        return {"permit": permit, "files": files}
