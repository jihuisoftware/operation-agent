"""Withdrawal retires a business recommendation, not its facts or any approved task."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from plugins.operations import operator_experiments, operator_plan, operator_research, service
from plugins.operations.outcomes import StageSkipped
from plugins.operations.planning import guidance
from plugins.operations.planning.readings import readings
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_plan_undo as support
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_decision_agent import TOOLS
from tests.plugins.test_operations_metric_windows import metric

plan = support.plan
topic = web.topic
ROOT = "/api/plugins/operations/operator"


def decide(store, day, title, *, count=1):
    refs = []
    for i in range(count):
        record = metric(f"{title}-{i}", i, day=day, publication_id=f"{title}-post-{i}")
        refs.append(service.add_record(store, "metric", record))
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        operator_experiments.weekly(
            store, db, day, readings(db, day), dict(
                judgment=title, next_action="安排" + title, reconsider_if="条件" + title, metric_ids=refs,
            ),
        )
    return refs


def card(store):
    return operator_plan.snapshot(store.workspace, store.scope["business_id"])["weekly"][0]


def intent(store, item):
    return dict(epoch=store.scope["run_epoch"], target_topic=store.scope["id"], revision=item["withdrawal_key"])


def test_authenticated_withdrawal_keeps_every_citation_and_never_falls_back_to_an_older_week(plan):
    from hermes_cli import web_server

    store, day, _ = plan
    earlier = (date.fromisoformat(day) - timedelta(days=7)).isoformat()
    decide(store, earlier, "之前的建议")
    decide(store, day, "本次建议", count=8)
    task = support.cards(store)["topics"]
    operator_plan.revise(store, task["id"], dict(action="edit", revision=task["revision"], instruction="保留我选的要求"))
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    before = support.cards(store)
    with TestClient(web_server.app) as client:
        assert client.get(ROOT, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        initial = client.get(ROOT, params=scope).json()
        item, = initial["weekly"]
        assert item["judgment"] == "本次建议" and len(item["evidence"]) == 6
        assert item["evidence_count"] == 8 and "metric_ids" not in item
        path = ROOT + "/weekly/" + item["id"]
        query = {**scope, "target_topic": scope["topic_id"]}
        evidence = client.get(path + "/evidence", params=query).json()
        assert [row["value"] for row in evidence["items"]] == list(range(8))
        assert not any(word in str(evidence) for word in ("publication_key", "account_id", "content_id", "metric:"))
        assert client.get(path + "/evidence", params={**query, "target_topic": "foreign"}).status_code in (400, 404)
        request = intent(store, item)
        for change in (dict(revision="different"), dict(epoch=True), dict(epoch=request["epoch"] + 1)):
            assert client.post(path + "/withdraw", json={**request, **change}, params=scope).status_code == 409
        prior = guidance.capture(store, day)[0]
        assert prior.weekly["judgment"] == "本次建议"
        first = client.post(path + "/withdraw", params=scope, json=request)
        assert first.status_code == 200 and first.json()["withdrawn_at"]
        current = client.get(ROOT, params={**scope, "since": initial["snapshot_version"]}).json()
        retired, = current["weekly"]
        assert retired["withdrawn_at"] == first.json()["withdrawn_at"]
        assert retired["superseded"] and retired["judgment"] == item["judgment"]
        assert not retired.get("withdrawal_key") and not retired.get("next_action")
        assert client.post(path + "/withdraw", params=scope, json=request).json() == first.json()
        assert client.get(ROOT, params={**scope, "since": current["snapshot_version"]}).json()["unchanged"]
        assert client.get(path + "/evidence", params=query).json()["items"] == evidence["items"]
    fresh = Workspaces().store()
    assert not guidance.capture(fresh, day)[0].weekly
    assert support.cards(fresh) == before
    assert not fresh.objects("experience")
    assert len(fresh.objects("metric")) == 9
    lines = operator_experiments.report_lines(fresh, day)
    assert "撤回" in str(lines) and "安排本次建议" not in str(lines)
    decide(fresh, day, "尝试重建")
    assert not guidance.capture(fresh, day)[0].weekly
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.resources WHERE kind='weekly'").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM directory.resources WHERE kind='retired_weekly'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM actions").fetchone()

@pytest.mark.parametrize("tool", [True, False])
def test_retraction_interrupts_the_inflight_decision_and_preserves_tasks(plan, monkeypatch, tool):
    from plugins.operations import weekly_decisions
    from tests.plugins.test_operations_decision_guidance import decision, check_preserved
    from tests.plugins.test_operations_plan_limits import source

    store, day, _ = plan
    source(store, day)
    decide(store, day, "原周判断")
    item = card(store)
    task = support.cards(store)["topics"]

    def answer(data):
        assert data["weekly_direction"]["judgment"] == "原周判断"
        assert "withdrawal_key" not in data["weekly_direction"]
        weekly_decisions.withdraw(Workspaces().store(), item["id"], intent(store, item))
        if tool:
            return "ops_source_read", {"id": "one", "query": "豆种"}
        return decision(task)

    calls = record_agent_requests(monkeypatch, answer, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="本周经营判断"):
        operator_research.replan(store, store.policy()[1], day)
    assert len(calls) == 1
    check_preserved(store, task)
    fresh = record_agent_requests(monkeypatch, lambda _: {}, expected_tools=TOOLS)
    operator_research.replan(store, store.policy()[1], day)
    assert "weekly_direction" not in json.loads(fresh[0][-1]["content"])


def test_concurrent_confirmation_is_idempotent_and_failed_archival_rolls_back(plan):
    from plugins.operations import weekly_decisions

    store, day, _ = plan
    decide(store, day, "当周判断")
    item = card(store)
    body = intent(store, item)
    with store.workspace.connection() as db:
        db.execute("""CREATE TRIGGER prevent_retirement BEFORE UPDATE ON resources
                      WHEN OLD.kind='weekly' BEGIN SELECT RAISE(ABORT,'retirement unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="unavailable"):
        weekly_decisions.withdraw(store, item["id"], body)
    assert guidance.capture(store, day)[0].weekly["id"] == item["id"]
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM resources WHERE kind='retired_weekly'").fetchone()
        db.execute("DROP TRIGGER prevent_retirement")
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: weekly_decisions.withdraw(Workspaces().store(), item["id"], body), range(2)))
    assert replies[0] == replies[1]
    assert card(store)["withdrawn_at"] == replies[0]["withdrawn_at"]
    with store.workspace.connection() as db:
        assert db.execute("SELECT count(*) FROM resources WHERE kind='retired_weekly'").fetchone()[0] == 1


