"""Regression examples for evidence, ranking and cover assessment."""

import pytest

from plugins.operations import (
    business_strategy,
    cover_assessment,
    feedback,
    operator_memory,
)
from plugins.operations.learning.evidence import provenance
from plugins.operations.store import Store

DAY = "2026-12-13"


@pytest.mark.parametrize(
    "note,decision",
    [
        ("文字没有被裁切，留白可以稍微收紧", "accept"),
        ("标题完整，无版权风险，字号可以再大一点", "accept"),
        ("标题被裁切，留白可以稍微收紧", "block"),
        ("正文没有被裁切，但标题右侧缺字", "block"),
        ("无法确认没有侵权问题", "block"),
    ],
)
def test_qualification(note, decision):
    result = cover_assessment.assess(
        {
            "pass": True,
            "scores": dict.fromkeys(cover_assessment.DIMENSIONS, 94),
            "issues": [],
            "suggestions": [note],
        }
    )
    assert result["decision"] == decision


def metric(content, day, value):
    return dict(
        name="有效评论",
        day=day,
        definition="发布后24小时",
        window_hours=24,
        account_id="shop",
        unit="次",
        content_id=content,
        platform="xiaohongshu",
        value=value,
        source="运营人员导入",
    )


def test_feedback_origin_is_observation_not_title():
    store = Store()
    for idx, title in enumerate(["新手选豆指南", "门店新豆"]):
        key = store.put("content", dict(title=title))
        store.put("metric", metric(key, DAY, 10 - 5 * idx))
    feedback.review(store, DAY)
    with store.workspace.connection() as db:
        row = operator_memory.records(db, store.scope["business_id"], "experience")[0]
    assert provenance(row, DAY)["source_type"] == "本账号试验"
    assert all(item["day"] == DAY and item["unit"] == "次" for item in row["evidence"])


def test_repeated_readings_do_not_displace_history():
    store = Store()
    from plugins.operations.store import encoded

    with store.connection() as db:
        readings = [metric(str(i), "2026-12-03", 100) for i in range(2)]
        readings.extend(metric(str(i % 2 + 2), DAY, 50) for i in range(302))
        db.executemany(
            "INSERT INTO objects VALUES (?,'metric',?,?)",
            ((str(i), encoded(row), row["day"]) for i, row in enumerate(readings)),
        )
        (item,) = business_strategy.changes(db, DAY)
    assert item["samples"] == [2, 2]
    assert (item["previous"], item["value"]) == (100, 50)


def test_try_once_is_not_daily_or_human_authored(monkeypatch):
    from plugins.operations import try_writing, writing_drafts

    store = Store()
    before = store.policy()
    calls = []

    def respond(*args, **kwargs):
        calls.append(kwargs)
        return dict(title="选豆指南", body="先了解口味")

    monkeypatch.setattr(try_writing.model, "generate", respond)
    body = dict(topic="选豆", version=before[0], request_id="demo")
    result = try_writing.trial(store, body)
    assert try_writing.trial(store, body) == result
    assert len(calls) == 1 and calls[0]["manual"] and store.policy() == before
    with store.connection() as db:
        draft = writing_drafts.read(db, result["draft"])
        assert not draft["original"] and draft["origin"]["kind"] == "derived"
        assert not db.execute("SELECT 1 FROM actions").fetchone()
    assert not store.objects("content_release")


def test_cancel_late_response(monkeypatch):
    from plugins.operations import try_writing

    store = Store()

    def late(*args, **kwargs):
        try_writing.status(store, "stop", True)
        return dict(title="选豆指南", body="先了解口味")

    monkeypatch.setattr(try_writing.model, "generate", late)
    assert (
        try_writing.trial(
            store, dict(topic="选豆", version=store.policy()[0], request_id="stop")
        )["state"]
        == "cancelled"
    )
    assert not store.objects("writing_draft")


def test_storage_new_reference_prevents_cleanup():
    from plugins.operations import evidence_storage as es

    store = Store()
    with store.connection() as db:
        db.execute(
            "INSERT INTO objects VALUES ('shot','browser_evidence','{}','2020-01-01')"
        )
    scan = es.estimate(store)
    assert scan["screenshots"] == 1
    store.put("manual_conclusion", dict(image="shot"))
    with pytest.raises(ValueError, match="清理范围"):
        es.cleanup(store, token=scan["token"])
    assert store.objects("browser_evidence")


