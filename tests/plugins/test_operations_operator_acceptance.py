"""Exercise the operator upgrade against isolated ledgers and simulated delivery."""

from datetime import datetime, UTC, date, timedelta
import pytest

from plugins.operations import (
    direct_messages,
    message_review,
    messages,
    operator_memory,
    operator_plan,
    operator_planning,
    operator_notices,
)
from plugins.operations.planning import revisions, trials
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def shop(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="咖啡店",
        goal="经营门店",
        knowledge=["可以呀 坐露台就行"],
        receive={"reply": True, "dm": True, "follow": False},
        notification_platforms=["xiaohongshu"],
    )
    policy["modules"].update(dm=True, industry=True, content=True)
    policy["allowed"].update(reply=True, dm=True)
    store.configure(policy, version)
    with directory.connection() as db:
        db.execute(
            "UPDATE accounts SET identity='me' WHERE id=?", (store.scope["account"],)
        )
    return store


def test_notification_scope_can_be_revoked_after_approval(shop):
    version, policy = shop.policy()
    day = local_day(policy)
    item = {"id": "u1", "text": "能带狗吗", "content": "能带狗吗"}
    messages.read_items(shop, "reply", "me", [item], auto=False, day=day)
    operator_memory.author(
        shop,
        {
            "epoch": shop.scope["run_epoch"],
            "category": "行业知识",
            "statement": "可以呀 坐露台就行",
            "question": item["content"],
        },
    )
    message_review.prepare_notifications(shop, policy, day, version)
    row = messages.listing(shop)["items"][0]
    assert row["state"] == "review_approved"
    shop.configure({**policy, "notification_platforms": ["zhihu"]}, version)
    version, policy = shop.policy()
    message_review.execute_approved_notifications(shop, policy, day, version)
    with pytest.raises(ValueError):
        message_review.decide(
            shop, row["id"], {"operation": "execute", "revision": row["revision"]}
        )
    with shop.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM commands WHERE kind='message_review'"
        ).fetchone()


def test_private_receipt_is_read_only_and_human_decision_is_final(shop):
    from plugins.operations.workspace_execution import observe_account
    observe_account(shop, dict(worker="sim", platform="xiaohongshu", state="logged_in", account_id="me"))
    day = local_day(shop.policy()[1])
    item = {
        "id": "m1",
        "text": "能带狗吗",
        "thread_id": "t",
        "inbound": True,
        "direction": "incoming",
    }
    messages.read_items(shop, "dm", "me", [item], auto=False, day=day)
    inbox = direct_messages.inbox(shop)
    request = {
        **inbox,
        **inbox["items"][0],
        "knowledge": 0,
        "text": "可以呀 坐露台就行",
    }
    submitted = direct_messages.send(shop, request)
    with pytest.raises(ValueError):
        direct_messages.send(shop, request)
    command = shop.claim("sim")
    assert command["kind"] == "interact"
    from plugins.operations.business_run import permit_submit

    with shop.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(shop, db, command["id"], "sim", shop.scope["run_epoch"])
    shop.acknowledge(command["id"], "sim", {"state": "unknown", "submitted": True})
    assert shop.claim("sim") is None
    row = direct_messages.inbox(shop)["items"][0]
    assert row["state"] == "verify"
    body = {**request, **row, **submitted, "operation": "verify"}
    direct_messages.reconcile(shop, body)
    check = shop.claim("sim")
    assert check["kind"] == "verify" and check["payload"]["operator_dm"] == "verify"
    direct_messages.reconcile(
        shop, {**body, "operation": "sent", "evidence": "在原会话看到发出记录"}
    )
    shop.acknowledge(check["id"], "sim", {"state": "unknown"})
    assert direct_messages.inbox(shop)["items"][0]["state"] == "replied"
    assert shop.objects("inbox") == []


