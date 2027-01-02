"""One optional recovery read and two optional samples, without publication rights."""

from datetime import UTC, datetime, timedelta

from .metric_samples import instant
from .policy import local_day

READ_GRACE = timedelta(minutes=30)
RECHECK_STOPPED = "原核对条件已变化或超时，请只读核对原作品，勿重发"

# Updating a plan also cancels pending uploads via the normal command lifecycle.
# Expired approvals must not keep raw clips in the topic database.
SCHEMA = """
CREATE TABLE IF NOT EXISTS site_clips(id TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TRIGGER IF NOT EXISTS site_release_policy AFTER UPDATE OF version ON settings
WHEN NEW.version != OLD.version BEGIN
    UPDATE objects SET data=json_set(data,'$.state','cancelled','$.detail','计划已变化，请重新批准',
                                   '$.revision',json_extract(data,'$.revision')+1)
      WHERE kind='site_release' AND json_extract(data,'$.state')='scheduled';
    UPDATE objects SET data=json_remove(json_set(data,'$.track',0,'$.revision',json_extract(data,'$.revision')+1),
                                        '$.next_check')
      WHERE kind='site_release' AND json_extract(data,'$.track')=1;
    DELETE FROM site_clips WHERE NOT EXISTS(
      SELECT 1 FROM objects WHERE kind='site_release' AND json_extract(data,'$.video')=site_clips.id
      AND json_extract(data,'$.state') IN ('scheduled','queued'));
END;
CREATE TRIGGER IF NOT EXISTS site_recheck_policy AFTER UPDATE OF version ON settings
WHEN NEW.version != OLD.version BEGIN
    UPDATE objects SET data=json_remove(json_set(data,'$.auto_check',0,'$.revision',json_extract(data,'$.revision')+1),
                                        '$.reconcile_at')
      WHERE kind='site_release' AND json_extract(data,'$.auto_check')=1;
END;
CREATE TRIGGER IF NOT EXISTS site_cancel_background_check BEFORE UPDATE OF state ON commands
WHEN NEW.kind='site_publish' AND NEW.state='cancelled' AND NEW.worker IS NULL
  AND (json_extract(NEW.payload,'$.reconcile')=1 OR json_extract(NEW.payload,'$.sampling') IS NOT NULL)
BEGIN
    UPDATE objects SET data=json_remove(json_set(data,'$.auto_check',0,'$.track',0),
                                         '$.reconcile_at','$.next_check','$.next_hours')
      WHERE id=json_extract(NEW.payload,'$.site_release') AND kind='site_release' AND json_extract(data,'$.command')=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS site_release_cancel AFTER UPDATE OF state ON commands
WHEN NEW.kind='site_publish' AND NEW.state='cancelled' AND NEW.worker IS NULL BEGIN
    UPDATE objects SET data=json_remove(json_set(data,'$.state',
        CASE WHEN json_extract(data,'$.url') IS NOT NULL THEN 'published'
             WHEN json_extract(data,'$.checking')=1 THEN 'unknown' ELSE 'cancelled' END,
        '$.detail','任务已取消','$.revision',json_extract(data,'$.revision')+1),'$.command')
      WHERE id=json_extract(NEW.payload,'$.site_release') AND kind='site_release' AND json_extract(data,'$.command')=NEW.id;
    DELETE FROM site_clips WHERE id=json_extract(NEW.payload,'$.video') AND NOT EXISTS(
      SELECT 1 FROM objects WHERE kind='site_release' AND json_extract(data,'$.video')=site_clips.id
      AND json_extract(data,'$.state') IN ('scheduled','queued'));
END;
"""


def next_sample(row, now, *, completed=0):
    if not row.get("track") or not row.get("first_seen"):
        return
    start = instant(row["first_seen"])
    for hours in (1, 24):
        due = start + timedelta(hours=hours)
        if hours > completed and now <= due + READ_GRACE:
            row.update(next_check=due.isoformat(), next_hours=hours)
            return
    stop(row)


def stop(row):
    row["track"] = False
    row.pop("next_check", None)
    row.pop("next_hours", None)


def stop_recheck(row):
    row["auto_check"] = False
    row.pop("reconcile_at", None)


def _recovery_time(store, db, row, now):
    from .web_control import revision

    # Read the issuing command, including for releases saved by earlier clients.
    # A scheduled publication acquires this binding when it actually enters the queue.
    original = db.execute(
        """SELECT expires,coalesce(json_extract(payload,'$.web_revision'),0)
           FROM commands WHERE id=? AND kind='site_publish'
             AND json_extract(payload,'$.site_release')=? AND json_extract(payload,'$.verify_only')=0""",
        (row.get("attempt"), row["id"]),
    ).fetchone()
    if not original or original[1] != revision(store, db):
        return None
    # A delayed expiry sweep after sleep cannot grant a new half-hour window.
    due_at = min(now, datetime.fromtimestamp(original[0], UTC)) + timedelta(minutes=1)
    return due_at if now - due_at <= READ_GRACE else None