def test_goal_revision_and_expiry():
    from plugins.operations import operating_goals as g

    store = Store()
    body = dict(
        epoch=store.scope["run_epoch"],
        revision=0,
        week="回答选豆问题",
        voice="简短自然",
        colors="绿色",
    )
    row = g.revise(store, body)
    assert g.context(store, row["day"])["week"] == body["week"]
    future = g.context(store, "2099-01-01")
    assert "week" not in future and future["colors"] == "绿色"
    with pytest.raises(ValueError, match="更新"):
        g.revise(store, body)
    assert g.revise(store, {**body, "revision": 1, "colors": ""})["revision"] == 2
    assert "colors" not in g.context(store, row["day"])


def test_structured_findings_do_not_grant_authority():
    base = {
        "pass": True,
        "issues": [],
        "suggestions": [],
        "scores": dict.fromkeys(cover_assessment.DIMENSIONS, 96),
    }
    issue = dict(
        category="文字",
        present=True,
        severity="critical",
        location="右上角",
        evidence="价格被截断",
    )
    assert cover_assessment.assess({**base, "findings": [issue]})["blocked"]
    with pytest.raises(ValueError):
        cover_assessment.assess({**base, "findings": [{"present": True}]})


def test_portable_restore_inactive_with_no_external_authority(tmp_path):
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_designer import image

    store = Store()
    business = store.scope["business_id"]
    store.configure(
        {
            **store.policy()[1],
            "topic": "选豆",
            "modules": {**store.policy()[1]["modules"], "content": True},
            "enabled": True,
            "goal": "服务读者",
        },
        0,
    )
    photo = store.add_asset("选豆.png", image(), True)
    store.put(
        "content",
        dict(title="选豆指南", body="现场提问", asset_ids=[photo], ready=True),
    )
    store.put("content_release", dict(state="scheduled", revision=1))
    operator_memory.author(
        store,
        dict(category="长期偏好", statement="语气简短", epoch=store.scope["run_epoch"]),
    )
    path = tmp_path / "backup.zip"
    assert portable.export_business(store.workspace, business, path)["files"] == 1
    directory = Workspaces(tmp_path / "restored")
    assert portable.restore(directory, path)["paused"]
    recovered = directory.store(business, store.scope["id"])
    assert recovered.scope["paused"] and not recovered.policy()[1]["enabled"]
    assert not any(recovered.policy()[1]["allowed"].values())
    assert recovered.objects("content")[0]["title"] == "选豆指南"
    assert not recovered.objects("content_release")
    assert recovered.objects("restored_receipt")
    assert not recovered.objects("asset")[0]["authorized"]
    with directory.connection() as db:
        assert (
            operator_memory.records(db, business, "experience")[0]["statement"]
            == "语气简短"
        )
    with pytest.raises(ValueError, match="业务已存在"):
        portable.restore(directory, path)


def test_thread_notes_are_scoped_and_revocable():
    from plugins.operations import thread_notes, messages

    store = Store()
    with store.workspace.connection() as db:
        db.execute(
            "UPDATE accounts SET identity='shop' WHERE id=?", (store.scope["account"],)
        )
    messages.read_items(
        store,
        "reply",
        "shop",
        [dict(id="m1", text="周六呢", content="周六呢", thread_id="conversation")],
        auto=False,
        day=DAY,
    )
    key = messages.listing(store)["items"][0]["id"]
    note = dict(
        text="确认露台", enabled=True, revision=0, epoch=store.scope["run_epoch"]
    )
    thread_notes.edit(store, key, note)
    assert thread_notes.edit(store, key)["text"] == "确认露台"
    with pytest.raises(ValueError):
        thread_notes.edit(store, key, note)
    thread_notes.edit(store, key, dict(note, revision=1, text="", enabled=False))
    assert (
        not thread_notes.edit(store, key)["enabled"]
        and not thread_notes.edit(store, key)["text"]
    )
    with store.workspace.connection() as db:
        db.execute("UPDATE accounts SET identity='another'")
    with pytest.raises((ValueError, KeyError)):
        thread_notes.edit(store, key)


