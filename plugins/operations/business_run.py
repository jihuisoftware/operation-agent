"""One durable operations owner for the profiles served by a backend."""

import sqlite3
import time
from contextlib import closing

from .storage_locks import lock_wait


def database(root):
    from hermes_constants import get_default_hermes_root

    if root.parent.name == "plugin-data" and root.name == "operations":
        base = (
            get_default_hermes_root(home=root.parent.parent)
            / "plugin-data"
            / "operations"
        )
    else:
        base = root
    base.mkdir(parents=True, exist_ok=True)
    return base / "operator.db"


def _migration_owner(directory):
    paths = {directory.path}
    base = directory.operator_db.parent
    if base.parent.name == "plugin-data":
        paths.add(base / "workspaces.db")
        from hermes_constants import named_profile_is_live

        paths.update(
            path
            for path in base.parent.parent.glob(
                "profiles/*/plugin-data/operations/workspaces.db"
            )
            if path.resolve() == path and named_profile_is_live(path.parents[2])
        )
    eligible, enabled, known = set(), set(), set()
    for path in paths:
        if not path.is_file() or path.is_symlink():
            continue
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=lock_wait())) as db:
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if not {"businesses", "topics"} <= tables:
                continue
            known.update(
                (str(path.parent), r[0])
                for r in db.execute("SELECT id FROM businesses")
            )
            for business, topic_file in db.execute(
                "SELECT b.id,t.file FROM businesses b JOIN topics t ON t.business_id=b.id "
                "WHERE b.archived=0 AND b.paused=0 AND t.archived=0"
            ):
                key = (str(path.parent), business)
                eligible.add(key)
                topic = path.parent / topic_file
                if (
                    topic.is_file()
                    and topic.resolve() == topic
                    and topic.parent == path.parent / "topics"
                ):
                    with closing(
                        sqlite3.connect(topic.as_uri() + "?mode=ro", uri=True, timeout=lock_wait())
                    ) as ledger:
                        if not ledger.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
                        ).fetchone():
                            continue
                        if ledger.execute(
                            "SELECT 1 FROM settings WHERE json_extract(data,'$.enabled')=1 "
                            "AND json_extract(data,'$.paused')=0"
                        ).fetchone():
                            enabled.add(key)
    choices = enabled or eligible
    return (next(iter(choices)) if len(choices) == 1 else ("", "")), known


def initialize(directory):
    with closing(sqlite3.connect(directory.operator_db, timeout=lock_wait(30))) as db, db:
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='submissions'"
        ).fetchone():
            return
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS owner(singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
            "directory TEXT NOT NULL,business TEXT NOT NULL,epoch INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS departures(directory TEXT,business TEXT,epoch INTEGER,PRIMARY KEY(directory,business))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS submissions(command TEXT PRIMARY KEY,epoch INTEGER,expires REAL)"
        )
        if not db.execute("SELECT 1 FROM owner").fetchone():
            (root, business), known = _migration_owner(directory)
            db.executemany(
                "INSERT INTO departures VALUES (?,?,1)", known - {(root, business)}
            )
            db.execute("INSERT INTO owner VALUES (1,?,?,1)", (root, business))


def check_revision(db, expected):
    if (
        expected is not None
        and db.execute("SELECT epoch FROM operator.owner").fetchone()[0] != expected
    ):
        raise ValueError("运营业务已变化，请刷新后重新选择")


def select(directory, db, business, expected=None):
    check_revision(db, expected)
    if business:
        from .portable_effects import require_identified
        require_identified(db, business)
    row = db.execute("SELECT directory,business FROM operator.owner").fetchone()
    target = (str(directory.root), business) if business else ("", "")
    if tuple(row) == target:
        return
    db.execute("DELETE FROM operator.submissions WHERE expires<=?", (time.time(),))
    db.execute(
        "INSERT OR REPLACE INTO operator.departures SELECT directory,business,epoch FROM operator.owner WHERE business!=''"
    )
    if business:
        slot = account(directory, db)
        db.execute(
            "INSERT OR REPLACE INTO preferences VALUES ('browser_slot',?)", (slot,)
        )
        db.execute("UPDATE businesses SET account=? WHERE id=?", (slot, business))
    db.execute("UPDATE operator.owner SET directory=?,business=?,epoch=epoch+1", target)
    db.execute(
        "UPDATE requests SET state='cancelled',detail='业务切换，本轮请求已停止' "
        "WHERE state IN ('pending','running')"
    )


