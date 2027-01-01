"""Offline training evidence must follow the operator's controls and its source editions."""
import uuid

import pytest

from plugins.operations import writing_learning, writing_preferences as prefs
from plugins.operations.store import Store
from plugins.operations.training import application, book, coach, materials, memory, service
from plugins.operations.writing_drafts import DraftConflict

SITE = "zhihu"
SCENE = "经验分享"
MANUAL = "先交代适用的场合"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    store = Store()
    act(store, "rule", decision="add", scene=SCENE, text=MANUAL)
    return store


def command(store, action, **params):
    page = book.catalog(store, SITE)
    return dict(action=action, platform=SITE, scope=page["scope"], stamp=page["stamp"],
                request_id=uuid.uuid4().hex, **params)


def act(store, action, **params):
    return service.mutate(store, command(store, action, **params))


def reviewed(store, name, *, source=None, signal="精简", explicit=False):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data, current, _, _ = book.load(store, db, SITE, version, policy)
        links = materials.link(db, policy, [source] if source else [])
        item = book.create(data, name, SCENE, links)
        row = book.append(item, name, "街角的木门很窄。", "AI")
        coach.correction(row, item, dict(score=4, note="只保留必要的动作", range="当前场景", explicit=explicit))
        coach.learn(data, row, {"summary": "观察写法", "signals": [signal]})
        book.save(db, data, current)
        return row["id"]


def inputs(store, mode="自由试写"):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        data, current, _, _ = book.load(store, db, SITE, version, policy)
        _, context = coach.inputs(db, store, data, current, {
            "platform": SITE, "action": "generate", "scene": SCENE, "mode": mode, "seed": "如何走访小店",
        }, policy)
        return context


def exercise(store, mode="自由试写"):
    return [row["写法"] for row in inputs(store, mode)["训练记忆"]]


def trial(store):
    skill = prefs.snapshot(store, store.policy()[1], SITE, text="如何走访小店")
    return [row["写法"] for row in skill.get("training_rules", [])]


def test_pause_removes_existing_candidates_from_new_exercises_but_keeps_explicit_rules(desk):
    reviewed(desk, "记录一")
    assert memory.RULES["精简"] in exercise(desk)
    assert exercise(desk, "独立考试") == [MANUAL]
    page = act(desk, "rule", decision="pause", paused=True)
    assert page["paused"] and exercise(desk) == [MANUAL]
    assert trial(desk) == [MANUAL]
    act(desk, "rule", decision="pause", paused=False)
    assert memory.RULES["精简"] in exercise(desk)


def test_changed_source_cannot_lend_a_stale_vote_or_linked_instruction(desk):
    source = desk.put("source", {"title": "原始走访", "text": "店主每周休息一天。"})
    reviewed(desk, "记录一")
    reviewed(desk, "记录二")
    linked = reviewed(desk, "记录三", source=source, explicit=True)
    assert memory.RULES["精简"] in trial(desk)
    assert "只保留必要的动作" in trial(desk)
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
    assert trial(desk) == [MANUAL]
    assert "只保留必要的动作" not in exercise(desk)
    page = book.catalog(desk, SITE)
    rule, = (row for row in page["rules"] if row.get("code") == "精简")
    assert (rule["count"], rule["state"]) == (2, "候选")
    assert page["unavailable_reviews"] == [linked]
    titles = inputs(desk, "独立考试")["已用题目，仅用于避开重复"]
    assert set(titles) == {"记录一", "记录二"}
    with desk.connection() as db:
        _, policy = desk.policy()
        current = prefs.read(desk, db, policy, SITE)
        plan = application.prepare(db, current, policy, SITE)[SCENE]
        assert plan["training_candidates"][0]["支持篇数"] == 2
        db.execute("UPDATE objects SET kind='source' WHERE id=?", (source,))
    assert memory.RULES["精简"] in trial(desk)
    assert not prefs.snapshot(desk, desk.policy()[1], "weibo", text="如何走访小店").get("training_rules")
    act(desk, "withdraw", version_id=linked)
    assert trial(desk) == [MANUAL]


