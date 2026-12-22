"""The SQLite owner fences writers that predate explicit layout recovery."""

import json
import sqlite3

import pytest

from plugins.operations import action_details
from plugins.operations.execution import layout_holds
from tests.plugins import test_operations_comment_receipts as comments
from tests.plugins import test_operations_write_attempts as writes

claimed = comments.claimed
topic = writes.topic


def queue(db, name, operation, kind):
    db.execute("INSERT INTO commands VALUES (?,NULL,?,?,'queued',NULL,0,'{}')",
               (name, operation, json.dumps({"kind": kind})))


@pytest.mark.parametrize(("kind", "operation"), [("publish", "publish"), ("comment", "interact")])
def test_old_writer_cannot_enqueue_or_take_a_queued_action_until_review(tmp_path, kind, operation):
    from plugins.operations.store import Store

    store = Store(tmp_path / "isolated.db")
    with store.connection() as db:
        queue(db, "prior", operation, kind)
    store.put("block", {"kind": kind, "version": 8, "error_code": layout_holds.DRIFT[kind]}, "block")

    # No current Store wrappers, worker checks or connection-local functions on rollback.
    with sqlite3.connect(store.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="暂停"):
            queue(db, "after", operation, kind)
        with pytest.raises(sqlite3.IntegrityError, match="暂停"):
            db.execute("UPDATE commands SET state='running',worker='old' WHERE id='prior'")
        assert db.execute("SELECT state,worker FROM commands WHERE id='prior'").fetchone() == ("queued", None)
        queue(db, "read", "verify", kind)
        queue(db, "notification", "message_review", kind)
        queue(db, "different", "interact" if kind == "publish" else "publish",
              "comment" if kind == "publish" else "publish")
        db.execute("UPDATE commands SET state='running' WHERE id!='prior'")
        db.execute("UPDATE commands SET state='cancelled' WHERE id='prior'")
        assert db.execute("SELECT count(*) FROM commands WHERE state='running'").fetchone()[0] == 3


def test_reopening_scopes_a_linked_legacy_comment_hold_without_replaying_it(claimed):
    from plugins.operations.workspaces import Workspaces

    store, identity, command = claimed
    comments.ack(store, command, {"state": "blocked", "error_code": "COMMENT_LAYOUT_CHANGED",
                                 "submitted": False, "dispatch_state": "read_only"})
    store.put("block", {"kind": "comment", "version": 1, "error_code": "COMMENT_LAYOUT_CHANGED",
                        "action_id": identity, "command_id": command["id"]}, "comment-layout:" + command["id"])
    store = Workspaces().store()
    assert not store.blocked("comment", 1)
    assert store.enqueue("inbox", {"kind": "comment", "account_id": "me"})
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='interact'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert db.execute("SELECT state FROM actions WHERE id=?", (identity,)).fetchone()[0] == "blocked"


def test_old_automatic_recovery_cannot_discard_review_and_explicit_confirmation_still_works(claimed):
    store, identity, command = claimed
    comments.ack(store, command, {"state": "blocked", "error": "页面变化", "error_code": "COMMENT_LAYOUT_CHANGED",
                                 "submitted": False})
    with sqlite3.connect(store.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="暂停"):
            db.execute("""UPDATE objects SET kind='block_recovered',
                data=json_set(data,'$.recovered_at','2026-12-01','$.recovery_reason','就绪失败') WHERE kind='block'""")
    detail = action_details.detail(store, identity)
    layout_holds.resume(store, identity, "comment", {"review": detail["comment_hold"]["review"]})
    with sqlite3.connect(store.path) as db:
        queue(db, "later", "interact", "comment")
        db.execute("UPDATE commands SET state='running' WHERE id='later'")
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 0


def test_temporary_editor_errors_and_unrelated_history_remain_recoverable(topic):
    command = writes.poll(topic)["command"]
    result = {"state": "blocked", "submitted": False, "dispatch_state": "read_only",
              "error_code": "PAGE_NOT_READY", "error": "等待网页就绪超时"}
    topic.acknowledge(command["id"], "web", result, write_attempt=command["write_attempt"])
    assert not topic.blocked("publish", 1)
    with sqlite3.connect(topic.path) as db:
        queue(db, "later", "publish", "publish")
