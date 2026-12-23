"""Business plan, evidence and enrollment through scheduler and HTTP entry points."""

from datetime import datetime, UTC

import pytest

from plugins.operations import operator_plan, operator_research
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


def test_study_plans_with_evidence_and_only_enrolls_after_login(tmp_path, monkeypatch):
    from plugins.operations import model, operator_memory, login_status

    directory = Workspaces(tmp_path)
    store = directory.store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="宠物友好门店", goal="核对到店指南")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    policy = store.policy()[1]
    now = datetime.now(UTC)
    day = local_day(policy, now)
    source = store.put(
        "source",
        {
            "url": "https://www.zhihu.com/",
            "scope_topic": policy["topic"],
            "day": day,
            "text": "周末携宠指南",
            "title": "资深店主的经验",
        },
        "sample",
    )
    candidate = [(day, "topics", "daily:sample")]
    assert list(operator_plan.scheduled(store, policy, now, candidate)) == candidate
    snapshot = operator_plan.snapshot(directory, store.scope["business_id"])
    (task,) = snapshot["tasks"]

    def completion(_store, _policy, _day, instruction, data, *, completion):
        assert data["tasks"][0]["id"] == task["id"]
        return {
            "experiences": [
                {
                    "category": "受众反馈",
                    "statement": "需要清晰的携宠说明",
                    "source_id": source,
                }
            ],
            "platforms": [
                {
                    "source_id": source,
                    "url": "https://www.zhihu.com/",
                    "reason": "有门店消费者讨论",
                    "trial_task": "准备门店指南",
                }
            ],
            "plan": [
                {
                    "id": task["id"],
                    "instruction": "核实露台规则",
                    "reason": "顾客有疑问",
                    "evidence_ids": [source],
                    "requires_review": True,
                }
            ],
        }

    monkeypatch.setattr(model, "generate", completion)
    operator_research.study(store, policy, day)
    assert list(operator_plan.scheduled(store, policy, now, candidate)) == []
    snapshot = operator_plan.snapshot(directory, store.scope["business_id"])
    (task,) = snapshot["tasks"]
    from datetime import timedelta

    deadline = datetime.fromisoformat(task["deadline"])
    approval = {"revision": task["revision"], "action": "approve"}
    with pytest.raises(ValueError, match="审批时段已结束"):
        operator_plan.revise(store, task["id"], approval, now=deadline)
    operator_plan.revise(store, task["id"], approval, now=deadline - timedelta(hours=1))
    assert list(operator_plan.scheduled(store, policy, now, candidate)) == candidate
    with pytest.raises(ValueError):
        operator_plan.revise(
            store, task["id"], {"revision": task["revision"], "action": "skip"}
        )
    (observation,) = snapshot["experiences"]
    change = {"revision": 1, "epoch": snapshot["epoch"]}
    assert operator_memory.retrieve(store, day, "携宠") == []
    operator_memory.decide(
        store, "experience", observation["id"], {**change, "action": "adopt"}
    )
    assert operator_memory.retrieve(store, day, "携宠")[0]["id"] == observation["id"]
    (platform,) = snapshot["candidates"]
    store.claim("simulation",busy=True)
    login={"worker":"simulation","platform":"zhihu","state":"logged_in","account_id":"门店"}
    login_status.observe(store,login)
    assert (
        operator_plan.snapshot(directory, store.scope["business_id"])["candidates"][0][
            "status"
        ]
        == "candidate"
    )
    operator_memory.decide(
        store, "candidate", platform["id"], {**change, "action": "enroll"}
    )
    login_status.observe(store,login)
    login_status.observe(store,login)
    (trial,) = operator_plan.snapshot(directory, store.scope["business_id"])[
        "candidates"
    ]
    assert (trial["revision"], trial["status"], trial["account"]) == (
        3,
        "trial",
        "门店",
    )
    store.daily_slot = "operator:trial:" + trial["id"]
    monkeypatch.setattr(
        model,
        "generate",
        lambda *a, **kw: {
            "title": "周末去哪",
            "body": "门店指南",
            "metric": "具体咨询",
        },
    )
    operator_research.trial(store, policy, day)
    assert (
        operator_plan.snapshot(directory, store.scope["business_id"])["drafts"][0][
            "body"
        ]
        == "门店指南"
    )
    directory.create("新业务")
    with pytest.raises(ValueError, match="切换"):
        operator_memory.decide(
            store, "experience", observation["id"], {**change, "action": "remove"}
        )