def test_an_indirect_source_withdrawal_during_generation_does_not_commit_a_new_version(desk, monkeypatch):
    source = desk.put("source", {"title": "访谈", "text": "经营时间记录。"})
    reviewed(desk, "记录一", source=source)
    before = book.catalog(desk, SITE)

    def change(_store, _policy, context):
        assert memory.RULES["精简"] in [row["写法"] for row in context["训练记忆"]]
        with desk.connection() as db:
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
        return {"versions": [{"title": "迟到的标题", "body": "迟到的结果。"}]}

    monkeypatch.setattr(coach, "run", change)
    with pytest.raises(DraftConflict):
        act(desk, "generate", seed="如何记录", scene=SCENE)
    assert book.catalog(desk, SITE)["sessions"] == before["sessions"]
    assert not desk.objects("content")
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_rule_cannot_be_confirmed_after_the_supporting_manuscript_changes(desk):
    article = desk.put("content", {"title": "走访经验", "body": "店主写了新的价签。",
                                   "platform": SITE, "source_ids": [], "asset_ids": []})
    page = book.catalog(desk, SITE)
    entry, = page["works"]
    page = act(desk, "import", article=article, content_revision=entry["revision"])
    version, policy = desk.policy()
    with desk.connection() as db:
        data, current, _, _ = book.load(desk, db, SITE, version, policy)
        item, row = book.locate(data, page["selected"])
        coach.correction(row, item, dict(score=4, note="更短一些"))
        coach.learn(data, row, {"summary": "精简", "signals": ["精简"]})
        book.save(db, data, current)
    rule, = [row for row in book.catalog(desk, SITE)["rules"] if row.get("code")]
    pending = command(desk, "rule", decision="on", rule=rule["id"])
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.body','已换新稿') WHERE id=?", (article,))
    with pytest.raises(DraftConflict):
        service.mutate(desk, pending)
    assert exercise(desk) == [MANUAL]
    assert book.catalog(desk, SITE)["unavailable_reviews"] == [page["selected"]]


def test_a_change_outside_the_used_guidance_does_not_cancel_or_duplicate_a_trial(desk, monkeypatch):
    source = desk.put("source", {"title": "另一个练习的资料", "text": "店员的笔记。"})
    reviewed(desk, "另一个练习", source=source)
    act(desk, "rule", decision="pause", paused=True)
    calls = []

    def change(_store, _policy, context):
        calls.append(context["训练记忆"])
        with desk.connection() as db:
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
        return {"versions": [{"title": "走访准备", "body": "先确认地址。"}]}

    monkeypatch.setattr(coach, "run", change)
    request = command(desk, "generate", seed="如何走访", scene=SCENE)
    result = service.mutate(desk, request)
    replay = service.mutate(desk, request)
    assert result["selected"] and result["selected"] == replay["selected"]
    assert len(replay["sessions"]) == 2 and len(calls) == 1
    assert [row["写法"] for row in calls[0]] == [MANUAL]


def test_preferences_preview_drops_an_answer_if_a_rule_loses_its_basis(desk, monkeypatch):
    source = desk.put("source", {"title": "原始记录", "text": "窗台有一盆花。"})
    reviewed(desk, "走访笔记", source=source, explicit=True)
    page = prefs.catalog(desk, SITE)

    def change(_store, _policy, _day, _instruction, data, **_):
        rules = data["writing_skill"]["training_rules"]
        assert "只保留必要的动作" in [rule["写法"] for rule in rules]
        with desk.connection() as db:
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
        return {"title": "临时试写", "body": "这份结果不应被采用。"}

    monkeypatch.setattr(writing_learning.model, "generate", change)
    with pytest.raises(DraftConflict, match="依据已变化"):
        writing_learning.generate(desk, dict(page, mode="preview", seed="如何走访"))
    assert prefs.catalog(desk, SITE)["values"] == page["values"]
    assert not desk.objects("content")


def test_matching_manual_and_suggested_rules_are_used_once_without_erasing_their_sources(desk):
    key = reviewed(desk, "练习一")
    reviewed(desk, "练习一")
    page = act(desk, "rule", decision="add", scene=SCENE, text=memory.RULES["精简"])
    suggestion, = [row for row in page["rules"] if row.get("code")]
    assert suggestion["count"] == 1
    assert exercise(desk).count(memory.RULES["精简"]) == 1
    with desk.connection() as db:
        _, policy = desk.policy()
        current = prefs.read(desk, db, policy, SITE)
        plan = application.prepare(db, current, policy, SITE)[SCENE]
        assert not plan.get("training_candidates")
    act(desk, "withdraw", version_id=key)
    assert trial(desk).count(memory.RULES["精简"]) == 1


def test_a_rule_that_still_exists_cannot_be_confirmed_using_a_lost_vote(desk):
    key = desk.put("source", {"title": "提纲", "text": "分段写出访谈问题。"})
    reviewed(desk, "记录一")
    reviewed(desk, "记录二", source=key)
    rule, = [row for row in book.catalog(desk, SITE)["rules"] if row.get("code")]
    pending = command(desk, "rule", decision="on", rule=rule["id"], basis=rule["basis"])
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (key,))
    with pytest.raises(DraftConflict):
        service.mutate(desk, pending)
    refreshed, = [row for row in book.catalog(desk, SITE)["rules"] if row.get("code")]
    assert refreshed["count"] == 1 and refreshed["state"] == "候选"
    result = act(desk, "rule", decision="on", rule=refreshed["id"], basis=refreshed["basis"])
    assert any(row["state"] == "已确认" for row in result["rules"])
    assert memory.RULES["精简"] in trial(desk)
    act(desk, "rule", decision="undo")
    assert trial(desk) == [MANUAL]
