"""Daily work claims survive a second invocation, changing evidence and rollovers."""

from datetime import datetime
import json
from zoneinfo import ZoneInfo

from plugins.operations import daily_tasks, runtime, topics
from plugins.operations.store import Store
from tests.plugins.operations_support import prepare_materials


def at(day, clock):
    return datetime.fromisoformat(day + "T" + clock).replace(tzinfo=ZoneInfo("Asia/Shanghai"))


def configured(tmp_path):
    store = Store(tmp_path / "daily.db")
    _, policy = store.policy()
    policy.update(topic="工具", goal="每日分享", enabled=True, draft_goal=2)
    policy["modules"] = {k: k in ("content", "topics") for k in policy["modules"]}
    store.configure(policy, 0)
    return store, store.policy()[1]


def test_afternoon_resume_waits_for_new_topics_and_next_day_has_own_target(tmp_path, monkeypatch):
    store, policy = configured(tmp_path)
    day = "2026-11-27"
    store.put("source", {"day": day, "text": "工具使用资料", "url": "https://example.org/s"}, "s")
    prepare_materials(store, policy, day, monkeypatch)
    store.put(
        "brief",
        {
            "day": day,
            "scope_topic": policy["topic"],
            "source_ids": ["s"],
            "result": {"topics": [{"title": "第一篇", "source_ids": ["s"]}]},
        },
        "first",
    )
    monkeypatch.setattr(runtime.workflow, "research", lambda *args: None)
    monkeypatch.setattr("plugins.operations.workflow.produce", write_draft)
    monkeypatch.setattr("plugins.operations.topics.generate_topics", lambda *args: "已有选题")
    runtime.tick(store, at(day, "14:00"))
    assert daily_tasks.today(store, at(day, "14:00"))["completed"] == 1
    reopened = Store(store.path)
    runtime.tick(reopened, at(day, "14:10"))
    assert len(reopened.objects("content")) == 1
    assert daily_tasks.today(reopened, at(day, "14:10"))["waiting_topic"]
    reopened.put(
        "topic_selection",
        {"day": day, "scope_topic": policy["topic"], "origin": "manual", "title": "第二篇", "source_ids": []},
    )
    runtime.tick(reopened, at(day, "15:00"))
    assert len(reopened.objects("content")) == daily_tasks.today(reopened, at(day, "15:00"))["completed"] == 2
    assert not list(daily_tasks.available(reopened, policy, at(day, "22:30")))
    assert daily_tasks.today(reopened, at("2026-11-28", "12:00"))["completed"] == 0


def write_draft(store, policy, day, version):
    topic = topics.production_topic(store, policy, day)
    key = store.put(
        "content",
        {
            "day": day,
            "state": "pending_review",
            "review_pending": False,
            "ready": True,
            "title": topic["title"],
            "selected_topic": topic,
            "production_input": "fixture",
        },
    )
    return {"content_id": key, "ready": True}


def test_completed_production_with_failed_review_advances_to_next_topic(tmp_path, monkeypatch):
    store, policy = configured(tmp_path)
    day = "2026-11-27"
    store.put("source", {"day": day, "text": "工具使用资料", "url": "https://example.org/s"}, "s")
    prepare_materials(store, policy, day, monkeypatch)
    store.put("brief", {
        "day": day, "scope_topic": policy["topic"], "source_ids": ["s"],
        "result": {"topics": [{"title": title, "source_ids": ["s"]} for title in ("甲", "乙", "丙")]},
    })
    attempts = []

    def produce(store, policy, day, version):
        topic = topics.production_topic(store, policy, day)
        attempts.append(topic["title"])
        if len(attempts) > 1:
            return write_draft(store, policy, day, version)
        # A persisted decision predating the retry queue still consumes its topic.
        identity = store.put("content", {
            "day": day, "state": "needs_review", "review_pending": True, "ready": False,
            "title": "稿件标题", "selected_topic": topic, "production_input": "first",
            "automatic_review": {"approved": False, "reason": "模型返回的JSON格式无效"},
        })
        return {"content_id": identity, "ready": False}

    monkeypatch.setattr(runtime.workflow, "produce", produce)
    monkeypatch.setattr(topics, "generate_topics", lambda *args: "已有选题")
    for clock in ("14:00", "14:10", "14:20"):
        runtime.tick(Store(store.path), at(day, clock))
    assert attempts == ["甲", "乙"]
    assert daily_tasks.today(store, at(day, "14:20"))["completed"] == 2
    assert not store.objects("content_release")


