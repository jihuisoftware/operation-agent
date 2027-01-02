"""Check the actual publication from an experience even after it leaves the recent drafts list."""
from fastapi import Depends, FastAPI
import pytest
from starlette.testclient import TestClient

from plugins.operations import operator_memory, platform_trials
from plugins.operations.dashboard import operator_api, workspace_api
from tests.plugins import test_operations_trial_application as application
from tests.plugins import test_operations_trial_routing as routing

desk = routing.desk


@pytest.fixture
def client(desk):
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as test_client:
        yield test_client


def params(store):
    return dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])


def inspect(client, desk, row, code=200):
    query = dict(params(desk), revision=row["revision"], version=row["trial_work"]["version"])
    response = client.get("/operator/experiences/" + row["id"] + "/trial", params=query)
    assert response.status_code == code, response.text
    return response.json()


@pytest.mark.parametrize("decision,status", [("adopt", "adopted"), ("observe", "observing")])
def test_preference_change_preserves_the_distinct_publication_choice(desk, monkeypatch, decision, status):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    routing.change(desk, routing.find(desk, "test"), decision)
    assert application.review(desk)["state"] == "applied"
    platform_trials.record(desk, key, routing.decision(desk, "withdrawn"))
    choice = routing.find(desk, "test")
    assert choice["status"] == status
    assert choice["trial_work"]["state"] == "withdrawn"


def test_old_work_can_be_reviewed_without_enlarging_the_plan_or_resending_anything(desk, client, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    assert routing.find(desk, "test")["trial_work"]["state"] == "unpublished"
    receipt = routing.report(desk)
    draft, = desk.objects("platform_draft")
    for number in range(31):
        desk.put("platform_draft", dict(draft, title="无关样稿", run_id="unrelated", body="其他内容"),
                 "other-" + str(number))
    plan = client.get("/operator", params=params(desk)).json()
    assert len(plan["drafts"]) == 30 and not any(item["id"] == key for item in plan["drafts"])
    row, = plan["experiences"]
    assert row["trial_work"]["state"] == "pending"
    assert receipt["url"] not in str(row) and draft["body"] not in str(row)
    decisions = []
    for state in ("skipped", "applied", "withdrawn"):
        work = inspect(client, desk, row)
        assert work["title"] == draft["title"] and work["publication_url"] == receipt["url"]
        assert work["id"] == key and work["publication_account"] == receipt["account_id"]
        response = client.post("/operator/trials/" + work["id"], params=params(desk), json=dict(
            action="application", revision=work["revision"], epoch=plan["epoch"], target_topic=row["topic_id"],
            version=work["application"]["version"], choice=state))
        assert response.status_code == 200, response.text
        assert response.json() == {"state": state}
        inspect(client, desk, row, 400)
        row = routing.find(desk, "test")
        decisions.insert(0, state)
        assert row["trial_work"]["state"] == state
    events = inspect(client, desk, row)["history"]
    assert [event["state"] for event in events] == decisions
    assert all(set(entry) == {"state", "at"} for entry in events)
    assert len(desk.objects("platform_receipt")) == 1
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_removal_closes_an_open_work_view_and_does_not_restore_prior_consent(desk, client, monkeypatch):
    routing.produce(desk, monkeypatch)
    routing.report(desk)
    row = routing.find(desk, "test")
    assert inspect(client, desk, row)["application"]["state"] == "pending"
    routing.change(desk, row, "remove")
    inspect(client, desk, row, 400)
    assert not routing.board(desk)["experiences"]


def test_an_older_unconfirmed_result_is_not_displayed_as_current_advice(desk, monkeypatch):
    key, _, rows = routing.produce(desk, monkeypatch)
    publication = routing.report(desk)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    application.two_reviews(desk, key, rows, publication)
    assert routing.find(desk, "test")["guidance"] == "prefer"
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.application') WHERE kind='trial_basis'")
    view = routing.find(desk, "test")
    assert view["guidance"] == "observe" and view["trial_work"]["state"] == "pending"
    with desk.workspace.connection() as db:
        unchanged, = operator_memory.records(db, desk.scope["business_id"], "experience")
        assert unchanged["guidance"] == "prefer" and len(unchanged["observations"]) == 2


def test_login_and_web_dispute_invalidate_open_details_without_hiding_the_original_decision(desk, client, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    initial = routing.find(desk, "test")
    routing.generate.login(desk, routing.SITE, state="verification")
    inspect(client, desk, initial, 400)
    signed_out = routing.find(desk, "test")
    assert not inspect(client, desk, signed_out)["application"]["can_confirm"]
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.web_check.state','different') WHERE kind='platform_receipt'")
    current = routing.find(desk, "test")
    assert current["trial_work"]["state"] == "disputed"
    detail = inspect(client, desk, current)
    assert detail["application"]["state"] == "applied" and not detail["application"]["can_confirm"]
    with desk.connection() as db:
        db.execute("DELETE FROM objects WHERE kind='trial_basis'")
    assert routing.find(desk, "test")["trial_work"] == {"state": "unavailable"}
    inspect(client, desk, current, 400)


def test_an_unrelated_event_cannot_appear_in_the_experience_history(desk, client, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    platform_trials.record(desk, key, routing.decision(desk, "skipped"))
    for work, link in ((key, "other-experience"), ("other-work", "test")):
        desk.event("trial_application", dict(content_id=work, experience_id=link, state="applied", sequence=1))
    detail = inspect(client, desk, routing.find(desk, "test"))
    assert [event["state"] for event in detail["history"]] == ["skipped"]


def test_link_follows_its_own_topic_and_never_another_business(desk, client, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    row = routing.find(desk, "test")
    other = desk.workspace.create("同业务其他主题", business=desk.scope["business_id"])
    topic = desk.workspace.store(other["business_id"], other["topic_id"])
    work = inspect(client, topic, row)
    assert work["id"] == key
    command = dict(action="application", target_topic=desk.scope["id"], revision=work["revision"],
                   epoch=desk.scope["run_epoch"], choice="applied", version=work["application"]["version"])
    path = "/operator/trials/" + key
    assert client.post(path, params=params(topic), json=dict(command, target_topic=topic.scope["id"])).status_code == 400
    assert client.post(path, params=params(topic), json=command).json() == {"state": "applied"}
    assert not topic.objects("platform_receipt")
    private = desk.workspace.create("其他业务")
    unrelated = desk.workspace.store(private["business_id"], private["topic_id"])
    result = inspect(client, unrelated, routing.find(desk, "test"), 400)
    assert work["publication_url"] not in str(result) and work["title"] not in str(result)