def schedule_recheck(store, db, row, now):
    due_at = _recovery_time(store, db, row, now)
    if due_at is None:
        stop_recheck(row)
        row["detail"] = RECHECK_STOPPED
        return
    row["reconcile_at"] = due_at.isoformat()
    row["detail"] = "未收到完整回执，约一分钟后只读核对一次，勿重发"


def verify_window(store, db, row, payload, now):
    """Queueing near the deadline does not extend the authorized browser read."""
    if payload.get("reconcile"):
        when = instant(row.get("reconcile_at"))
        if not row.get("auto_check") or _recovery_time(store, db, row, now) is None:
            raise ValueError(RECHECK_STOPPED)
    elif payload.get("sampling"):
        when = instant(row.get("next_check"))
        if not row.get("track") or row.get("next_hours") != payload["sampling"]:
            raise ValueError("定时采样已停止")
    else:
        return
    if not when or now > when + READ_GRACE:
        raise ValueError("本次自动读取已超时，请手动核对原作品")


def withdraw(db, row, *, recheck=False):
    """A manual recheck or initial publication is separate from background reads."""
    if recheck:
        stop_recheck(row)
    else:
        stop(row)
    command = row.get("command")
    if not command or not row.get("checking"):
        return
    request = db.execute(
        """SELECT json_extract(payload,'$.reconcile'),json_extract(payload,'$.sampling')
           FROM commands WHERE id=? AND kind='site_publish'""",
        (command,),
    ).fetchone()
    if not request or not (request[0] if recheck else request[1]):
        return
    db.execute(
        "UPDATE commands SET state='cancelled' WHERE id=? AND state='queued' AND worker IS NULL",
        (command,),
    )
    # A running worker can still acknowledge cancellation but cannot update
    # this release or overwrite a later read after the command is detached.
    row.pop("command")
    row.update(state="unknown" if recheck else "published", checking=False)


def _candidate(db, now):
    return db.execute(
        """SELECT id, CASE WHEN json_extract(data,'$.state')='unknown'
                          THEN json_extract(data,'$.reconcile_at')
                          ELSE json_extract(data,'$.next_check') END AS due_at
            FROM objects WHERE kind='site_release' AND (
              (json_extract(data,'$.state')='published' AND json_extract(data,'$.track')=1)
              OR (json_extract(data,'$.state')='unknown' AND json_extract(data,'$.auto_check')=1))
              AND due_at<=? ORDER BY due_at,rowid LIMIT 1""",
        (now.isoformat(),),
    ).fetchone()


def _eligible(store, db, row, now):
    from .site_manuscript import options, policy_for

    _, policy = policy_for(store, db)
    if policy["deadline"] and local_day(policy, now) > policy["deadline"][:10]:
        return False
    return any(option["binding"] == row["binding"] for option in options(store, db))


def due(store, db, now):
    from .site_publications import _enqueue, load, save
    from .web_control import block_reason
    from .execution_pause import ExecutionPaused

    result = _candidate(db, now)
    if not result or not store.online():
        return False
    db.execute("BEGIN IMMEDIATE")
    row = load(db, result[0])
    recovery = row["state"] == "unknown"
    when = row.get("reconcile_at" if recovery else "next_check")
    if (
        row["state"] not in ("published", "unknown")
        or not when
        or when != result[1]
        or not row.get("auto_check" if recovery else "track")
        or block_reason(db)
    ):
        return False
    if now - instant(when) > READ_GRACE:
        if recovery:
            stop_recheck(row)
            row["detail"] = "已错过自动核对时间，请只读核对原作品，勿重发"
        else:
            row["detail"] = "已错过公开计数采样时间，保留上次读数"
            next_sample(row, now, completed=row["next_hours"])
        save(db, row)
        return True
    if recovery and _recovery_time(store, db, row, now) is None:
        stop_recheck(row)
        row["detail"] = RECHECK_STOPPED
        save(db, row)
        return True
    if not _eligible(store, db, row, now):
        stop(row)
        stop_recheck(row)
        row["detail"] = "账号或计划已变化，停止自动读取"
        save(db, row)
        return True
    try:
        if not recovery:
            row["sampling"] = row["next_hours"]
        _enqueue(store, db, row, now, checking=True, reconcile=recovery)
    except ExecutionPaused:
        return False
    return True