def current(directory, db):
    row = db.execute(
        "SELECT directory,epoch, CASE WHEN EXISTS (SELECT 1 FROM operator.submissions s "
        "WHERE s.epoch!=o.epoch AND s.expires>?) THEN NULL ELSE business END AS business "
        "FROM operator.owner o",
        (time.time(),),
    ).fetchone()
    return (
        row["business"] if row["directory"] == str(directory.root) else None,
        row["epoch"],
    )


def active(store, db):
    if not store.workspace:
        return True
    business, epoch = current(store.workspace, db)
    if business != store.scope["business_id"] or epoch != store.scope["run_epoch"]:
        return False
    return (
        db.execute(
            "SELECT 1 FROM topics t JOIN businesses b ON b.id=t.business_id "
            "WHERE b.id=? AND t.id=? AND b.paused=0 AND b.archived=0 AND t.archived=0",
            (business, store.scope["id"]),
        ).fetchone()
        is not None
    )


def account(directory, db):
    business, _ = current(directory, db)
    row = db.execute(
        "SELECT account FROM businesses WHERE id=?", (business,)
    ).fetchone()
    if not row:
        row = db.execute(
            "SELECT data FROM preferences WHERE id='browser_slot'"
        ).fetchone()
    return (
        row[0]
        if row
        else db.execute(
            "SELECT account FROM businesses ORDER BY rowid LIMIT 1"
        ).fetchone()[0]
    )


def owner_epoch(store):
    return store.scope.get("run_epoch") if store.scope else None


def validate_epoch(store, recorded):
    if store.workspace and (
        recorded != owner_epoch(store) or store.workspace.blocked(store.scope)
    ):
        raise ValueError("业务已切换，请在当前业务重新确认")


def cleanup(store, db):
    """Apply the durable stop to each topic exactly once, including after a restart."""
    if not store.workspace:
        return
    with db:
        params = (str(store.workspace.root), store.scope["business_id"])

        def pending():
            return db.execute(
                "SELECT epoch FROM operator.departures WHERE directory=? AND business=? AND epoch > "
                "coalesce((SELECT json_extract(data,'$.epoch') FROM objects WHERE id='business-stop'),0)",
                params,
            ).fetchone()

        if not pending():
            return
        db.execute("BEGIN IMMEDIATE")
        stopped = pending()
        if not stopped:
            return
        releases = db.execute(
            "UPDATE objects SET data=json_set(data,'$.state','cancelled',"
            "'$.revision',coalesce(json_extract(data,'$.revision'),0)+1) "
            "WHERE kind='content_release' AND json_extract(data,'$.state') IN "
            "('scheduled','waiting_slot')"
        ).rowcount
        cancelled = db.execute(
            "UPDATE commands SET state='cancelled' WHERE state='queued'"
        ).rowcount
        db.execute("UPDATE actions SET state='cancelled' WHERE state='queued'")
        db.execute(
            "UPDATE operator_tasks SET state='cancelled',revision=revision+1,updated=datetime('now') "
            "WHERE epoch<=? AND state IN ('ready','review','manual') AND NOT EXISTS "
            "(SELECT 1 FROM runs WHERE day=operator_tasks.day AND stage=operator_tasks.stage AND slot=operator_tasks.slot)",
            (stopped[0],),
        )
        db.execute("DELETE FROM leases")
        db.execute(
            "UPDATE runs SET state='interrupted',detail='业务已停止' WHERE state='running'"
        )
        db.execute(
            "UPDATE directory.requests SET state='cancelled',detail='业务已停止' WHERE topic_id=? "
            "AND state IN ('pending','running')",
            (store.scope["id"],),
        )
        db.execute("UPDATE settings SET version=version+1 WHERE id=1 AND version>0")
        db.execute(
            "UPDATE objects SET data=json_set(data,'$.state','cancelled') WHERE kind='quick_run' "
            "AND json_extract(data,'$.state') IN ('pending','running')"
        )
        db.execute(
            "UPDATE plan_reruns SET state='expired',detail='业务已停止' WHERE state IN ('pending','running')"
        )
        db.execute(
            "UPDATE directory.account_actions SET state='cancelled' WHERE topic_id=? "
            "AND action_id IN (SELECT id FROM actions WHERE state='cancelled')",
            (store.scope["id"],),
        )
        if db.execute(
            "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
        ).fetchone():
            db.execute(
                "UPDATE directory.inbound_messages SET status=CASE WHEN status='review_queued' THEN 'review_verify' "
                "ELSE 'review_generate' END,revision=revision+1,"
                "reason=CASE WHEN status='review_queued' THEN '原业务已停止，请人工核对最后动作' "
                "ELSE '重新启用业务后需重新审核' END WHERE topic=? AND status IN "
                "('review_approved','review_pending','review_queued')",
                (store.scope["id"],),
            )
        db.execute(
            "INSERT OR REPLACE INTO objects VALUES ('business-stop','business_stop',"
            "json_object('epoch',?,'cancelled',?,'unscheduled',?),strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
            (stopped[0], cancelled, releases),
        )

        unresolved = db.execute(
            "SELECT count(*) FROM actions WHERE state IN ('unknown','submitted','executing')"
        ).fetchone()[0]
        unresolved += db.execute(
            "SELECT count(*) FROM commands WHERE kind='message_review' AND state IN ('running','unknown')"
        ).fetchone()[0]
        db.execute(
            "INSERT OR REPLACE INTO directory.preferences VALUES (?,json_object('epoch',?,'unscheduled',?,"
            "'cancelled',?,'unresolved',?))",
            (
                "stopped:" + store.scope["id"],
                stopped[0],
                releases,
                cancelled,
                unresolved,
            ),
        )


