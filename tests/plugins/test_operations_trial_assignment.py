"""A one-day trial may use only an untouched task, never a confirmed instruction."""
from datetime import UTC, datetime

import pytest
from starlette.testclient import TestClient

from plugins.operations import operator_memory, operator_plan
from tests.plugins import test_operations_plan_undo as support

plan = support.plan


def create(store):
    return operator_memory.author(store, {"epoch": store.scope["run_epoch"], "category": "内容实验",
                                          "statement": "标题优先提到咖啡豆"})


def change(store, row, action="trial", **extra):
    return operator_memory.decide(store, "experience", row["id"],
                                  dict(epoch=store.scope["run_epoch"], revision=row["revision"], action=action, **extra))


def experience(store):
    return operator_plan.snapshot(store.workspace, store.scope["business_id"])["experiences"][0]


@pytest.mark.parametrize("decision", ["edit", "approve", "undo"])
def test_trial_waits_instead_of_altering_an_operator_decision(plan, decision):
    store, day, slots = plan
    if decision != "edit":
        assert support.adjust(store, day, requires_review=True) == 1
    task = support.cards(store)["topics"]
    if decision == "undo":
        support.undo(store, task)
    else:
        operator_plan.revise(store, task["id"], {"revision":task["revision"], "action":decision,
                              **({"instruction":"核对门店地址"} if decision == "edit" else {})})
    before = support.cards(store)["topics"]
    row = change(store, create(store))
    assert not row.get("trial_task_id")
    assert experience(store)["trial_state"] == "waiting"
    policy = store.policy()[1]
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots + [(day, "content", "daily:story")]))
    after = support.cards(store)
    assert experience(store)["trial_task_id"] == after["content"]["id"]
    for field in ("instruction", "reason", "revision", "status", "changes"):
        assert after["topics"][field] == before[field]


def test_cancel_from_private_api_restores_reason_without_scheduling_again(plan):
    from hermes_cli import web_server

    store, day, slots = plan
    before = support.cards(store)["topics"]
    policy = store.policy()
    trial = change(store, create(store))
    assert trial["trial_task_id"] == before["id"]
    assert experience(store)["trial_state"] == "assigned"
    with pytest.raises(ValueError, match="试验"):
        change(store, trial)
    path = "/api/plugins/operations/operator/experiences/" + trial["id"]
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    body = dict(epoch=store.scope["run_epoch"], revision=trial["revision"], action="cancel_trial")
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        for bad in ({"epoch":False}, {"revision":True}, {"previous_reason":"擅自改动"}):
            assert client.post(path, params=scope, json={**body,**bad}).status_code == 400
        result = client.post(path, params=scope, json=body)
        assert result.status_code == 200, result.text
        assert client.post(path, params=scope, json=body).status_code == 400
    list(operator_plan.scheduled(store, policy[1], datetime.now(UTC), slots))
    task = support.cards(store)["topics"]
    assert task["reason"] == before["reason"] and task["instruction"] == before["instruction"]
    assert task["revision"] == before["revision"]+2 and task["changes"][0]["action"] == "cancel_trial"
    assert not experience(store).get("trial_task_id") and not experience(store).get("experiment")
    assert store.policy() == policy
    store.plan_task_id = task["id"]
    assert not operator_memory.retrieve(store, day, "咖啡豆")


def test_unassigned_trial_can_be_cancelled_before_an_eligible_task_appears(plan):
    store, day, slots = plan
    task = support.cards(store)["topics"]
    operator_plan.revise(store, task["id"], {"action":"hold","revision":task["revision"]})
    row = change(store, create(store))
    assert not row.get("trial_task_id")
    cancel = change(store, row, "cancel_trial")
    assert cancel["status"] == "observing" and not cancel.get("trial_day")
    list(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), slots + [(day, "content", "daily:new")]))
    assert not experience(store).get("trial_task_id")


@pytest.mark.parametrize("interruption", ["edit", "start"])
def test_late_cancellation_never_rewrites_a_changed_or_started_task(plan, interruption):
    store, day, slots = plan
    row = change(store, create(store))
    task = support.cards(store)["topics"]
    if interruption == "edit":
        operator_plan.revise(store, task["id"], {"action":"edit","instruction":"人工改写","revision":task["revision"]})
    else:
        assert store.start_run(day, "topics", slots[1][2], store.policy()[0])
    before = support.cards(store)["topics"]
    with pytest.raises(ValueError):
        change(store, row, "cancel_trial")
    assert experience(store)["trial_state"] == "locked"
    assert support.cards(store)["topics"]["revision"] == before["revision"]
    assert support.cards(store)["topics"]["reason"] == before["reason"]
    assert change(store, row, "expire")["status"] == "expired"
