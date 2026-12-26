"""Operating-day reports can catch up without replaying any business stage."""
from datetime import UTC, datetime, timedelta
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import (
    assistant_flow, daily_tasks, report, report_reader, runtime, topic_summary, upcoming, workspace_runtime,
)
from plugins.operations.workspaces import Workspaces

CLOSE = datetime(2026, 12, 15, 22, tzinfo=UTC)
DAY = CLOSE.date().isoformat()
MORNING = CLOSE + timedelta(hours=10)


def enable(store):
    version, policy = store.policy()
    policy.update(enabled=True, topic=store.scope["name"], goal="测试日结", timezone="UTC",
                  work_start="09:00", work_end="21:00")
    policy["modules"] = {key: key == "report" for key in policy["modules"]}
    store.configure(policy, version)


@pytest.fixture
def topic(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Workspaces().store()
    enable(store)
    return store


def runs(store):
    with store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT day,stage,state FROM runs ORDER BY rowid")]


def closing(store, day=DAY, state=None):
    version, policy = store.policy()
    daily_tasks.remember_day(store, day, policy)
    assistant_flow.pin(store, day, "day:" + day)
    identity = store.start_run(day, "report", "daily:close", version)
    assert identity
    if state:
        store.finish_run(identity, state, "测试原始记录")
    return identity


def notices(store):
    with store.workspace.connection() as db:
        return [row[0] for row in db.execute(
            "SELECT report_id FROM operator_notices WHERE topic=? AND report_id IS NOT NULL",
            (store.scope["id"],))]


def test_two_topics_restart_after_one_interrupted_claim_and_one_saved_snapshot(topic):
    directory = topic.workspace
    business = topic.scope["business_id"]
    peer = directory.store(business, directory.create("门店", business=business)["topic_id"])
    enable(peer)
    closing(topic)
    closing(peer)
    saved = report.daily_report(peer, DAY)
    before = peer.objects("report")
    for _ in range(2):
        result = json.loads(workspace_runtime.dispatch(MORNING))
        assert {item["topic_id"] for item in result} == {topic.scope["id"], peer.scope["id"]}
    recovered, = topic.objects("report")
    assert recovered["id"] == "report:" + DAY and recovered["delayed"]
    assert recovered["topic_id"] == topic.scope["id"]
    assert runs(topic) == [(DAY, "report", "interrupted"), (DAY, "report", "completed")]
    assert peer.objects("report") == before
    assert runs(peer) == [(DAY, "report", "completed")]
    assert report_reader.reader(topic)["report"]["close_receipt"] == {"mode":"automatic", "attempts":2}
    assert report_reader.reader(peer)["report"]["close_receipt"] == {"mode":"verified", "attempts":1}
    with peer.connection() as db:
        assert db.execute("SELECT count(*) FROM events WHERE kind='report_reconciled'").fetchone()[0] == 1
    for store in (topic, peer):
        assert notices(store) == [saved["id"]]
        assert len(store.objects("report_detail")) == 1
        with store.connection() as db:
            for table in ("commands", "actions"):
                assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_stalled_workflow_does_not_hide_another_days_due_report(topic):
    with topic.connection() as db:
        assistant_flow.save(db, [{"id":"research"}, {"id":"report", "after":["research"]}], 0)
    runtime.tick(topic, CLOSE, scheduled=True)
    assert not runs(topic)
    with topic.connection() as db:
        assistant_flow.save(db, [{"id":"report"}], 1)
    tomorrow = (CLOSE + timedelta(days=1)).date().isoformat()
    runtime.tick(topic, CLOSE + timedelta(days=1), scheduled=True)
    assert runs(topic) == [(tomorrow, "report", "completed")]
    assert [r["day"] for r in topic.objects("report")] == [tomorrow]


def test_recovered_report_keeps_original_workflow_even_if_todays_flow_excludes_it(topic):
    with topic.connection() as db:
        assistant_flow.save(db, [{"id":"report"}], 0)
    closing(topic, state="failed")
    with topic.connection() as db:
        assistant_flow.save(db, [{"id":"research"}], 1)
    runtime.tick(topic, MORNING, scheduled=True)
    assert runs(topic)[-1] == (DAY, "report", "completed")
    with topic.connection() as db:
        step, = [json.loads(row[0]) for row in db.execute("SELECT data FROM events WHERE kind='workflow_step'")]
    assert step["workflow_version"] == 1 and step["batch"] == "day:" + DAY


def test_retry_can_be_cancelled_and_never_reclaims_a_human_decision(topic):
    closing(topic, state="failed")
    view = upcoming.upcoming(topic, MORNING)
    retry, = [item for item in view["steps"] if item["day"] == DAY]
    assert retry["stage"] == "report"
    upcoming.cancel(topic, {**retry, "version": view["version"]}, MORNING)
    runtime.tick(topic, MORNING, scheduled=True)
    assert not topic.objects("report")
    assert runs(topic) == [(DAY, "report", "failed"), (DAY, "report", "cancelled")]


@pytest.mark.parametrize("state", ["cancelled", "skipped", "completed", "paused"])
def test_only_an_unfinished_automatic_close_can_be_retried(topic, state):
    closing(topic, state=state)
    runtime.tick(topic, MORNING, scheduled=True)
    assert runs(topic) == [(DAY, "report", state)]
    assert not topic.objects("report")


def test_report_and_detail_roll_back_together_if_the_snapshot_cannot_be_inserted(topic):
    with topic.connection() as db:
        db.execute("""CREATE TRIGGER reject_report BEFORE INSERT ON objects WHEN NEW.kind='report'
                   BEGIN SELECT RAISE(ABORT,'模拟日报写入故障'); END""")
    runtime.tick(topic, CLOSE, scheduled=True)
    assert runs(topic) == [(DAY, "report", "failed")]
    assert not topic.objects("report") and not notices(topic)
    assert not topic.objects("report_detail")
    with topic.connection() as db:
        db.execute("DROP TRIGGER reject_report")
    runtime.tick(topic, MORNING, scheduled=True)
    assert runs(topic)[-1] == (DAY, "report", "completed")
    detail, = topic.objects("report_detail")
    assert "延迟补生成：是" in detail["markdown"]
    assert detail["run_id"] == topic.objects("report")[0]["run_id"]


def test_second_failure_requires_a_scoped_request_and_is_visible_outside_hours(topic, monkeypatch):
    from hermes_cli import web_server

    def fail(*args, **kwargs):
        raise OSError("内部日志，不可在业务汇总中展示")

    with monkeypatch.context() as m:
        m.setattr(runtime, "daily_report", fail)
        for _ in range(4):
            runtime.tick(topic, CLOSE, scheduled=True)
    assert runs(topic) == [(DAY, "report", "failed")] * 2
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    directory = topic.workspace
    peer = directory.create("另一个主题", business=scope["business_id"])
    summary = topic_summary.topic_row(directory, {"id":scope["topic_id"], "business_id":scope["business_id"]}, MORNING)
    assert summary["report_gaps"] == {"count":1, "oldest_day":DAY}
    path = "/api/plugins/operations/reports/"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def status():
            response = client.get(path + "reader", params=scope)
            assert response.status_code == 200
            return response.json()["recovery"]

        def submit(body, *, target=scope):
            return client.post(path + "retry", params=target, json=body)

        item, = status()
        assert item["state"] == "review" and item["day"] == DAY and item["attempts"] == 2
        assert "内部日志" not in str(item)
        body = {"day":DAY, "ticket":item["ticket"]}
        assert submit(body, target=peer).status_code == 400
        assert submit({**body, "stage":"publish"}).status_code == 400
        version, policy = topic.policy()
        topic.configure({**policy, "goal":"新目标"}, version)
        assert submit(body).status_code == 400
        body.update(ticket=status()[0]["ticket"])
        assert submit(body).status_code == 200
        assert status()[0]["state"] == "requested"
        assert submit(body).status_code == 400
        assert not topic.objects("report")
        runtime.tick(topic, MORNING, scheduled=True)
        assert submit(body).status_code == 400
        assert not [row for row in status() if row["day"] == DAY]
    assert runs(topic) == [(DAY, "report", "failed")] * 2 + [(DAY, "report", "completed")]
    assert report_reader.reader(topic)["report"]["close_receipt"] == {"mode":"requested", "attempts":3}
    assert notices(topic) == ["report:" + DAY]
    assert not topic.objects("content_release")


def test_retry_honors_budget_stop_and_never_substitutes_a_legacy_orphan_detail(topic):
    version, policy = topic.policy()
    topic.configure({**policy, "model_tokens":0}, version)
    daily_tasks.remember_day(topic, DAY, policy)
    blocked, = report_reader.reader(topic)["recovery"]
    assert blocked["state"] == "budget" and "ticket" not in blocked
    version, policy = topic.policy()
    topic.configure({**policy, "model_tokens":1000}, version)
    old = {"day":DAY, "report_id":"report:" + DAY, "markdown":"旧版遗留详情"}
    orphan = topic.put("report_detail", old, "report-detail:report:" + DAY)
    runtime.tick(topic, MORNING, scheduled=True)
    actual, = topic.objects("report")
    details = {r["id"]:r["markdown"] for r in topic.objects("report_detail")}
    assert details[orphan] == old["markdown"]
    assert "延迟补生成：是" in details[actual["details_id"]]


def test_next_day_waiting_on_old_flow_remains_explained_without_changing_it(topic):
    with topic.connection() as db:
        assistant_flow.save(db, [{"id":"research"}, {"id":"report", "after":["research"]}], 0)
    runtime.tick(topic, CLOSE, scheduled=True)
    item, = report_reader.reader(topic)["recovery"]
    assert item["day"] == DAY and item["state"] == "dependency" and "ticket" not in item
    assert not runs(topic) and not topic.objects("report")


def test_interrupted_writer_cannot_save_after_a_new_owner_acquires_the_lease(topic):
    assert topic.lease("expired", ttl=-1)
    closing(topic)
    replacement = topic.workspace.store(topic.scope["business_id"], topic.scope["id"])
    assert replacement.lease("live")
    with pytest.raises(ValueError, match="日结"):
        report.daily_report(topic, DAY)
    assert not topic.objects("report") and not topic.objects("report_detail") and not notices(topic)
    replacement.release("live")
    runtime.tick(replacement, MORNING, scheduled=True)
    assert runs(topic)[-1] == (DAY, "report", "completed")


def test_committed_snapshot_survives_an_error_after_the_commit(topic, monkeypatch):
    from plugins.operations import progress
    before = progress.saved

    def lost_receipt(store, kind, key, data):
        if kind == "report":
            raise OSError("汇总已写入，回执中断")
        return before(store, kind, key, data)

    monkeypatch.setattr(progress, "saved", lost_receipt)
    runtime.tick(topic, CLOSE, scheduled=True)
    runtime.tick(topic, MORNING, scheduled=True)
    assert runs(topic) == [(DAY, "report", "completed")]
    assert len(topic.objects("report")) == len(topic.objects("report_detail")) == 1
    assert notices(topic) == ["report:" + DAY]
    assert report_reader.reader(topic)["report"]["close_receipt"]["mode"] == "verified"


def test_no_backfill_for_an_explicitly_disabled_day_or_a_completed_whole_plan(topic):
    version, policy = topic.policy()
    daily_tasks.remember_day(topic, DAY, {**policy,"modules":{**policy["modules"],"report":False}})
    old = (CLOSE - timedelta(days=1)).date().isoformat()
    daily_tasks.remember_day(topic, old, policy)
    with topic.connection() as db:
        db.execute("""INSERT INTO plan_reruns(id,day,version,state,detail,created)
                   VALUES ('earlier',?,?,'completed','已办结',?)""", (old, version, CLOSE.isoformat()))
    runtime.tick(topic, MORNING, scheduled=True)
    assert not runs(topic) and not topic.objects("report")