def test_competing_plans_and_corrective_review(shop):
    policy = shop.policy()[1]
    now = datetime.now(UTC)
    day = local_day(policy, now)
    steps = [(day, "topics", "daily:topics"), (day, "content", "daily:content")]
    list(operator_plan.scheduled(shop, policy, now, steps))
    tasks, _, _, _ = operator_planning.inputs(shop, day)
    first, second = tasks
    base = {
        "id": first["id"],
        "instruction": "写专业指南",
        "reason": "客户反复咨询",
        "evidence_ids": ["q"],
        "requires_review": False,
    }
    proposals = [
        base,
        {**base, "benefit": 5, "confidence": 95, "instruction": "写宠物指南"},
        {**base, "id": second["id"], "instruction": "承诺退款", "risk": 4},
    ]
    assert operator_planning.apply(shop, day, proposals, tasks, {"q": "用户提问"}) == 2
    plan = operator_plan.snapshot(shop.workspace, shop.scope["business_id"], day)
    by_id = {t["id"]: t for t in plan["tasks"]}
    assert by_id[first["id"]]["instruction"] == "写宠物指南"
    assert len(by_id[first["id"]]["changes"][0]["alternatives"]) == 2
    assert by_id[second["id"]]["status"] == "review"
    assert operator_planning.apply(shop, day, proposals, tasks, {"q": "用户提问"}) == 0


def test_index_and_dashboard_version_respect_conflicts_and_withdrawal(shop):
    business = shop.scope["business_id"]
    day = local_day(shop.policy()[1])

    def stamp():
        return revisions.stamp(shop.workspace, business)

    before = stamp()
    base = {"epoch": shop.scope["run_epoch"], "category": "视觉风格"}
    one = operator_memory.author(shop, {**base, "statement": "建议封面留白"})
    assert stamp() != before
    token = stamp()
    assert operator_memory.retrieve(shop, day, "封面")[0]["id"] == one["id"]
    assert stamp() == token
    two = operator_memory.author(shop, {**base, "statement": "不建议封面留白"})
    assert not operator_memory.retrieve(shop, day, "封面")
    operator_memory.decide(
        shop,
        "experience",
        two["id"],
        {"epoch": base["epoch"], "action": "expire", "revision": 1},
    )
    assert operator_memory.retrieve(shop, day, "封面")[0]["id"] == one["id"]


def test_pilot_quota_and_notification_delivery(shop):
    day = local_day(shop.policy()[1])
    later = (date.fromisoformat(day) + timedelta(days=7)).isoformat()
    trials_list = [{"id": "a", "review_on": later}, {"id": "b", "review_on": later}]
    with shop.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        for _ in range(2):
            operator_notices.enqueue(shop, db, "open", day, "今日计划")
    with shop.workspace.connection() as db:
        args = (shop.workspace, db, shop.scope["account"], "sim")
        items = operator_notices.claim(*args, [])
        assert len(items) == 1
        assert not operator_notices.claim(*args, [items[0]["id"]])
    assert trials.choose(shop, day, trials_list)["id"] == "a"
    shop.put("platform_draft", {"candidate_id": "a", "day": day})
    assert trials.choose(shop, day, trials_list) is None
    assert trials.choose(shop, later, trials_list) is None
    trials_list[1]["review_on"] = (
        date.fromisoformat(later) + timedelta(days=7)
    ).isoformat()
    assert trials.choose(shop, later, trials_list)["id"] == "b"


