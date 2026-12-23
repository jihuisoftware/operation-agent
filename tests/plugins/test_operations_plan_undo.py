"""Daily adjustments remain traceable and reversible until execution or a human decision."""
from datetime import UTC, datetime, timedelta

import pytest
from starlette.testclient import TestClient

from plugins.operations import operator_feedback, operator_plan, operator_planning
from plugins.operations.evaluation.outcomes import evaluate
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def plan(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    directory = Workspaces()
    store = directory.store()
    version, policy = store.policy()
    now = datetime.now(UTC)
    policy.update(enabled=True, topic="咖啡", goal="增加复访", work_start="00:00", work_end="23:59",
                  timezone="UTC" if now.hour < 22 else "Asia/Shanghai")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    policy = store.policy()[1]
    day = local_day(policy, now)
    slots = [(day, stage, "daily:" + stage) for stage in ("analytics", "topics", "browse")]
    list(operator_plan.scheduled(store, policy, now, slots))
    return store, day, slots


def cards(store):
    plan = operator_plan.snapshot(store.workspace, store.scope["business_id"])
    return {row["stage"]: row for row in plan["tasks"]}


def adjust(store, day, stage="topics", **changes):
    eligible = operator_planning.inputs(store, day)[0]
    task = next(item for item in eligible if item["stage"] == stage)
    proposal = {"id": task["id"], "instruction": "写豆种回访指南", "reason": "近期读者反复提问",
                "evidence_ids": ["question"], "priority": "first", "requires_review": False, **changes}
    return operator_planning.apply(store, day, [proposal], eligible,
                                   {"question": "公开问题 · 豆种", "counter": "试验 · 同类收藏下降"})


def undo(store, task, **overrides):
    return operator_plan.revise(store, task["id"], {"action": "undo", "revision": task["revision"],
                                "epoch": store.scope["run_epoch"], **overrides})


def test_undo_restores_slot_order_and_previous_facts_and_is_counted_as_correction(plan):
    store, day, slots = plan
    original = cards(store)["topics"]
    assert adjust(store, day) == 1
    changed = cards(store)["topics"]
    assert changed["can_undo"] and changed["status"] == "ready"
    assert next(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), slots)) == slots[1]
    assert undo(store, changed)["ok"]
    restored = cards(store)["topics"]
    for field in ("id", "slot", "state", "instruction", "reason", "priority", "basis", "question"):
        assert restored[field] == original[field]
    assert restored["changes"][0]["reverted_revision"] == changed["revision"]
    assert not restored["can_undo"] and restored["revision"] == changed["revision"] + 1
    assert list(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), slots)) == slots
    with store.connection() as db:
        feedback = operator_feedback.decisions(db, day)
        assert feedback["undo"] == feedback["total"] == 1 and feedback["automatic"] == 0
        assert evaluate(store, db, day)["corrections"] == 1
    assert all(t["id"] != changed["id"] for t in operator_planning.inputs(store, day)[0])
    for task in (changed, restored):
        with pytest.raises(ValueError):
            undo(store, task)


def test_counterevidence_requires_review_and_undo_uses_only_the_server_snapshot(plan):
    store, day, _ = plan
    review = (datetime.fromisoformat(day) + timedelta(days=4)).date().isoformat()
    assert adjust(store, day, counter_evidence_ids=["counter"], review_on=review,
                  reconsider_if="复访没有提升", cost=4, risk=2, benefit=5, confidence=95) == 1
    task = cards(store)["topics"]
    assert task["status"] == "review" and task["question"] and task["can_undo"]
    decision = task["changes"][0]
    assert decision["counter_basis"] == ["试验 · 同类收藏下降"]
    assert decision["goal"] == "增加复访" and decision["review_on"] == review
    assert decision["reconsider_if"] == "复访没有提升"
    assert decision["alternatives"][0]["factors"] == [5, 3, 4, 2, 95]
    for invalid in ({"instruction": "变更"}, {"previous_reason": "伪造"}, {"epoch": False}, {"revision": True}):
        with pytest.raises(ValueError):
            undo(store, task, **invalid)
    undo(store, task)
    restored = cards(store)["topics"]
    assert restored["status"] == "ready" and not restored["question"] and not restored["basis"]


