"""The daily writer consumes authorized candidates before asking for the missing titles."""
from plugins.operations import daily_tasks, runtime, topics
from tests.plugins.operations_support import prepare_materials
from tests.plugins.test_operations_flexible_day import at, configured, write_draft

DAY = "2026-11-27"


def setup_day(tmp_path, monkeypatch):
    store, policy = configured(tmp_path)
    store.put("source", {"day": DAY, "scope_topic": policy["topic"], "text": "工具使用资料",
                         "url": "https://example.org/s"}, "s")
    prepare_materials(store, policy, DAY, monkeypatch)
    monkeypatch.setattr(runtime.workflow, "produce", write_draft)
    return store, policy


def brief(store, policy, title):
    return store.put("brief", {"day": DAY, "version": 1, "scope_topic": policy["topic"], "source_ids": ["s"],
                              "result": {"topics": [{"title": title, "source_ids": ["s"]}]}})


def test_daily_uses_existing_titles_then_only_fills_missing_count(tmp_path, monkeypatch):
    store, policy = setup_day(tmp_path, monkeypatch)
    original = brief(store, policy, "现有候选")
    store.debug_id = "debug:preview"
    brief(store, policy, "调试标题")
    del store.debug_id
    calls = []

    def generate(*args):
        calls.append(args[-1])
        return {"topics": [{"title": t, "source_ids": ["s"]} for t in ("现有候选", "新候选", "多余候选")]}

    monkeypatch.setattr(topics, "generate", generate)
    runtime.tick(store, at(DAY, "12:00"), scheduled=True)
    assert [a["title"] for a in store.objects("content")] == ["现有候选"]
    assert not calls
    for clock in ("12:10", "12:20", "12:30"):
        runtime.tick(store, at(DAY, clock), scheduled=True)
    assert len(calls) == 1
    assert calls[0]["requested_count"] == 1 and calls[0]["used_titles"] == ["现有候选"]
    assert "调试标题" not in str(calls)
    assert [t["title"] for t in topics.catalog(store, policy, DAY)["candidates"]] == ["新候选"]
    assert original in {a["id"] for a in store.objects("brief")}
    assert daily_tasks.manuscripts(store, DAY)[1] == {"现有候选", "新候选"}
    assert not list(daily_tasks.internal_slots(store, policy, DAY))


def test_raising_goal_after_planning_allows_one_refill_and_no_loop_on_duplicates(tmp_path, monkeypatch):
    store, policy = setup_day(tmp_path, monkeypatch)
    calls = []

    def generate(*args):
        calls.append(args[-1])
        return {"topics": [{"title": t, "source_ids": ["s"]} for t in ("A", "B")]}

    monkeypatch.setattr(topics, "generate", generate)
    for clock in ("11:00", "11:10", "11:20"):
        runtime.tick(store, at(DAY, clock), scheduled=True)
    assert len(daily_tasks.manuscripts(store, DAY)[0]) == 2
    store.configure({**policy, "draft_goal": 3}, 1)
    for clock in ("12:00", "12:10", "12:20"):
        runtime.tick(store, at(DAY, clock), scheduled=True)
    assert [row["requested_count"] for row in calls] == [2, 1]
    assert len(store.objects("brief")) == 1 and len(store.objects("content")) == 2


def test_continue_after_goal_change_only_retries_pending_writing_work(tmp_path, monkeypatch):
    from plugins.operations import plan_controls
    from plugins.operations.collection_ledger import load

    store, policy = setup_day(tmp_path, monkeypatch)
    policy["modules"]["research"] = True
    store.configure(policy, 1)
    brief(store, policy, "现有候选")
    for stage, slot in daily_tasks.internal_slots(store, policy, DAY):
        store.finish_run(store.start_run(DAY, stage, slot, 2), "failed", "上次失败")
    policy["draft_goal"] = 3
    store.configure(policy, 2)
    monkeypatch.setattr(runtime, "ensure_schedule", lambda _: "fixture")
    monkeypatch.setattr(daily_tasks, "period", lambda *_: (at(DAY, "13:00"), True))

    def proceed():
        plan_controls.control(store, {"version": 3, "action": "run"})
        store.daily_continue = load(store, "daily-continue:" + DAY)["request"]
        return [stage for _, stage, _ in daily_tasks.available(store, policy, at(DAY, "13:00"))]

    assert proceed() == ["content"]
    assert proceed() == ["research", "content"]


def test_standalone_topic_planning_and_used_up_debug_batch_are_independent(tmp_path, monkeypatch):
    store, policy = setup_day(tmp_path, monkeypatch)
    store.debug_id = "debug:only"
    brief(store, policy, "仅调试")
    del store.debug_id
    assert not topics.catalog(store, policy, DAY)["candidates"]
    assert list(dict(daily_tasks.internal_slots(store, policy, DAY))) == ["topics"]
    policy["modules"]["content"] = False
    store.configure(policy, 1)
    calls = []

    def generate(*args):
        calls.append(args[-1])
        return {"topics": [{"title": str(i), "source_ids": ["s"]} for i in range(12)]}

    monkeypatch.setattr(topics, "generate", generate)
    runtime.tick(store, at(DAY, "12:00"), scheduled=True)
    assert len(calls) == 1 and "requested_count" not in calls[0]
    assert len(topics.catalog(store, policy, DAY)["candidates"]) == 12
