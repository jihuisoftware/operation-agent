"""T18. A daily suggestion cannot enable a business, a platform or an account."""
from datetime import UTC, datetime
import json

import pytest

from plugins.operations import manual_platforms, model, operator_plan, operator_research
from plugins.operations import search_lessons, search_lesson_access, workspace_broker
from plugins.operations.outcomes import StageSkipped
from plugins.operations.planning import revisions
from tests.plugins import test_operations_plan_undo as support
from tests.plugins import test_operations_search_lessons as lessons
from tests.plugins.test_operations_plan_undo import adjust, cards
from tests.plugins.test_operations_principal_ledger import login

plan = support.plan
lesson = lessons.lesson


def limits(store):
    return operator_plan.snapshot(store.workspace, store.scope["business_id"])["planning_limits"]


def stamp(store):
    return revisions.stamp(store.workspace, store.scope["business_id"])


def teach(store):
    directory = store.workspace
    account = store.scope["account"]
    page, = manual_platforms.change(directory, dict(
        action="add_platform", name="私有站点名", url="https://private.example.org/?view=PlanMarker",
        account_id=account, business_id=store.scope["business_id"]))["manual_platforms"]
    workspace_broker.poll(directory, account, "lesson", True, read_protocol=2)
    request = dict(site=page["id"], worker="lesson", epoch=store.scope["run_epoch"], account=account)
    status = search_lessons.request(store, dict(**request, action="status"))
    search_lessons.request(store, dict(**request, action="save", session=status["session"], revision=0,
                                       rule={"path": "/search", "parameter": "q", "layout": "article"}))
    del request["worker"]
    return dict(**request, version=1)


def source(store, day):
    store.put("source", {"title": "咨询", "url": "https://example.org/info",
                         "text": "读者询问豆种", "scope_topic": store.policy()[1]["topic"], "day": day}, "one")


def test_stopped_business_skips_before_model_and_shows_limits(plan, monkeypatch):
    store, day, _ = plan
    store.workspace.update_state("businesses", store.scope["business_id"], "pause")
    monkeypatch.setattr(model, "generate", lambda *_: pytest.fail("停止后不能再调用模型"))
    with pytest.raises(StageSkipped):
        operator_research.replan(store, store.policy()[1], day)
    assert "业务未运行" in str(limits(store))
    assert store.workspace.catalog()["current_business_id"] != store.scope["business_id"]


@pytest.mark.parametrize("settings", [{"enabled": False}, {"paused": True}])
def test_inactive_topic_skips_study_before_any_model_call(plan, monkeypatch, settings):
    store, day, _ = plan
    version, policy = store.policy()
    store.configure({**policy, **settings}, version)
    monkeypatch.setattr(model, "generate", lambda *_: pytest.fail("主题已停止"))
    with pytest.raises(StageSkipped, match="主题"):
        operator_research.study(store, store.policy()[1], day)
    assert "主题未启用或已暂停" in str(limits(store))


