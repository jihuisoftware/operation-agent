"""Ordinary manuscript edits count only while their net writing changes still apply."""
import json

import pytest

from plugins.operations import content_edits, content_release, writing_learning
from plugins.operations import writing_preferences as prefs
from plugins.operations.operator_memory import identity
from plugins.operations.store import Store
from plugins.operations.writing_drafts import DraftConflict

SITE = "zhihu"
SCENE = "经验分享"
ORIGINAL = "走进小店以前，我会先向店主说明来意，征得同意再记下访谈内容。"
SHORT = "先征得同意。"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    return Store()


def edit(store, key, body):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(db.execute("SELECT data FROM objects WHERE id=?", (key,)).fetchone()[0])
        value = dict(title=current["title"], body=body, asset_ids=current["asset_ids"], source_ids=current["source_ids"],
                     manual_revision=True, manual=True, writing_draft_id="author-" + key)
        content_edits.write(db, key, current, value)


def article(store, name, *, scene=SCENE, root=None, source=None, platform=SITE):
    policy = store.policy()[1]
    skill = dict(prefs.snapshot(store, policy, platform), scene=scene)
    work = dict(title=name, body=ORIGINAL, production_input=name, writing_skill=skill,
                asset_ids=[], source_ids=[source] if source else [])
    if root:
        work["revision_root_id"] = root
    key = store.put("content", work)
    edit(store, key, SHORT)
    return key


def catalog(store):
    return prefs.catalog(store, SITE)


def toggle(store, page, sample, enabled):
    return prefs.update(store, dict(platform=SITE, action="outcome", sample=sample["key"], included=enabled,
                                    stamp=page["stamp"], outcome_stamp=page["outcomes"]["stamp"]))


def test_undo_and_later_edits_recompute_the_net_change_without_double_learning(desk):
    keys = [article(desk, name) for name in ("走访甲", "走访乙", "走访丙")]
    before = catalog(desk)
    assert len(before["suggestions"]) == 1
    edit(desk, keys[0], ORIGINAL)
    after = catalog(desk)
    assert not after["suggestions"]
    assert {row["title"] for row in after["outcomes"]["items"]} == {"走访乙", "走访丙"}
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(platform=SITE, stamp=before["stamp"], action="accept",
                                suggestion=before["suggestions"][0]["id"]))
    edit(desk, keys[0], SHORT)
    restored = catalog(desk)
    idea, = restored["suggestions"]
    assert set(idea["sources"]) == {"走访甲", "走访乙", "走访丙"}
    assert len(restored["outcomes"]["items"]) == 3
    assert restored["revision"] == 0 and idea["id"] == before["suggestions"][0]["id"]


def test_one_vote_per_work_and_filter_by_scene_before_taking_eight(desk):
    page = catalog(desk)
    prefs.update(desk, dict(page, action="save", values={**page["values"], "scene": SCENE}))
    article(desk, "独立一")
    article(desk, "独立二")
    article(desk, "初版", root="same")
    article(desk, "同篇新稿", root="same")
    for index in range(32):
        article(desk, f"日常{index}", scene="日常记录")
    article(desk, "其他平台", platform="weibo")
    page = catalog(desk)
    idea, = page["suggestions"]
    assert set(idea["sources"]) == {"独立一", "独立二", "同篇新稿"}
    assert "最近 3 篇" in idea["evidence"]
    assert not prefs.catalog(desk, "weibo")["suggestions"]


def test_pause_resume_and_dislike_do_not_change_manuscripts_or_permissions(desk):
    keys = [article(desk, name) for name in ("走访甲", "走访乙", "走访丙")]
    originals = [content_release.manuscript(desk, key) for key in keys]
    policy = desk.policy()
    page = catalog(desk)
    sample = next(item for item in page["outcomes"]["items"] if item["title"] == "走访甲")
    paused = toggle(desk, page, sample, False)
    assert not paused["suggestions"]
    with pytest.raises(DraftConflict):
        toggle(desk, page, sample, False)
    resumed = toggle(desk, paused, sample, True)
    assert resumed["suggestions"] == page["suggestions"]
    article_row = next(row for row in resumed["articles"] if row["id"] == keys[0])
    rejected = prefs.update(desk, dict(platform=SITE, action="feedback", rating="dislike", article=keys[0],
                                        stamp=resumed["stamp"], text_key=article_row["text_key"]))
    assert not rejected["suggestions"]
    assert rejected["feedback"][keys[0]]["rating"] == "dislike"
    restored = prefs.update(desk, dict(platform=SITE, action="feedback", rating="remove", article=keys[0],
                                        stamp=rejected["stamp"], text_key=article_row["text_key"]))
    assert restored["suggestions"] == page["suggestions"]
    assert originals == [content_release.manuscript(desk, key) for key in keys]
    assert desk.policy() == policy
    assert not desk.objects("content_release")