def test_undo_last_of_two_agent_adjustments_recovers_first_priority_and_explanation(plan):
    store, day, _ = plan
    assert adjust(store, day) == 1
    first = cards(store)["topics"]
    assert adjust(store, day, priority="later", instruction="改做冲泡指南", reason="第二次建议",
                  evidence_ids=["counter"], requires_review=True) == 1
    undo(store, cards(store)["topics"])
    restored = cards(store)["topics"]
    assert restored["priority"] == "first"
    assert restored["basis"] == first["basis"] and restored["instruction"] == first["instruction"]
    assert restored["reason"] == first["reason"] and restored["status"] == "ready"


def test_skipped_optional_browse_can_be_restored_but_approved_skip_cannot(plan):
    store, day, _ = plan
    assert adjust(store, day, "browse", mode="skip") == 1
    skipped = cards(store)["browse"]
    assert skipped["status"] == "skipped" and skipped["can_undo"]
    undo(store, skipped)
    assert cards(store)["browse"]["status"] == "ready"
    assert adjust(store, day, requires_review=True) == 1
    task = cards(store)["topics"]
    operator_plan.revise(store, task["id"], {"action": "skip", "revision": task["revision"]})
    with pytest.raises(ValueError):
        undo(store, cards(store)["topics"])


@pytest.mark.parametrize("action", ["approve", "edit", "take", "hold", "start", "policy", "slot"])
def test_later_human_or_scheduler_changes_fence_undo(plan, action):
    store, day, slots = plan
    assert adjust(store, day, requires_review=action == "approve") == 1
    task = cards(store)["topics"]
    version, policy = store.policy()
    if action == "start":
        assert store.start_run(day, "topics", slots[1][2], version)
    elif action == "policy":
        store.configure({**policy, "goal": "新目标"}, version)
    elif action == "slot":
        list(operator_plan.scheduled(store, policy, datetime.now(UTC), [(day, "topics", "daily:changed")]))
    else:
        operator_plan.revise(store, task["id"], {"action": action, "revision": task["revision"],
                                                 **({"instruction": "人工修改"} if action == "edit" else {})})
    live = cards(store)["topics"]
    assert not live["can_undo"]
    for row in (task, live):
        with pytest.raises(ValueError):
            undo(store, row)
    assert cards(store)["topics"]["instruction"] == live["instruction"]


def test_ineligible_or_untraceable_proposal_is_not_applied(plan):
    store, day, _ = plan
    for fields in ({"counter_evidence_ids": ["missing"]}, {"counter_evidence_ids": ["question"]},
                   {"review_on": "yesterday"}, {"review_on": "2000-01-01"}):
        assert not adjust(store, day, **fields)
    task = cards(store)["topics"]
    operator_plan.revise(store, task["id"], {"action": "edit", "revision": task["revision"], "instruction": "保留"})
    live = cards(store)["topics"]
    proposal = {"id": live["id"], "instruction": "覆盖", "reason": "忽略原内容", "evidence_ids": ["q"]}
    assert not operator_planning.apply(store, day, [proposal], [live], {"q": "依据"})
    assert cards(store)["topics"]["instruction"] == "保留"


def test_http_undo_is_scoped_versioned_and_visible_to_polling_clients(plan):
    from hermes_cli import web_server

    store, day, _ = plan
    assert adjust(store, day) == 1
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        path = "/api/plugins/operations/operator"
        before = client.get(path).json()
        task = next(t for t in before["tasks"] if t["stage"] == "topics")
        body = {"epoch": before["epoch"], "target_topic": task["topic_id"], "action": "undo", "revision": task["revision"]}
        api = path + "/tasks/" + task["id"]
        for invalid in ({"epoch": body["epoch"] + 1}, {"target_topic": "missing"}):
            assert client.post(api, json={**body, **invalid}).status_code == 400
        assert client.post(api, json=body).status_code == 200
        assert client.post(api, json=body).status_code == 400
        after = client.get(path, params={"since": before["snapshot_version"]}).json()
        changed = next(t for t in after["tasks"] if t["id"] == task["id"])
        assert changed["changes"][0]["action"] == "undo" and changed["priority"] == "normal"


def test_undo_drops_only_the_matching_undelivered_review_notice(plan):
    from plugins.operations import operator_notices

    store, day, _ = plan
    assert adjust(store, day, requires_review=True) == 1
    assert adjust(store, day, stage="analytics", requires_review=True) == 1
    undo(store, cards(store)["topics"])
    with store.workspace.connection() as db:
        notices = operator_notices.claim(store.workspace, db, store.scope["account"], "reader", [])
    assert len([n for n in notices if "计划调整需要确认" in n["message"]]) == 1


