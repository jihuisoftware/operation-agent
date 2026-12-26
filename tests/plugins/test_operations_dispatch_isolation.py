"""One inaccessible topic must not strand another topic or replay an uncertain operation."""
from datetime import timedelta
import json

from plugins.operations import dispatch_status, runtime, topic_summary, workspace_runtime
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_comment_receipts as comments
from tests.plugins import test_operations_daily_close as close

topic = close.topic
claimed = comments.claimed
CLOSE, DAY, enable, runs = close.CLOSE, close.DAY, close.enable, close.runs


def peers(store):
    directory = store.workspace
    business = store.scope["business_id"]
    healthy = directory.store(business, directory.create("可用主题", business=business)["topic_id"])
    enable(healthy)
    return healthy


def dispatch(at):
    return {r["topic_id"]:r for r in json.loads(workspace_runtime.dispatch(at))}


def cards():
    return {r["id"]:r for r in topic_summary.summary(Workspaces())["items"]}


def block_writes(store):
    with store.connection() as db:
        db.execute("""CREATE TRIGGER fail_schedule BEFORE INSERT ON leases
                   BEGIN SELECT RAISE(ABORT,'本地目录 /private/only-this-topic'); END""")
        db.execute("""CREATE TRIGGER fail_log BEFORE INSERT ON events WHEN NEW.kind='dispatcher_error'
                   BEGIN SELECT RAISE(ABORT,'主题内的故障记录也无法写入'); END""")


def repair(store):
    with store.connection() as db:
        db.execute("DROP TRIGGER fail_schedule")
        db.execute("DROP TRIGGER fail_log")


def test_topic_write_failure_survives_restart_and_recording_failure_without_blocking_peers(topic):
    other = peers(topic)
    broken, healthy = topic.scope["id"], other.scope["id"]
    workspace_runtime.request_run(topic, "manual-close")
    block_writes(topic)
    result = dispatch(CLOSE)
    assert next(iter(result)) == broken
    assert result[broken]["state"] == "failed" and "private" not in str(result)
    assert runs(other) == [(DAY, "report", "completed")] and result[healthy]["state"] == "completed"
    with topic.workspace.connection() as db:
        request = db.execute("SELECT * FROM requests WHERE topic_id=? AND id='manual-close'", (broken,)).fetchone()
        assert request["state"] == "failed" and "private" not in request["detail"]
    first = cards()[broken]["dispatch"]
    assert first["state"] == "blocked" and first["reason"] == "storage" and first["failures"] == 1
    assert "private" not in str(first)
    assert not cards()[healthy].get("dispatch")
    dispatch(CLOSE + timedelta(days=1))
    problem = cards()[broken]["dispatch"]
    assert problem["failures"] == 2 and problem["since"] == first["since"]
    assert len(other.objects("report")) == 2
    repair(topic)
    # A competing lease is not evidence that dispatch has recovered.
    assert topic.lease("another-worker")
    assert dispatch(CLOSE + timedelta(days=1))[broken]["state"] == "pending"
    assert cards()[broken]["dispatch"] == problem
    topic.release("another-worker")
    dispatch(CLOSE + timedelta(days=1))
    restored = cards()[broken]["dispatch"]
    assert restored["state"] == "recovered" and restored["failures"] == 2
    assert restored["since"] == first["since"] and restored["recovered_at"]
    assert not topic.objects("manual_run")
    assert len(topic.objects("report")) == 1 and len(other.objects("report")) == 2


def test_bad_timezone_is_contained_during_priority_calculation_and_visible_in_the_summary(topic):
    other = peers(topic)
    broken = topic.scope["id"]
    with topic.connection() as db:
        db.execute("UPDATE settings SET data=json_set(data,'$.timezone','missing-zone/example')")
    assert dispatch(CLOSE)[broken]["state"] == "failed"
    assert runs(other) == [(DAY, "report", "completed")]
    view = cards()
    assert view[broken]["unavailable"] and view[broken]["dispatch"]["reason"] == "configuration"
    assert not view[other.scope["id"]].get("dispatch")
    with topic.connection() as db:
        db.execute("UPDATE settings SET data=json_set(data,'$.timezone','UTC')")
    dispatch(CLOSE)
    assert cards()[broken]["dispatch"]["state"] == "recovered"
    assert runs(topic) == [(DAY, "report", "completed")]