def test_missing_login_reviews_account_bound_adjustments_but_not_local_topics(plan):
    store, day, _ = plan
    policy = store.policy()[1]
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), [(day, "content", "daily:content")]))
    assert adjust(store, day, "content") == adjust(store, day, "topics") == 1
    tasks = cards(store)
    assert tasks["content"]["status"] == "review" and "账号" in tasks["content"]["question"]
    assert tasks["topics"]["status"] == "ready"
    assert store.policy()[1] == policy
    with store.connection() as db:
        for table in ("actions", "commands"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_lesson_and_login_refresh_only_on_meaningful_changes(plan):
    store, day, _ = plan
    before = stamp(store)
    lesson = teach(store)
    assert stamp(store) != before
    assert "待验证" in str(limits(store))
    saved = stamp(store)
    search_lesson_access.change(store, dict(**lesson, action="pause", revision=1))
    assert stamp(store) != saved and "已停用" in str(limits(store))
    paused = stamp(store)
    login(store)
    after = stamp(store)
    assert after != paused
    login(store)
    assert stamp(store) == after
    assert "未绑定" not in str(limits(store))
    assert "planning_limits" not in operator_plan.snapshot(store.workspace, store.scope["business_id"], day)


def test_model_only_sees_aggregate_lesson_limits_and_cannot_grant_a_search(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    lesson = teach(store)
    search_lesson_access.change(store, dict(**lesson, action="pause", revision=1))
    legacy = {"id": "manual-" + "a" * 32, "name": "已有旧链接", "url": "https://old.example.org/?secret=abc"}
    with store.workspace.connection() as db:
        db.execute("UPDATE preferences SET data=json_insert(data,'$[#]',json(?)) WHERE id=?",
                   (json.dumps(legacy), "manual-platforms:" + lesson["account"]))

    def decide(_store, _policy, _day, _instruction, data, *, completion):
        view = json.dumps(data["planning_limits"], ensure_ascii=False)
        assert "已停用" in view and "未绑定" in view and "入口待核对" in view
        for secret in (lesson["site"], "私有站点名", "private.example.org", "PlanMarker",
                       legacy["id"], legacy["name"], "old.example.org", "secret=abc"):
            assert secret not in json.dumps(data, ensure_ascii=False)
        task = next(item for item in data["tasks"] if item["stage"] == "topics")
        return {"plan": [{"id": task["id"], "instruction": "补充平台案例", "reason": "近期咨询变化",
                          "needs": "manual_search", "evidence_ids": ["one"], "requires_review": False}]}

    monkeypatch.setattr(model, "generate", decide)
    operator_research.replan(store, store.policy()[1], day)
    task = cards(store)["topics"]
    assert task["status"] == "review" and "手动" in task["question"]
    assert search_lessons.catalog(store)["items"][0]["paused"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()


def test_plan_shows_anonymous_trial_guidance_only_until_the_next_success(lesson):
    call, directory, context, client, _, _ = lesson
    path = "/api/plugins/operations/operator"
    call("save", revision=0, rule=lessons.RULE)
    before = client.get(path).json()["snapshot_version"]
    for word in ("找不到", "稀有词"):
        attempt = call("begin", revision=1, mode="trial", keyword=word)["attempt"]
        call("finish", revision=1, attempt=attempt, ids=[], code=400)
        changed = client.get(path, params={"since": before}).json()
        if word == "找不到":
            assert "1 个平台试跑没有找到结果，请换一个常见词" in str(changed["planning_limits"])
            before = changed["snapshot_version"]
        else:
            assert changed["unchanged"]
    first = call("begin", revision=1, mode="trial", keyword="红茶")["attempt"]
    call("finish", revision=1, attempt=first, ids=["post_private"])
    assert "试跑没有找到结果" not in str(limits(directory.store()))
    attempt = call("begin", revision=2, mode="trial", keyword="绿茶")["attempt"]
    call("finish", revision=2, attempt=attempt, ids=["post_private"], code=400)
    guidance = str(limits(directory.store()))
    assert "试跑结果与第一次相同" in guidance
    assert all(value not in guidance for value in (context["site"], "post_private", "绿茶", "public.example.org"))
    last = call("begin", revision=2, mode="trial", keyword="花茶")["attempt"]
    call("finish", revision=2, attempt=last, ids=["post_different"])
    corrected = str(limits(directory.store()))
    assert "已验证，逐次确认" in corrected and "试跑结果" not in corrected


def test_open_plan_refreshes_after_layout_drift_without_exposing_the_site(lesson):
    call, _, context, client, _, _ = lesson
    path = "/api/plugins/operations/operator"
    current = lessons._verify(call, call("save", revision=0, rule=lessons.RULE))
    before = client.get(path).json()
    assert "已验证，逐次确认" in str(before["planning_limits"])
    params = {"since": before["snapshot_version"]}
    token = call("begin", revision=current["revision"], mode="search", keyword="红茶")["attempt"]
    assert client.get(path, params=params).json()["unchanged"]
    call("drift", revision=current["revision"], attempt=token, reason="layout")
    changed = client.get(path, params=params).json()["planning_limits"]
    assert "页面已变化" in str(changed)
    assert all(word not in str(changed) for word in (context["site"], "红茶", "public.example.org"))


def test_learning_question_commits_or_rolls_back_with_its_plan(plan, monkeypatch):
    from plugins.operations import operator_notices
    store, day, _ = plan
    source(store, day)
    task = cards(store)["topics"]
    answer = {"plan": [{"id": task["id"], "instruction": "补充豆种", "reason": "读者提问",
                        "evidence_ids": ["one"], "requires_review": False}],
              "gaps": [{"source_id": "one", "category": "受众需求", "question": "复访需求？"}]}
    monkeypatch.setattr(model, "generate", lambda *_, completion: answer)

    def fail(*_args, **_kwargs):
        raise RuntimeError("无法保存通知")

    def gaps():
        with store.workspace.connection() as db:
            return db.execute("SELECT count(*) FROM resources WHERE kind='gap'").fetchone()[0]

    with monkeypatch.context() as scoped:
        scoped.setattr(operator_notices, "enqueue", fail)
        with pytest.raises(RuntimeError, match="无法保存通知"):
            operator_research.study(store, store.policy()[1], day)
    assert gaps() == 0 and cards(store)["topics"]["revision"] == task["revision"]
    operator_research.study(store, store.policy()[1], day)
    assert gaps() == 1 and cards(store)["topics"]["instruction"] == "补充豆种"


def reject_trial(store, lesson):
    workspace_broker.poll(store.workspace, lesson["account"], "lesson", True, read_protocol=2)
    context = {key: lesson[key] for key in ("account", "epoch", "site")}

    def send(action, **fields):
        return search_lessons.request(store, dict(**context, worker="lesson", action=action, **fields))

    session = send("status")["session"]
    attempt = send("begin", revision=1, mode="trial", keyword="测试词", guard_version=1, session=session)["attempt"]
    for phase in ("navigate", "observe"):
        send("gate", revision=1, attempt=attempt, phase=phase)
    with pytest.raises(ValueError, match="没有找到结果"):
        send("finish", revision=1, attempt=attempt, ids=[])


@pytest.mark.parametrize("change", ["lesson", "login", "policy", "trial"])
def test_revocation_while_generating_discards_the_plan_and_learning_gaps(plan, monkeypatch, change):
    store, day, _ = plan
    source(store, day)
    lesson = teach(store)
    login(store)
    original = cards(store)["topics"]

    def decide(_store, _policy, _day, _instruction, _data, *, completion):
        if change == "lesson":
            search_lesson_access.change(store, dict(**lesson, action="pause", revision=1))
            search_lesson_access.change(store, dict(**lesson, action="resume", revision=2))
        elif change == "login":
            login(store, "other")
            login(store)
        elif change == "trial":
            reject_trial(store, lesson)
        else:
            version, policy = store.policy()
            store.configure({**policy, "paused": True}, version)
            store.configure(policy, version + 1)
        return {"plan": [{"id": original["id"], "instruction": "旧建议", "reason": "咨询变化",
                          "evidence_ids": ["one"], "requires_review": False}],
                "gaps": [{"source_id": "one", "category": "受众需求", "question": "复访需求？"}]}

    monkeypatch.setattr(model, "generate", decide)
    with pytest.raises(StageSkipped):
        operator_research.study(store, store.policy()[1], day)
    assert cards(store)["topics"]["instruction"] == original["instruction"]
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM resources WHERE kind='gap'").fetchone()