def test_only_one_window_can_restore_and_run_claim_observes_the_winning_instruction(plan):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    store, day, slots = plan
    assert adjust(store, day) == 1
    task = cards(store)["topics"]
    gate = Barrier(2)
    stores = [store.workspace.store() for _ in range(2)]

    def restore():
        gate.wait(timeout=10)
        try:
            undo(stores[0], task)
        except ValueError as exc:
            assert "任务已开始" in str(exc)
            return False
        return True

    def claim():
        gate.wait(timeout=10)
        return stores[1].start_run(day, "topics", slots[1][2], stores[1].policy()[0])

    with ThreadPoolExecutor(2) as pool:
        restore_result, claim_result = pool.submit(restore), pool.submit(claim)
        restored, run = restore_result.result(), claim_result.result()
    assert run
    expected = "" if restored else task["instruction"]
    assert stores[1].plan_instruction == cards(store)["topics"]["instruction"] == expected
    with pytest.raises(ValueError):
        undo(store, cards(store)["topics"])
    stores[1].finish_run(run, "completed")


def test_expired_or_changed_account_cannot_be_restored_to_ready(plan):
    store, day, _ = plan
    assert adjust(store, day, requires_review=True) == 1
    task = cards(store)["topics"]
    with pytest.raises(ValueError, match="审批时段"):
        operator_plan.revise(store, task["id"], {"action": "undo", "revision": task["revision"], "epoch": task["epoch"]},
                             now=datetime.fromisoformat(task["deadline"]))
    list(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), [(day, "content", "daily:draft")]))
    assert adjust(store, day, stage="content", requires_review=True) == 1
    draft = cards(store)["content"]
    with store.workspace.connection() as db:
        db.execute("UPDATE accounts SET identity='new-account' WHERE id=?", (store.scope["account"],))
    with pytest.raises(ValueError, match="账号"):
        undo(store, draft)
    assert cards(store)["content"]["state"] == "review"


def test_undo_counts_towards_caution_without_affecting_any_publication(plan):
    store, day, _ = plan
    for stage in ("topics", "analytics", "browse"):
        assert adjust(store, day, stage) == 1
        undo(store, cards(store)[stage])
    with store.connection() as db:
        values = evaluate(store, db, day)
        assert values["caution"] and values["corrections"] == values["undo"] == 3
        assert not db.execute("SELECT * FROM commands").fetchall()
        assert not db.execute("SELECT * FROM actions").fetchall()
    list(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), [(day, "publish", "daily:publish")]))
    publish = cards(store)["publish"]
    proposal = {"id": publish["id"], "instruction": "新指令", "reason": "候选", "evidence_ids": ["e"]}
    assert operator_planning.apply(store, day, [proposal], [publish], {"e": "来源"}) == 0
    assert cards(store)["publish"]["revision"] == publish["revision"]


def test_evidence_labels_and_frozen_goal_survive_actual_study_and_undo(plan, monkeypatch):
    from plugins.operations import model, operating_goals, operator_research

    store, day, slots = plan
    epoch = store.scope["run_epoch"]
    policy = store.policy()[1]
    operating_goals.revise(store, {"epoch": epoch, "revision": 0, "week": "初次来店", "stop": "到店数下降"})
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots))
    for key, title in (("one", "咨询增加"), ("two", "复访下降")):
        store.put("source", {"title": title, "url": "https://example.org/" + key,
                             "text": title, "scope_topic": policy["topic"], "day": day}, key)

    def decide(_store, _policy, _day, _instruction, data, *, completion):
        task = next(item for item in data["tasks"] if item["stage"] == "topics")
        assert data["operating_day"] == day
        assert {"one", "two"} <= {item["id"] for item in data["sources"]}
        return {"plan": [{"id": task["id"], "instruction": "试写到店指引", "reason": "近期咨询变化",
                          "evidence_ids": ["one"], "counter_evidence_ids": ["two"], "requires_review": False}]}

    monkeypatch.setattr(model, "generate", decide)
    operator_research.study(store, policy, day)
    task = cards(store)["topics"]
    decision = task["changes"][0]
    assert task["status"] == "review" and task["decision_revision"] == task["revision"]
    assert decision["goal"] == "初次来店" and decision["reconsider_if"] == "到店数下降"
    assert decision["basis"] == ["资料 · 咨询增加"] and decision["counter_basis"] == ["资料 · 复访下降"]
    assert decision["alternatives"][0]["default_review"] and decision["alternatives"][0]["default_estimates"]
    assert decision["review_on"] == (datetime.fromisoformat(day) + timedelta(days=7)).date().isoformat()
    undo(store, task)
    assert cards(store)["topics"]["decision_revision"] is None