def test_reference_removal_invalidates_the_recommendation_and_does_not_send_titles(desk, monkeypatch):
    source = desk.put("source", {"title": "访谈原始记录", "text": "纸质笔记。"})
    for index in range(3):
        article(desk, f"未公开手记{index}", source=source)
    page = catalog(desk)

    def change(_store, _policy, _day, _instruction, data, **_):
        assert len(data["改稿统计"]) == 3 and not data.get("创作采用")
        raw = json.dumps(data, ensure_ascii=False)
        assert "未公开手记" not in raw and ORIGINAL not in raw and SHORT not in raw
        with desk.connection() as db:
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
        return {"values": page["values"], "reason": "过期的建议"}

    monkeypatch.setattr(writing_learning.model, "generate", change)
    with pytest.raises(DraftConflict):
        writing_learning.generate(desk, dict(page, mode="suggest"))
    assert not catalog(desk)["suggestions"]


def test_legacy_ignore_and_manually_accepted_then_restored_preferences_do_not_prompt_again(desk):
    for name in ("记录一", "记录二", "记录三"):
        article(desk, name)
    page = catalog(desk)
    idea, = page["suggestions"]
    accepted = prefs.update(desk, {**page, "action": "accept", "suggestion": idea["id"]})
    assert accepted["values"]["length"] == "简短几句"
    reverted = prefs.update(desk, {**accepted, "action": "restore", "revision": 0})
    assert reverted["values"] == page["values"] and not reverted["suggestions"]
    with desk.connection() as db:
        keys = [row[0] for row in db.execute(
            "SELECT id FROM objects WHERE kind='content_edit_history' ORDER BY created DESC,rowid DESC")]
        _, policy = desk.policy()
        current = prefs.read(desk, db, policy, SITE)
        current["ignored"] = [identity(keys, idea["changes"])]
        prefs.persist(db, current)
    assert not catalog(desk)["suggestions"]


def test_a_recommendation_without_evidence_cannot_adopt_new_edits_silently(desk):
    start = catalog(desk)
    assert not start.get("outcomes")
    article(desk, "新稿")
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(start, action="save", values={**start["values"], "length": "详细展开"},
                                recommended=True, outcome_stamp=None))
    assert catalog(desk)["values"] == start["values"]


def test_reauthorizing_an_original_does_not_revalidate_a_pending_decision(desk):
    from plugins.operations.workspace_resources import withdraw_asset
    from tests.plugins.test_operations_portable_assets import photo

    raw = photo("green")
    image = desk.add_asset("访谈.png", raw, True)
    skill = prefs.snapshot(desk, desk.policy()[1], SITE)
    key = desk.put("content", dict(title="手记", body=ORIGINAL, production_input="image", writing_skill=skill,
                                   asset_ids=[image], source_ids=[]))
    edit(desk, key, SHORT)
    before = catalog(desk)
    sample, = before["outcomes"]["items"]
    withdraw_asset(desk, image)
    assert not catalog(desk).get("outcomes")
    desk.add_asset("访谈.png", raw, True)
    after = catalog(desk)
    assert after["outcomes"]["items"] == [sample]
    with pytest.raises(DraftConflict):
        toggle(desk, before, sample, False)
    assert not toggle(desk, after, sample, False)["outcomes"]["items"][0]["included"]


def test_a_no_text_edit_does_not_lose_the_baseline_or_teach_a_style(desk):
    skill = prefs.snapshot(desk, desk.policy()[1], SITE)
    key = desk.put("content", dict(title="原稿", body=ORIGINAL, production_input="first", writing_skill=skill,
                                   asset_ids=[], source_ids=[]))
    edit(desk, key, ORIGINAL)
    assert not catalog(desk).get("outcomes")
    edit(desk, key, SHORT)
    row, = catalog(desk)["outcomes"]["items"]
    assert row["parts"] == ["正文"] and row["before"] == len(ORIGINAL) and row["after"] == len(SHORT)
    assert not {"history_id", "signal", "edition", "body"}.intersection(row)
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (key,))
    assert not catalog(desk).get("outcomes")