@pytest.mark.parametrize("overlap", [False, True])
def test_two_windows_share_one_review_basis_and_keep_original_task(shop, tmp_path, overlap, monkeypatch):
    from plugins.operations.operator_experiments import lessons
    from plugins.operations.planning.readings import Decision

    version, policy = shop.policy()
    day = local_day(policy)
    epoch = shop.scope["run_epoch"]
    shop.usage_db_path = tmp_path / "usage.db"
    slot = "daily:experiment"
    list(
        operator_plan.scheduled(
            shop, policy, datetime.now(UTC), [(day, "content", slot)]
        )
    )
    item = operator_memory.author(
        shop, {"epoch": epoch, "category": "内容实验", "statement": "换成问句标题"}
    )
    trial = operator_memory.decide(
        shop,
        "experience",
        item["id"],
        {
            "action": "trial",
            "epoch": epoch,
            "revision": item["revision"],
            "metric": "咨询",
            "control": "base",
        },
    )
    task = trial["trial_task_id"]
    run = shop.start_run(day, "content", slot, version)
    assert run and shop.plan_task_id == task
    shop.put("content", {"title": "门店时间", "day": day, "run_id": run}, "new")
    shop.finish_run(run, "completed")
    adopted = operator_memory.decide(
        shop,
        "experience",
        item["id"],
        {"action": "adopt", "epoch": epoch, "revision": trial["revision"]},
    )
    assert adopted["trial_task_id"] == task

    def after(n):
        return (date.fromisoformat(day) + timedelta(days=n)).isoformat()

    def review(n):
        for key, value in (("base", 8), ("new", 2)):
            shop.put(
                "metric",
                {
                    "day": after(n),
                    "name": "咨询",
                    "value": value,
                    "definition": "一周咨询",
                    "account_id": "me",
                    "window_hours": 168,
                    **({"observed_at": after(n) + ("T15:00:00Z" if n == 7 else "T14:59:59Z")}
                       if overlap else {}),
                    "content_id": key,
                    "platform": "xiaohongshu",
                    "unit": "次",
                },
                key + str(n),
            )
        _, _, metrics, due = operator_planning.inputs(shop, after(n))
        assert len(due) == 1
        response = {"reviews": [{"id": item["id"], "conclusion": "相反的模型判断", "metric_ids": ["未提供"]}]}
        operator_planning.apply(shop, after(n), [], [], {}, decision=Decision(metrics, due, response))
        return due

    review(7)
    due = review(14)
    if overlap:
        assert not lessons(shop, after(15))
        assert due[0]["comparisons"] == []
        with shop.workspace.connection() as db:
            reviewed, = operator_memory.records(db, shop.scope["business_id"], "experience")
        assert reviewed["guidance"] == "observe" and len(reviewed["observations"]) == 1
        assert "重叠" in reviewed["conclusion"] and not reviewed["metric_ids"]
        return
    (lesson,) = lessons(shop, after(15))
    assert lesson["guidance"] == "avoid"
    assert all(r["window_hours"] == 168 and r["samples"] == [1, 1] for r in lesson["observations"])
    with shop.workspace.connection() as db:
        (reviewed,) = operator_memory.records(
            db, shop.scope["business_id"], "experience"
        )
    assert "避免重复" in reviewed["conclusion"]
    assert set(reviewed["metric_ids"]) == {"new14", "base14"}

    from plugins.operations import service

    correction = {
        "day": after(14), "name": "咨询", "value": 12, "definition": "一周咨询",
        "account_id": "me", "window_hours": 168, "content_id": "new", "platform": "xiaohongshu",
        "id": "corrected", "source": "手动核对", "surface": "app", "unit": "次",
        "observed_at": after(14) + "T15:00:00Z",
    }

    def fail_save(*args):
        raise RuntimeError("无法更新复盘")

    with monkeypatch.context() as patch:
        patch.setattr(operator_memory, "save", fail_save)
        with pytest.raises(RuntimeError, match="无法更新复盘"):
            service.add_record(shop, "metric", correction)
    assert lesson in lessons(shop, after(15))
    assert "metric:corrected" not in {r["id"] for r in shop.objects("metric")}
    service.add_record(shop, "metric", correction)
    assert not lessons(shop, after(15))
    with shop.workspace.connection() as db:
        revised, = operator_memory.records(db, shop.scope["business_id"], "experience")
        assert revised["status"] == "adopted" and revised["trial_task_id"] == task
        assert revised["observations"][-1]["superseded"] and revised["guidance"] == "observe"
        assert revised["observations"][0] == reviewed["observations"][0]
        assert reviewed in operator_memory.records(db, shop.scope["business_id"], "experience_version")

    review(21)
    assert not lessons(shop, after(22))
    review(28)
    resumed, = lessons(shop, after(29))
    assert resumed["guidance"] == "avoid"
    assert [s["day"] for s in resumed["observations"]] == [after(21), after(28)]