def test_editorial_series_distinguishes_repetition_and_new_angle():
    from plugins.operations.editorial import overlap

    old = "如果你喜欢烤坚果和黑巧克力的味道，就把这件事告诉店员"
    history = [{"title": "选豆指南", "body": old}]
    assert overlap(old + "。", history)[0]["title"] == "选豆指南"
    assert not overlap("如何储存咖啡豆，开封后用干净的密封罐分装，避免潮湿", history)


def test_synonyms_are_local_and_respect_revocation():
    from plugins.operations.policy import local_day

    store = Store()
    day = local_day(store.policy()[1])
    epoch = store.scope["run_epoch"]
    entry = operator_memory.author(
        store,
        dict(category="行业知识", statement="复访要看一段时间内的变化", epoch=epoch),
    )
    assert operator_memory.retrieve(store, day, "回访")[0]["id"] == entry["id"]
    operator_memory.decide(
        store, "experience", entry["id"], dict(epoch=epoch, revision=1, action="remove")
    )
    assert not operator_memory.retrieve(store, day, "回访")


def test_legacy_feedback_enriched_only_from_verified_topic_metric():
    from plugins.operations.learning.observations import backfill

    store = Store()
    a = store.put("metric", metric("one", DAY, 2))
    for ident in [a, "missing"]:
        operator_memory.remember(
            store,
            "内容实验",
            ident,
            [{"id": ident, "content_id": "one", "value": 2, "title": "选豆指南"}],
            platform="xiaohongshu",
        )
    backfill(store)
    backfill(store)
    with store.workspace.connection() as db:
        rows = operator_memory.records(db, store.scope["business_id"], "experience")
    assert {provenance(row, DAY)["source_type"] for row in rows} == {
        "本账号试验",
        "待核对指标",
    }
    assert all(r["revision"] == 2 and r["status"] == "observing" for r in rows)


def test_grid_only_counts_current_account_confirmed_photos():
    from plugins.operations import editorial
    from plugins.operations.store import encoded
    from tests.plugins.test_operations_designer import image

    store = Store()
    photo = store.add_asset("封面.png", image(), True)
    article = dict(title="怕酸怎么办", asset_ids=[photo])
    key = store.put("content", article)
    with store.connection() as db:
        db.execute("UPDATE directory.accounts SET identity='shop'")
        for i, (account, state) in enumerate(
            [("shop", "published"), ("another", "published"), ("shop", "unknown")]
        ):
            payload = encoded(dict(account_id=account, content=article))
            db.execute(
                "INSERT INTO actions VALUES (?,?,0,'publish',?,?,?,'{}',?)",
                (str(i), DAY, str(i), state, payload, DAY),
            )
    result = editorial.grid(store, key)
    assert (
        result["account"] == "shop"
        and len(result["recent"]) == 1
        and result["recent"][0]["similar"]
    )


def test_costs_separate_unknown_receipts_and_currencies():
    from plugins.operations.draft_costs import summary

    store = Store()
    key = store.put("content", {"run_id": "a", "title": "标题"})
    store.event(
        "usage",
        dict(
            run_id="a",
            budget_id="m1",
            tokens={"total_tokens": 13},
            cost=0.2,
            currency="CNY",
        ),
    )
    store.event(
        "cover_usage",
        dict(manuscript=key, budget_id="m2", lane="vision", cost=0.1, currency="USD"),
    )
    store.event("model_call", dict(run_id="a", budget_id="unfinished"))
    store.event("usage", dict(run_id="other", budget_id="m3", cost=100, currency="USD"))
    costs = summary(store, key)
    assert costs["totals"] == {"CNY": 0.2, "USD": 0.1}
    assert costs["groups"]["text"]["tokens"] == 13
    assert costs["groups"]["unknown"]["missing_price"] == 1


def test_account_and_week_boundaries():
    store = Store()
    for account, values in [("a", [0, 2]), ("b", [50, 40])]:
        for day, value in zip(["2026-12-06", "2026-12-07"], values, strict=True):
            store.put("metric", dict(metric(account, day, value), account_id=account))
    store.put(
        "metric", dict(metric("a", DAY, 500), account_id="a", visibility="private")
    )
    with store.connection() as db:
        assert {
            r["account_id"]: (r["previous"], r["value"])
            for r in business_strategy.changes(db, DAY)
        } == {"a": (0, 2), "b": (50, 40)}