def test_a_newer_judgment_or_changed_metric_blocks_an_old_confirmation(plan):
    from plugins.operations import weekly_decisions
    from plugins.operations.writing_drafts import DraftConflict

    store, day, _ = plan
    earlier = (date.fromisoformat(day) - timedelta(days=7)).isoformat()
    decide(store, earlier, "上周判断")
    previous = card(store)
    assert guidance.capture(store, day)[0].weekly["id"] == previous["id"]
    decide(store, day, "新判断")
    with pytest.raises(DraftConflict):
        weekly_decisions.withdraw(store, previous["id"], intent(store, previous))
    item = card(store)
    assert item["id"] != previous["id"] and "withdrawal_key" not in operator_plan.snapshot(
        store.workspace, store.scope["business_id"], day)["weekly"][0]
    service.add_record(store, "metric", metric("新判断-0", 5, id="corrected", day=day, publication_id="新判断-post-0"))
    with pytest.raises(DraftConflict):
        weekly_decisions.withdraw(store, item["id"], intent(store, item))
    updated = card(store)
    assert updated["superseded"] and "withdrawn_at" not in updated and "withdrawal_key" not in updated
    with store.connection() as db:
        legacy = db.execute("SELECT data FROM directory.resources WHERE kind='weekly' AND id=?", (item["id"],)).fetchone()
        assert "安排新判断" not in legacy[0] and json.loads(legacy[0])["evidence"] == []


def test_citations_link_only_the_matching_verified_publication_and_mask_unavailable_metrics(topic):
    from plugins.operations import publication_measurements as measurements, weekly_decisions
    from tests.plugins.test_operations_publication_measurements import reading

    action = web.publish(topic)
    view = measurements.catalog(topic, action)
    day = view["today"]
    measurements.save(topic, action, reading(view))
    evidence = topic.objects("metric")[0]
    other = service.add_record(topic, "metric", metric("foreign", 91, day=day, action_id=action))
    with topic.connection() as db:
        operator_experiments.weekly(topic, db, day, readings(db, day), {
            "judgment": "检查原稿", "next_action": "继续观察", "reconsider_if": "冲突",
            "metric_ids": [evidence["id"], other],
        })
    key = card(topic)["id"]
    rows = weekly_decisions.evidence(topic, key)["items"]
    assert rows[0]["action_id"] == action and rows[0]["value"] == 0
    assert "action_id" not in rows[1] and rows[0]["account_group"] != rows[1]["account_group"]
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (other,))
    assert weekly_decisions.evidence(topic, key)["items"][1] == {"unavailable": True}

def test_other_topics_and_a_stopped_business_cannot_reuse_the_confirmation(plan):
    from plugins.operations import weekly_decisions
    from plugins.operations.dashboard import operator_api
    from plugins.operations.workspaces import bind_scope
    from plugins.operations.writing_drafts import DraftConflict

    store, day, _ = plan
    business = store.scope["business_id"]
    peer_id = store.workspace.create("另一个栏目", business=business)["topic_id"]
    peer = store.workspace.store(business, peer_id)
    decide(store, day, "当前栏目")
    decide(peer, day, "其他栏目")
    items = {row["topic_id"]: row for row in operator_plan.snapshot(store.workspace, business)["weekly"]}
    first, second = items[store.scope["id"]], items[peer_id]
    with pytest.raises(DraftConflict):
        weekly_decisions.withdraw(peer, first["id"], intent(store, first))
    with pytest.raises(KeyError):
        weekly_decisions.evidence(peer, first["id"])
    with bind_scope(business, store.scope["id"]):
        operator_api.withdraw_weekly(second["id"], intent(peer, second))
    assert guidance.capture(store, day)[0].weekly["id"] == first["id"]
    assert guidance.capture(peer, day)[0].weekly is None
    store.workspace.create("另一项业务")
    with pytest.raises(DraftConflict):
        weekly_decisions.withdraw(store, first["id"], intent(store, first))
    assert not any(item.get("withdrawal_key") for item in operator_plan.snapshot(store.workspace, business)["weekly"])
    with store.workspace.connection() as db:
        assert db.execute("SELECT count(*) FROM resources WHERE kind='retired_weekly'").fetchone()[0] == 1