def test_failed_tasks_trigger_review_even_when_model_requests_auto(shop):
    version, policy = shop.policy()
    day = local_day(policy)
    for index in range(3):
        run = shop.start_run(day, "topics", "daily:bad" + str(index), version)
        shop.finish_run(run, "failed", "模拟失败")
    list(
        operator_plan.scheduled(
            shop, policy, datetime.now(UTC), [(day, "topics", "daily:next")]
        )
    )
    tasks, *_ = operator_planning.inputs(shop, day)
    proposal = {
        "id": tasks[0]["id"],
        "instruction": "补充适用条件",
        "reason": "反复询问",
        "evidence_ids": ["q"],
        "requires_review": False,
    }
    operator_planning.apply(shop, day, [proposal], tasks, {"q": "用户询问"})
    assert shop.start_run(day, "topics", "daily:next", version) is None
    plan = operator_plan.snapshot(shop.workspace, shop.scope["business_id"], day)
    assert (
        plan["tasks"][0]["status"] == "review"
        and "失败" in plan["tasks"][0]["question"]
    )


def test_learning_uses_bounded_public_search_terms_and_rejects_unknown_sources(
    shop, monkeypatch
):
    from plugins.operations import collection, model, operator_learning

    day = local_day(shop.policy()[1])
    policy = shop.policy()[1]
    question = "如何改进封面构图 13900000000"
    operator_learning.queue(
        shop,
        day,
        [{"category": "视觉风格", "source_id": "q", "question": question}],
        {"q"},
    )
    shop.learning_gap = operator_learning.choose(shop, policy, day)

    def collect(store, policy, day):
        queries = store.run_options["learning_queries"]
        assert all("封面" in q and "13900000000" not in q for q in queries)
        store.put(
            "source",
            {
                "title": "专业设计指南",
                "text": "封面设计需要合理留白",
                "scope_topic": policy["topic"],
                "day": day,
                "url": "https://example.org/guide",
                "origins": [{"query": queries[0]}],
            },
            "guide",
        )

    monkeypatch.setattr(collection, "collect", collect)
    monkeypatch.setattr(
        model,
        "generate",
        lambda *a, **k: {
            "findings": [
                {"statement": "注意留白", "source_ids": ["guide"]},
                {"statement": "未知来源", "source_ids": ["invented"]},
            ]
        },
    )
    operator_learning.learn(shop, policy, day)
    result = operator_plan.snapshot(shop.workspace, shop.scope["business_id"])
    assert not result["gaps"]
    assert [r["statement"] for r in result["experiences"]] == ["注意留白"]
    assert result["experiences"][0]["source_type"] == "专业资料"


def test_manual_intake_obeys_platform_and_category_scope(shop, monkeypatch):
    from plugins.operations import notification_intake

    version, policy = shop.policy()
    policy.update(receive_reactions=False, notification_platforms=["zhihu"])
    shop.configure(policy, version)
    calls = []

    def read(store, kind, payload):
        calls.append((kind, payload["notification_sources"]))
        return {
            "notification_platform": "zhihu",
            "platform_identity": "demo",
            "groups": {"reply": []},
        }

    monkeypatch.setattr(notification_intake, "browser", read)
    with pytest.raises(ValueError, match="开启"):
        notification_intake.sync(shop, platform="xiaohongshu")
    assert not calls
    assert notification_intake.sync(shop, platform="zhihu") == {"reply": 0}
    assert calls == [("account", ["reply"])]