def test_trial_uses_budget_and_stays_offline(monkeypatch):
    from types import SimpleNamespace
    from plugins.operations import try_writing, model_auth

    store = Store()
    calls = []

    def fake(store, lane, stamp, send, **kwargs):
        calls.append(lane)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"title":"咖啡店","body":"试写内容"}'
                    )
                )
            ],
            usage={"total_tokens": 120},
        )

    monkeypatch.setattr(model_auth, "request", fake)
    monkeypatch.setattr(model_auth, "route_key", lambda lane: "test")
    response = try_writing.trial(
        store, dict(request_id="shop", topic="家庭咖啡", version=store.policy()[0])
    )
    assert calls == ["text"] and response["state"] == "completed"
    with store.connection() as db:
        assert (
            db.execute("SELECT count(*) FROM directory.model_budget_usage").fetchone()[
                0
            ]
            == 1
        )
        assert not db.execute("SELECT 1 FROM commands").fetchone()
    assert not store.policy()[1]["enabled"]


def test_backup_validates_reference_media_and_rejects_broken_snapshot(tmp_path):
    from plugins.operations import portable, source_media
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_designer import image
    from zipfile import ZipFile

    store = Store()
    source_media.save_payload(store, image(), "image/png")
    result = portable.local_copy(store)
    assert portable.verify(result["location"])["files"] == 1
    with ZipFile(tmp_path / "invalid.zip", "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("manifest.sha256", "0" * 64)
    dest = Workspaces(tmp_path / "profile")
    before = dest.catalog()
    with pytest.raises(ValueError, match="校验"):
        portable.restore(dest, tmp_path / "invalid.zip")
    assert before == dest.catalog()


def test_low_space_blocks_paid_work_without_mutating_draft(monkeypatch):
    from plugins.operations import storage_inventory

    store = Store()
    store.put("content", {"title": "保留"})
    monkeypatch.setattr(storage_inventory, "available", lambda path: 1)
    with pytest.raises(ValueError, match="磁盘"):
        storage_inventory.ensure_capacity(store)
    assert store.objects("content")[0]["title"] == "保留"


def test_mixed_influence_retains_both_movements():
    direction = business_strategy.direction(
        [
            dict(dimension="触达", samples=[3, 3], previous=10, value=15),
            dict(dimension="持续关注", samples=[4, 5], previous=3, value=2),
        ]
    )
    assert "触达上升" in direction and "持续关注下降" in direction


def test_two_week_shop_cycle_does_not_cross_business(tmp_path):
    from datetime import date, timedelta
    from plugins.operations import operating_goals
    from plugins.operations.workspaces import Workspaces

    directory = Workspaces(tmp_path / "work")
    shop = directory.store()
    epoch = shop.scope["run_epoch"]
    operating_goals.revise(
        shop, dict(epoch=epoch, revision=0, week="选豆系列", voice="简短自然")
    )
    for i in range(14):
        day = (date.fromisoformat(DAY) - timedelta(days=13 - i)).isoformat()
        ident = shop.put(
            "content", {"title": "选豆指南" + str(i), "body": "解释风味词"}
        )
        for name, values in [
            ("有效评论", [10, 10]),
            ("阅读", [100, 300]),
            ("回访", [8, 4]),
        ]:
            shop.put(
                "metric",
                dict(metric(ident, day, values[i // 7]), name=name, account_id="shop"),
            )
    with shop.connection() as db:
        signals = business_strategy.changes(db, DAY)
        assert len(signals) == 3 and all(r["samples"] == [7, 7] for r in signals)
        assert "持续关注下降" in business_strategy.direction(signals)
    next_id = directory.create("烘焙店")
    other = directory.store(next_id["business_id"], next_id["topic_id"])
    assert not operating_goals.context(other, DAY)
    with other.connection() as db:
        assert not business_strategy.changes(db, DAY)
    with pytest.raises(ValueError):
        operating_goals.revise(shop, dict(epoch=epoch, revision=1, week="旧决定"))


def test_uncertain_cover_evidence_needs_review():
    base = {
        "pass": True,
        "issues": [],
        "suggestions": [],
        "scores": dict.fromkeys(cover_assessment.DIMENSIONS, 94),
    }
    report = dict(
        category="可读性",
        present=False,
        severity="critical",
        location="标题",
        evidence="标题被裁切",
    )
    with pytest.raises(ValueError, match="矛盾"):
        cover_assessment.assess({**base, "findings": [report]})