def test_interrupted_draft_can_resume_and_missing_cover_does_not_consume_goal(tmp_path):
    store, _ = configured(tmp_path)
    day = "2026-11-27"
    pending = {"day": day, "state": "needs_review", "production_input": "first", "review_pending": True}
    store.put("content", {**pending, "title": "待续检"})
    store.put("content", {**pending, "title": "已生成", "state": "needs_material",
                          "automatic_review": {"approved": False}})
    assert daily_tasks.manuscripts(store, day) == (set(), {"已生成"})


def test_poll_uses_current_window_and_outreach_has_one_daily_claim(tmp_path):
    store, policy = configured(tmp_path)
    policy["inbox_interval"] = 60
    policy["modules"].update(comments=True, dm=True, follow=True)
    policy["receive"] = {"reply": True, "dm": True, "follow": True}
    tuples = lambda clock: [
        (stage, slot) for _, stage, slot in daily_tasks.available(store, policy, at("2026-11-27", clock))
    ]
    assert not tuples("07:59")
    morning = tuples("08:07")
    assert ("dm", "poll:08:00") in morning and ("follow", "poll:08:00") in morning
    run = store.start_run("2026-11-27", "comments", "daily:outreach", 1)
    store.finish_run(run, "completed", "已检查")
    afternoon = tuples("15:12")
    assert ("dm", "poll:15:00") in afternoon and ("comments", "daily:outreach") not in afternoon
    assert not any(slot == "poll:08:30" for _, slot in afternoon)


def test_draft_goal_counts_a_reviewed_root_once_and_excludes_debug_lineage(tmp_path):
    store, _ = configured(tmp_path)
    day = "2026-11-27"
    data = {
        "day": day,
        "production_input": "evidence",
        "title": "独立稿件",
        "ready": True,
        "state": "pending_review",
    }
    store.put("content", data, "root")
    store.put("content", {**data, "revision_root_id": "root"}, "child")
    store.put("content", {**data, "debug_id": "debug:one"}, "debug-root")
    store.put("content", {**data, "revision_root_id": "debug-root"}, "debug-child")
    assert daily_tasks.today(store, at(day, "14:00"))["completed"] == 1


def test_late_publication_receipt_is_visible_on_the_observed_day(tmp_path):
    from plugins.operations.daily_receipts import markdown, record
    from plugins.operations.policy import local_day

    store, policy = configured(tmp_path)
    with store.connection() as db:
        db.execute(
            "INSERT INTO actions(id,day,version,kind,target,state,data,result,created) VALUES ('a','2020-01-01',1,'publish','target','published',?,'{}',?)",
            (json.dumps({"content": {"title": "昨日排期的稿件"}}), "2020-01-01T00:00:00+00:00"),
        )
        record(db, {"kind": "publish", "id": "cmd", "action_id": "a"})
        report = {"day": local_day(policy), "created": "2020-01-02T00:00:00+00:00"}
        assert "昨日排期的稿件 · 已发布" in markdown(db, report, "今日小结")
        assert markdown(db, {**report, "day": "2020-01-01"}, "昨日小结") == "昨日小结"


def test_today_prioritizes_manual_help_only_after_automatic_topic_work_is_exhausted(tmp_path):
    store, policy = configured(tmp_path)
    day = "2026-11-27"
    now = at(day, "14:00")
    policy["modules"].update(dm=True)
    policy["receive"] = {"reply": False, "dm": True, "follow": False}
    store.configure(policy, 1)
    store.put("organized_source", {"scope_topic": policy["topic"], "relevant": True}, "evidence")
    def actions():
        return [item["kind"] for item in daily_tasks.today(store, now)["guidance"]["actions"]]

    assert actions() == ["login"]
    _, slot = next(row for row in daily_tasks.internal_slots(store, policy, day) if row[0] == "topics")
    store.start_run(day, "topics", slot, 2)
    assert actions() == ["login"]
    store.finish_run(store.current_run_id, "skipped", "候选已用完")
    assert actions() == ["topics", "login"]
    store.put("topic_selection", {"day": day, "scope_topic": policy["topic"], "title": "手动补题"})
    assert actions() == ["login"]
    policy["model_tokens"] = 0
    store.configure(policy, 2)
    assert actions() == ["budget", "login"]