def stop_receipt(directory):
    with directory.connection() as db:
        stopped = db.execute(
            "SELECT d.business,d.epoch,b.name FROM operator.departures d JOIN businesses b ON b.id=d.business "
            "WHERE d.directory=? AND b.archived<2 ORDER BY epoch DESC LIMIT 1",
            (str(directory.root),),
        ).fetchone()
        if not stopped:
            return None
        topics = db.execute(
            "SELECT t.id,p.data FROM topics t LEFT JOIN preferences p ON p.id='stopped:'||t.id "
            "WHERE t.business_id=? AND t.archived<2",
            (stopped["business"],),
        ).fetchall()
    import json

    counts = {"cancelled": 0, "unscheduled": 0, "unresolved": 0}
    for topic in topics:
        detail = json.loads(topic["data"] or "{}")
        if detail.get("epoch") != stopped["epoch"]:
            store = directory.store(stopped["business"], topic["id"])
            with store.workspace.connection() as db:
                row = db.execute(
                    "SELECT data FROM preferences WHERE id=?",
                    ("stopped:" + topic["id"],),
                ).fetchone()
                detail = json.loads(row[0]) if row else {}
        for key in counts:
            counts[key] += detail.get(key, 0)
    return {"name": stopped["name"], "epoch": stopped["epoch"], **counts}


def permit_submit(store, db, command_id, worker, epoch, *, write_attempt=None, step=None, comment_baseline=None):
    if not store.workspace:
        return
    if type(epoch) is not int or not active(store, db) or epoch != owner_epoch(store):
        raise ValueError("业务轮次已结束")
    command = db.execute(
        "SELECT * FROM commands WHERE id=? AND worker=? AND state='running' "
        "AND kind IN ('publish','interact','message_review','site_publish') AND expires>? AND json_extract(payload,'$.run_epoch')=?",
        (command_id, worker, time.time(), epoch),
    ).fetchone()
    if not command:
        raise ValueError("网页命令已过期")
    import json
    from .operator_targets import account_identity

    from .execution.intents import intent_of
    payload = json.loads(command["payload"])
    from . import phone_control
    phone_control.check_permission(store, db, payload)
    intent = intent_of(command["kind"], payload)
    if intent is None or not intent.may_submit:
        raise ValueError("只读或无法识别的任务不能申请提交许可")
    if command["kind"] == "message_review":
        from .message_review import verify_command
        verify_command(store, db, command_id, payload)
    if command["kind"] == "site_publish":
        from .site_publications import verify, _permit
        verify(store,db,command,payload)
        if step is None and not _permit(db,command_id,"site.prepare"):
            raise ValueError("尚未核实稿件和上传许可")
    from .execution.principals import check_submission
    check_submission(store, db, command, payload)
    platform = payload.get("platform", "xiaohongshu")
    actual = account_identity(db, store.scope["account"], platform)
    if payload.get("kind") == "dm":
        from .direct_messages import verify_submission

        verify_submission(store, db, payload, actual, command_id)
    if actual and actual != payload.get("account_id"):
        raise ValueError("平台账号已更换，原操作需要重新确认")
    from .execution.writes import consume
    permit = consume(store, db, command, worker, intent, payload, write_attempt, step, comment_baseline=comment_baseline)
    if intent.name == "site.reply":
        from .execution.site_reply_holds import remember
        remember(db, payload)
    db.execute(
        "INSERT OR REPLACE INTO operator.submissions VALUES (?,?,?)",
        (command_id, epoch, command["expires"]),
    )
    return permit