def test_http_plan_binds_business_topic_and_exposes_same_card_in_chat(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from state.store import SessionDB

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store = directory.store()
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    other = directory.create("同名主题", business=scope["business_id"])
    _, policy = store.policy()
    day = local_day(policy)
    list(
        operator_plan.scheduled(
            store, policy, datetime.now(UTC), [(day, "report", "daily:report")]
        )
    )
    with SessionDB() as sessions:
        sessions.create_session("s", source="gui")
    base = "/api/plugins/operations"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        reply = client.post(
            base + "/assistant/prepare",
            params={"business": scope["business_id"], "kind": "business"},
            json={"session_id": "s", "submission_id": "first"},
        )
        assert reply.status_code == 200, reply.text
        tasks = client.get(base + "/operator", params=other).json()["tasks"]
        assert (
            tasks
            == client.get(base + "/assistant/cards", params={"session_id": "s"}).json()[
                "plan"
            ]["tasks"]
        )
        assert (
            client.get(
                base + "/assistant/business-chat",
                params={"business": scope["business_id"]},
            ).json()["session_id"]
            == "s"
        )
        (task,) = tasks
        assert (
            client.post(
                base + "/operator/tasks/" + task["id"],
                params=other,
                json={
                    "revision": 1,
                    "action": "skip",
                    "target_topic": scope["topic_id"],
                },
            ).status_code
            == 200
        )


def test_authorized_faq_can_be_revoked_before_submit_and_thread_can_be_taken_over(
    tmp_path,
):
    from plugins.operations import (
        message_actions,
        message_review,
        messages,
        operator_memory,
    )

    store = Workspaces(tmp_path).store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="咖啡店", goal="答疑")
    policy["modules"]["dm"] = True
    policy["allowed"]["reply"] = True
    store.configure(policy, version)
    item = {
        "id": "question1",
        "content": "可以带狗吗",
        "text": "可以带狗吗",
        "thread_id": "one",
    }
    messages.read_items(store, "reply", "me", [item], auto=False, day=local_day(policy))
    (row,) = messages.listing(store)["items"]
    answer = operator_memory.author(
        store,
        {
            "epoch": store.scope["run_epoch"],
            "category": "行业知识",
            "question": item["content"],
            "statement": "可以呀 坐露台就行",
        },
    )
    message_review.decide(
        store, row["id"], {"operation": "generate", "revision": row["revision"]}
    )
    approved = messages.detail(store, row["id"])
    assert approved["flow_state"] == "execute"
    message_review.decide(
        store, row["id"], {"operation": "execute", "revision": approved["revision"]}
    )
    cmd = store.claim("worker")
    assert cmd["payload"]["proposal"]["reply"] == "可以呀 坐露台就行"
    from plugins.operations.business_run import permit_submit
    from plugins.operations.workspace_execution import observe_account
    observe_account(store, dict(worker="worker", platform="xiaohongshu", state="logged_in", account_id="me"))
    operator_memory.decide(
        store,
        "experience",
        answer["id"],
        {"epoch": store.scope["run_epoch"], "revision": 1, "action": "remove"},
    )
    with pytest.raises(messages.Conflict, match="撤回"):
        message_review.check_execution(store, cmd["id"], "worker", submitting=True)
    with store.connection() as db, pytest.raises(messages.Conflict, match="撤回"):
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, cmd["id"], "worker", store.scope["run_epoch"])
    messages.read_items(
        store,
        "reply",
        "me",
        [{**item, "id": "two"}, {**item, "id": "three"}],
        auto=False,
        day=local_day(policy),
    )
    rows = {r["target"]: r for r in messages.listing(store)["items"]}
    other = rows["two"]
    message_actions.change(
        store, other["id"], {"operation": "take", "revision": other["revision"]}
    )
    third = rows["three"]
    with pytest.raises(messages.Conflict, match="运营人员"):
        message_review.decide(
            store, third["id"], {"operation": "generate", "revision": third["revision"]}
        )


def test_runtime_builds_and_shares_one_plan_after_restart(tmp_path, monkeypatch):
    from plugins.operations import model, runtime

    directory = Workspaces(tmp_path)
    store = directory.store()
    now = datetime(2026, 12, 14, 4, tzinfo=UTC)
    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="咖啡店",
        goal="了解本地受众",
        work_start="00:00",
        work_end="18:00",
    )
    policy["modules"] = {k: k in ("industry", "report") for k in policy["modules"]}
    store.configure(policy, version)
    day = local_day(policy, now)
    store.put(
        "source",
        {
            "url": "https://www.zhihu.com/",
            "scope_topic": "咖啡店",
            "day": day,
            "text": "同城店主在论坛交流",
            "title": "门店论坛",
            "state": "read",
        },
        "source",
    )

    def exchange(*args, **kwargs):
        return {
            "platforms": [
                {
                    "url": "https://www.zhihu.com/",
                    "source_id": "source",
                    "reason": "有目标人群讨论",
                }
            ]
        }

    monkeypatch.setattr(model, "generate", exchange)
    runtime.tick(store, now, scheduled=True)
    card = operator_plan.snapshot(directory, store.scope["business_id"], day)
    (study,) = [task for task in card["tasks"] if task["stage"] == "study"]
    assert study["status"] == "completed"
    assert card["candidates"][0]["platform"] == "zhihu"
    resumed = Workspaces(tmp_path).store()
    runtime.tick(resumed, now, scheduled=True)
    same = operator_plan.snapshot(directory, store.scope["business_id"], day)
    assert [r["run_id"] for r in same["tasks"] if r["stage"] == "study"] == [
        study["run_id"]
    ]

    runtime.tick(resumed, now.replace(hour=12), scheduled=True)
    closed = operator_plan.snapshot(directory, store.scope["business_id"], day)
    assert closed["reports"] and closed["reports"][0]["summary"]
