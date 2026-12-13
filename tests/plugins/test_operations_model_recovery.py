from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from plugins.operations import daily_tasks, model, model_auth, upstream_retry
from plugins.operations.model_errors import ModelServiceUnavailable
from plugins.operations.workspaces import Workspaces


class Rejection(Exception):
    status_code = 401


def response(**kwargs):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content='{"ok":true}'), finish_reason="stop"
            )
        ],
        usage={"total_tokens": 4},
    )


def test_real_generation_gate_across_topics_and_qualified_probe(tmp_path, monkeypatch):
    from agent import auxiliary_client

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    first = directory.create("甲")
    other = directory.create("乙", business=first["business_id"])
    stores = [directory.store(s["business_id"], s["topic_id"]) for s in (first, other)]
    monkeypatch.setattr(model_auth, "route_key", lambda lane: lane)
    calls = []

    def offline(**kwargs):
        calls.append(kwargs)
        raise Rejection()

    def send(store, fn, images=()):
        return model.generate(
            store,
            store.policy()[1],
            "2026-12-02",
            "",
            {},
            manual=True,
            completion=fn,
            image_parts=images,
        )

    with pytest.raises(ModelServiceUnavailable):
        send(stores[0], offline)
    with pytest.raises(ModelServiceUnavailable):
        send(stores[1], offline)
    assert len(calls) == 1
    assert not stores[1].objects("model_trace")
    assert send(stores[1], response, [{"type": "text", "text": "图片说明"}]) == {
        "ok": True
    }
    monkeypatch.setattr(auxiliary_client, "call_llm", offline)
    with pytest.raises(ModelServiceUnavailable):
        model_auth.verify(stores[1], "text", 0)
    monkeypatch.setattr(auxiliary_client, "call_llm", response)
    assert "验证成功" in model_auth.verify(stores[1], "text", 0)["detail"]
    assert send(stores[0], response) == {"ok": True}


def test_only_retry_failed_organization_for_current_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    scope = directory.create("资料")
    store = directory.store(scope["business_id"], scope["topic_id"])
    _, policy = store.policy()
    policy.update(enabled=True, goal="写稿")
    policy["modules"] = {
        stage: stage in ("organize", "topics", "research")
        for stage in policy["modules"]
    }
    store.configure(policy, 0)
    now = datetime(2026, 12, 2, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
    day = "2026-12-02"
    store.put(
        "source",
        {
            "day": day,
            "scope_topic": policy["topic"],
            "text": "原始资料",
            "title": "新品",
        },
        "source-one",
    )
    slots = dict(daily_tasks.internal_slots(store, policy, day))
    failed = store.start_run(day, "organize", slots["organize"], 1)
    store.finish_run(failed, "failed", "模型请求超时")
    store.finish_run(
        store.start_run(day, "research", slots["research"], 1), "failed", "采集超时"
    )
    store.finish_run(
        store.start_run(day, "topics", slots["topics"], 1),
        "skipped",
        "没有当前主题可用的整理资料",
    )
    offered = upstream_retry.target(
        store, policy, day, daily_tasks.slot_states(store, policy, now, None)
    )
    assert offered["failed_id"] == failed
    upstream_retry.enqueue(store, {**offered, "version": 1}, now)
    ready = list(daily_tasks.available(store, policy, now))
    assert [(s, k) for _, s, k in ready] == [
        ("organize", slots["organize"] + ":retry:" + failed)
    ]
    store.finish_run(store.start_run(*ready[0], 1), "completed", "已整理")
    assert list(daily_tasks.available(store, policy, now)) == []
    with pytest.raises(ValueError):
        upstream_retry.enqueue(
            store, {**offered, "version": 1, "failed_id": "different"}, now
        )


def test_verified_route_releases_only_marked_internal_claims(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    scope = directory.create("资料")
    store = directory.store(scope["business_id"], scope["topic_id"])
    _, policy = store.policy()
    policy.update(enabled=True, goal="写稿")
    policy["modules"] = {s: s in ("research", "organize") for s in policy["modules"]}
    store.configure(policy, 0)
    now = datetime(2026, 12, 2, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
    day = "2026-12-02"
    slots = dict(daily_tasks.internal_slots(store, policy, day))
    failed = store.start_run(day, "organize", slots["organize"], 1)
    monkeypatch.setattr(model_auth, "route_key", lambda lane: lane)
    model_auth.block(store, "text", ("text", ""))
    store.finish_run(failed, "failed", "模型鉴权失败")
    store.finish_run(
        store.start_run(day, "research", slots["research"], 1), "failed", "采集失败"
    )
    assert list(daily_tasks.available(store, policy, now)) == []
    from agent import auxiliary_client

    monkeypatch.setattr(auxiliary_client, "call_llm", response)
    model_auth.verify(store, "text", 1)
    assert list(daily_tasks.available(store, policy, now)) == [
        (day, "organize", slots["organize"] + ":retry:" + failed)
    ]