def test_manual_request_precedes_other_topics_and_stopped_business_cannot_notify(shop):
    from plugins.operations import business_strategy, workspace_runtime

    directory = shop.workspace
    business = shop.scope["business_id"]
    second = directory.create("手冲", business=business)
    peer = directory.store(business, second["topic_id"])
    version, policy = peer.policy()
    policy["modules"]["content"] = True
    peer.configure({**policy, "enabled": True, "goal": "分享冲煮经验"}, version)
    workspace_runtime.request_run(peer, "review-first")
    catalog = directory.catalog()
    topics = catalog["topics"]
    now = datetime.now(UTC).replace(hour=3, minute=0)
    result = business_strategy.coordinate(directory, catalog, topics, now)
    assert result["focus"] == peer.scope["id"] == topics[0]["id"]
    assert (
        business_strategy.context(peer, local_day(policy, now))["focus"]
        == peer.scope["id"]
    )
    with shop.connection() as db:
        operator_notices.enqueue(shop, db, "open", "old-plan", "旧业务计划")
    directory.create("新业务")
    with directory.connection() as db:
        assert not operator_notices.claim(
            directory, db, shop.scope["account"], "desktop", []
        )
    assert not business_strategy.context(
        directory.store(business, peer.scope["id"]), local_day(policy, now)
    )


def test_manual_platform_receipt_binds_domain_revision_and_campaign(shop, monkeypatch):
    from plugins.operations import (
        model,
        operator_research,
        platform_discovery,
        platform_trials,
    )

    policy = shop.policy()[1]
    day = local_day(policy)
    epoch = shop.scope["run_epoch"]
    url = "https://community.example.org/"
    platform_discovery.discover(
        shop,
        day,
        [{"source_id": "s", "url": url, "reason": "有本地顾客讨论"}],
        [{"id": "s", "url": url}],
    )
    with shop.workspace.connection() as db:
        (candidate,) = operator_memory.records(
            db, shop.scope["business_id"], "candidate"
        )
    for operation in ("enroll", "manual"):
        candidate = operator_memory.decide(
            shop,
            "candidate",
            candidate["id"],
            {"epoch": epoch, "revision": candidate["revision"], "action": operation},
        )
    shop.daily_slot = "operator:trial:" + candidate["id"]
    monkeypatch.setattr(
        model,
        "generate",
        lambda *a, **kw: {
            "title": "手冲指南",
            "body": "磨豆粗细如何选择",
            "metric": "收藏",
        },
    )
    operator_research.trial(shop, policy, day)
    (draft,) = platform_trials.drafts(shop)
    assert platform_trials.subjects(shop, candidate) == []
    body = {
        "epoch": epoch,
        "revision": 0,
        "action": "release",
        "url": "https://wrong.example.org/note",
    }
    with pytest.raises(ValueError, match="平台"):
        platform_trials.record(shop, draft["id"], body)
    receipt = platform_trials.record(shop, draft["id"], {**body, "url": url + "note", "account_id": "shop-a"})
    assert platform_trials.subjects(shop, candidate) == [draft["id"]]
    assert platform_trials.subjects(shop, {**candidate, "started": "different"}) == []
    sample = {
        "epoch": epoch,
        "revision": receipt["revision"],
        "action": "measure",
        "day": day,
        "name": "收藏",
        "unit": "次",
        "value": 3,
        "definition": "当日新增",
    }
    with pytest.raises(ValueError, match="发布账号"):
        platform_trials.record(shop, draft["id"], {**sample, "account_id": "shop-b"})
    sample["window_hours"] = "24"
    saved = platform_trials.record(shop, draft["id"], sample)
    with pytest.raises(ValueError, match="已变化"):
        platform_trials.record(shop, draft["id"], sample)
    (metric,) = shop.objects("metric")
    assert metric["window_hours"] == 24 and metric["account_id"] == "shop-a"
    assert metric["publication_key"] and platform_trials.subject_accounts(shop, candidate) == {draft["id"]: "shop-a"}
    assert (metric["content_id"], metric["platform"], metric["value"]) == (
        draft["id"],
        candidate["platform"],
        3,
    )
    updated = {**sample, "revision": saved["revision"]}
    with pytest.raises(ValueError, match="时长"):
        platform_trials.record(shop, draft["id"], updated)
    saved = platform_trials.record(shop, draft["id"], {**updated, "window_hours": "12"})
    assert [r["window_hours"] for r in saved["measurements"]] == [24, 12]
    timed = {**sample, "revision": saved["revision"], "surface": "web", "observed_at": day + "T01:00:00Z"}
    saved = platform_trials.record(shop, draft["id"], timed)
    with pytest.raises(ValueError, match="采样时刻"):
        platform_trials.record(shop, draft["id"], {**timed, "revision": saved["revision"],
                                                  "observed_at": day + "T09:00:00+08:00"})
    app = {**timed, "revision": saved["revision"], "surface": "app", "observed_at": day + "T09:10:00+08:00", "value": 5}
    from plugins.operations.planning.readings import Decision

    weekly = {"judgment": "收藏", "next_action": "跟踪", "reconsider_if": "变化",
              "metric_ids": [saved["measurements"][-1]["id"]]}
    metrics = operator_planning.inputs(shop, day)[2]
    operator_planning.apply(shop, day, [], [], {}, decision=Decision(metrics, [], {"weekly": weekly}))
    saved = platform_trials.record(shop, draft["id"], app)
    with shop.workspace.connection() as db:
        week, = operator_memory.records(db, shop.scope["business_id"], "weekly")
        assert week["superseded"] and week["evidence"][0]["value"] == 3
    assert saved["measurements"][-1]["observed_at"] == day + "T01:10:00Z"
    assert saved["measurements"][-1]["surface"] == "app"
    from plugins.operations import business_strategy
    with shop.connection() as db:
        signal = next(row for row in business_strategy.changes(db, day) if row["window_hours"] == 24)
        assert signal["value"] == 5 and signal["samples"] == [0, 1]
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 0