def test_directory_diagnostic_failure_still_leaves_the_manual_request_terminal(topic):
    other = peers(topic)
    workspace_runtime.request_run(topic, "claimed")
    block_writes(topic)
    with topic.workspace.connection() as db:
        db.execute("""CREATE TRIGGER reject_status BEFORE INSERT ON resources WHEN NEW.kind='dispatch_status'
                   BEGIN SELECT RAISE(ABORT,'故障记录不可用'); END""")
    assert dispatch(CLOSE)[topic.scope["id"]]["state"] == "failed"
    assert runs(other) == [(DAY, "report", "completed")]
    with topic.workspace.connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='claimed'").fetchone()[0] == "failed"


def test_late_incident_and_business_switch_cannot_change_current_dispatch_status(topic):
    directory = topic.workspace
    catalog = directory.catalog()
    row, = catalog["topics"]
    block_writes(topic)
    dispatch(CLOSE)
    repair(topic)
    dispatch(CLOSE)
    dispatch_status.failed(directory, row, catalog["run_epoch"], 0, OSError("过时的结果"))
    assert cards()[row["id"]]["dispatch"]["state"] == "recovered"
    directory.create("已切换")
    dispatch_status.failed(directory, row, catalog["run_epoch"], 10, OSError("另一业务"))
    assert not cards()[row["id"]].get("dispatch")
    directory.update_state("businesses", row["business_id"], "resume")
    assert not cards()[row["id"]].get("dispatch")


def test_resuming_after_a_write_fault_only_checks_the_prior_comment(claimed):
    store, identity, command = claimed
    comments.grant(store, command, comment_baseline=comments.BASELINE)
    peers(store)
    block_writes(store)
    with store.connection() as db:
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
    assert dispatch(CLOSE)[store.scope["id"]]["state"] == "failed"
    repair(store)
    store.claim("web", busy=True)
    for offset in (1, 2):
        dispatch(CLOSE + timedelta(days=offset))
    with store.connection() as db:
        commands = db.execute("SELECT kind,payload FROM commands WHERE id!=?", (command["id"],)).fetchall()
        check, = commands
        assert check["kind"] == "verify"
        assert json.loads(check["payload"])["verification_action_id"] == identity
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='comment'").fetchone()[0] == 1
    fresh = store.workspace.store(store.scope["business_id"], store.scope["id"])
    comments.ack(fresh, command, comments.PROOF)
    assert fresh.command(command["id"])["result"]["state"] == "confirmed"


def test_waiting_dispatcher_cannot_reopen_a_manual_request_being_completed(topic, monkeypatch):
    workspace_runtime.request_run(topic, "once")
    original = runtime.daily_report
    observations = []

    def finish_report(store, day, **options):
        saved = original(store, day, **options)
        waiting = dispatch(CLOSE)[topic.scope["id"]]
        with store.workspace.connection() as db:
            state = db.execute("SELECT state FROM requests WHERE id='once'").fetchone()[0]
        observations.append((waiting["state"], state))
        return saved

    monkeypatch.setattr(runtime, "daily_report", finish_report)
    dispatch(CLOSE)
    with topic.workspace.connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='once'").fetchone()[0] == "completed"
    assert observations == [("pending", "running")]
    assert [r["id"] for r in topic.objects("report")] == ["report:" + DAY + ":manual:once"]


def test_quick_first_run_cannot_complete_an_unrelated_pending_manual_request(topic):
    version, policy = topic.policy()
    topic.configure(policy, version, request_id="first", request_hash="test",
                    first_run={"read_limit": 1, "query_limit": 1})
    workspace_runtime.request_run(topic, "another")
    result = dispatch(CLOSE)[topic.scope["id"]]
    assert result["state"] == "pending"
    assert [r["manual_run_id"] for r in topic.objects("report")] == ["quick:first"]
    assert dispatch(CLOSE)[topic.scope["id"]]["state"] == "completed"
    assert sorted(r["manual_run_id"] for r in topic.objects("report")) == ["another", "quick:first"]
    with topic.workspace.connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='another'").fetchone()[0] == "completed"


def test_lost_lease_cannot_report_a_manual_queue_receipt_before_it_is_rechecked(topic, monkeypatch):
    workspace_runtime.request_run(topic, "lost")
    original = runtime.daily_report

    def after_save(store, day, **options):
        result = original(store, day, **options)
        with store.connection() as db:
            db.execute("UPDATE leases SET expires=0 WHERE id='account'")
        return result

    monkeypatch.setattr(runtime, "daily_report", after_save)
    assert dispatch(CLOSE)[topic.scope["id"]]["state"] == "pending"
    assert dispatch(CLOSE + timedelta(days=1))[topic.scope["id"]]["state"] == "completed"
    assert runs(topic) == [(DAY, "report", "completed")]
    assert len(topic.objects("report")) == 1
    with topic.workspace.connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='lost'").fetchone()[0] == "completed"