def test_today_offers_current_failed_slot_once_until_continue_is_consumed(tmp_path):
    from plugins.operations.collection_ledger import save

    store, policy = configured(tmp_path)
    day = "2026-11-27"
    now = at(day, "14:00")
    store.put("organized_source", {"scope_topic": policy["topic"], "relevant": True}, "evidence")
    store.put("topic_selection", {"day": day, "scope_topic": policy["topic"], "title": "可用题目"})
    _, slot = next(row for row in daily_tasks.internal_slots(store, policy, day) if row[0] == "content")
    store.finish_run(store.start_run(day, "content", slot, 1), "failed", "写稿服务超时")
    view = daily_tasks.today(store, now)["guidance"]
    assert view["actions"][0]["kind"] == "continue"
    assert "写稿服务超时" in view["actions"][0]["detail"]
    save(store, "daily_continue", "daily-continue:" + day, {"version": 1, "request": "one"})
    assert not daily_tasks.today(store, now)["guidance"]["actions"]
    assert not daily_tasks.today(store, at(day, "23:00"))["guidance"]["actions"]
    store.finish_run(store.start_run(day, "content", slot + ":retry:one", 1), "failed", "再次超时")
    assert daily_tasks.today(store, now)["guidance"]["actions"][0]["kind"] == "continue"


def test_daily_goal_leaves_inbox_and_publication_queue_visible(tmp_path):
    store, policy = configured(tmp_path)
    day = "2026-11-27"
    now = at(day, "14:00")
    policy.update(draft_goal=1, receive={"reply": False, "dm": True, "follow": False})
    policy["modules"]["dm"] = True
    store.configure(policy, 1)
    store.put("content", {"day": day, "title": "已成稿", "production_input": "used",
                          "state": "pending_review", "ready": True}, "draft")
    store.put("content_release", {"content_id": "draft", "state": "scheduled",
                                  "publish_at": "2026-11-28T09:00:00+08:00"})
    page = daily_tasks.today(store, now)
    assert page["completed"] == page["goal"] == 1
    assert [item["kind"] for item in page["guidance"]["actions"]] == ["login"]
    assert page["queue"][0]["content_id"] == "draft"
    policy["paused"] = True
    store.configure(policy, 2)
    assert daily_tasks.today(store, now)["guidance"]["actions"][0]["kind"] == "topic_status"


def test_today_links_current_version_and_keeps_missing_receipts(tmp_path):
    store, _ = configured(tmp_path)
    day = '2026-11-27'
    base = {'day': day, 'production_input': 'input', 'title': '原稿', 'ready': True}
    store.put('content', base, 'root')
    store.put('content', {**base, 'revision_root_id': 'root', 'title': '第二版'}, 'child')
    store.put('content', {**base, 'revision_root_id': 'root', 'debug_id': 'debug:x'}, 'debug')
    store.put('daily_draft', {'day': day, 'root': 'missing', 'topic': '历史标题'})
    result = daily_tasks.today(store, at(day, '18:30'))
    assert result['completed'] == 2
    assert {(m['root_id'], m['content_id'], m['title']) for m in result['manuscripts']} == {
        ('root', 'child', '第二版'), ('missing', None, '历史标题')}


def test_waits_for_topic_local_window_only_while_plan_can_still_operate(tmp_path):
    store, policy = configured(tmp_path)
    day = '2026-11-27'
    for clock, expected_day in [('04:00', day), ('23:00', '2026-11-28')]:
        assert daily_tasks.today(store, at(day, clock))['next_window_at'] == expected_day + 'T08:00:00+08:00'
    store.configure({**policy, 'deadline': day}, 1)
    result = daily_tasks.today(store, at(day, '23:00'))
    assert result['next_window_at'] is None
    assert result['guidance']['actions'][0]['kind'] == 'deadline'