def test_edits_need_distinct_dates_and_operator_confirmation(shop):
    from plugins.operations.learning.preferences import learn_from_edits

    business = shop.scope["business_id"]
    day = local_day(shop.policy()[1])
    yesterday = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    for i in range(3):
        key = shop.put(
            "content", {"manual_revision": True, "title": "杯测", "day": day}
        )
        shop.put(
            "content_edit_history",
            {"content_id": key, "content": {"title": "门店咖啡杯测技巧"}},
            "edit-" + str(i),
        )
    with shop.connection() as db:
        db.execute(
            "UPDATE objects SET created=? WHERE kind='content_edit_history'",
            (day + "T03:00:00Z",),
        )
    learn_from_edits(shop, day)
    with shop.workspace.connection() as db:
        assert not operator_memory.records(db, business, "experience")
    with shop.connection() as db:
        db.execute(
            "UPDATE objects SET created=? WHERE id='edit-0'",
            (yesterday + "T03:00:00Z",),
        )
    learn_from_edits(shop, day)
    with shop.workspace.connection() as db:
        (preference,) = operator_memory.records(db, business, "experience")
    assert preference["status"] == "observing"
    assert not operator_memory.retrieve(shop, day, "标题")
    operator_memory.decide(
        shop,
        "experience",
        preference["id"],
        {
            "epoch": shop.scope["run_epoch"],
            "revision": preference["revision"],
            "action": "adopt",
        },
    )
    assert operator_memory.retrieve(shop, day, "新文章")[0]["id"] == preference["id"]


def test_notification_readiness_checks_the_selected_platform_and_its_own_identity(shop):
    from plugins.operations import login_status, readiness

    version,policy = shop.policy()
    policy.update(account_id="xhs-original", notification_platforms=["zhihu"])
    shop.configure(policy,version)
    shop.claim("sim",busy=True)
    assert readiness.conditions(shop,policy)["dm"]["reasons"] == ["登录并确认知乎账号"]
    login_status.observe(shop,{"worker":"sim","platform":"zhihu","state":"logged_in","account_id":"zh-user"})
    ready=readiness.conditions(shop,policy)
    assert ready["dm"]["ready"]
    assert "登录并确认小红书账号" in ready["publish"]["reasons"]
