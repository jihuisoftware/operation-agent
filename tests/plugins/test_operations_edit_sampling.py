"""Field-specific edit sampling shouldn't amplify copies or drown out another field."""
import json

import pytest

from plugins.operations import writing_learning, writing_outcomes
from plugins.operations import writing_preferences as prefs
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_edit_focus as focus
from tests.plugins import test_operations_writing_edits as ordinary

initial_desk = focus.initial_desk
desk = focus.desk


def inputs(store):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        current, _, _, articles = prefs.editor(store, db, ordinary.SITE, version, policy)
        report = writing_outcomes.collect(store, db, current, policy, ordinary.SITE)
    return writing_learning.context(current, articles, report)["改稿统计"]


def test_copies_of_one_edit_do_not_invent_a_preference(desk):
    for _ in range(4):
        focus.record(desk, "同一稿")
    page = ordinary.catalog(desk)
    assert not page["suggestions"]
    assert len(inputs(desk)) == 1
    items = page["outcomes"]["items"]
    assert len(items) == 4 and len({item["key"] for item in items}) == 4
    assert items[0]["sampling"] == {"title": "counted", "body": "counted"}
    assert all(item["sampling"] == {"title": "duplicate", "body": "duplicate"} for item in items[1:])
    assert not any("copy_id" in item or "vote_key" in item or "history_id" in item for item in items)


def test_each_part_gets_eight_eligible_edits_even_when_the_other_part_is_more_recent(desk):
    for i in range(9):
        ordinary.article(desk, f"正文{i}")
    for i in range(9):
        focus.record(desk, f"标题{i}", ordinary.ORIGINAL)
    page = ordinary.catalog(desk)
    ideas = focus.ideas(page)
    assert set(ideas) == {"length", "headline"}
    assert set(ideas["length"]["sources"]) == {f"正文{i}" for i in range(1, 9)}
    assert set(ideas["headline"]["sources"]) == {f"标题{i}？" for i in range(1, 9)}
    rows = inputs(desk)
    assert len(rows) == 16 and sum("before" in row for row in rows) == 8
    assert sum("question_title_added" in row for row in rows) == 8
    excluded = {item["title"]: item["sampling"] for item in page["outcomes"]["items"]}
    assert excluded["正文0"] == {"body": "older"} and excluded["标题0？"] == {"title": "older"}


def test_one_work_in_two_windows_only_sends_the_selected_parts(desk):
    focus.record(desk, "较早的两处修改")
    for i in range(8):
        focus.record(desk, f"后来的标题{i}", ordinary.ORIGINAL)
    rows = inputs(desk)
    assert len(rows) == 9 and "before" in rows[-1] and "question_title_added" not in rows[-1]
    item = ordinary.catalog(desk)["outcomes"]["items"][-1]
    assert item["sampling"] == {"body": "counted", "title": "older"}


def test_partial_copy_choices_are_independent_without_exposing_unsampled_text(desk):
    for _ in range(2):
        focus.record(desk, "访谈甲")
    page = ordinary.catalog(desk)
    recent, old = page["outcomes"]["items"]
    page = focus.choose(desk, page, recent["key"], "title")
    page = focus.choose(desk, page, old["key"], "body")
    combined, = inputs(desk)
    assert combined["question_title_added"] and combined["after"] == len(ordinary.SHORT)
    assert "访谈甲" not in str(combined) and ordinary.SHORT not in str(combined)
    paused = focus.choose(desk, page, old["key"], "none")
    assert inputs(desk) == [dict(scene=ordinary.SCENE, question_title_added=True)]
    with pytest.raises(DraftConflict):
        focus.choose(desk, page, recent["key"], "none")
    focus.choose(desk, paused, recent["key"], "none")
    assert not inputs(desk)


def test_copy_cannot_revive_a_dismissed_idea_or_hide_distinct_counterexamples(desk):
    for title in ("甲", "乙", "丙"):
        focus.record(desk, title)
    page = ordinary.catalog(desk)
    headline = focus.ideas(page)["headline"]
    prefs.update(desk, dict(platform=ordinary.SITE, action="ignore", stamp=page["stamp"],
                            suggestion=headline["id"], outcome_stamp=page["outcomes"]["stamp"]))
    for _ in range(8):
        focus.record(desk, "甲")
    visible = ordinary.catalog(desk)
    assert set(focus.ideas(visible)) == {"length"}
    assert len(inputs(desk)) == 3
    assert len(focus.ideas(visible)["length"]["sources"]) == 3
    for title in ("保留细节一", "保留细节二"):
        focus.record(desk, title, ordinary.ORIGINAL + "再确认一遍。")
    assert "length" not in focus.ideas(ordinary.catalog(desk))


def test_separate_originals_endings_and_scenes_stay_independent(desk):
    for title, scene in (("甲", ordinary.SCENE), ("乙", ordinary.SCENE), ("甲", "日常记录")):
        ordinary.article(desk, title, scene=scene)
    key = ordinary.article(desk, "甲")
    ordinary.edit(desk, key, "先介绍来意。")
    samples = inputs(desk)
    assert len(samples) == 4
    assert "先介绍来意" not in json.dumps(samples, ensure_ascii=False)


def test_reinstating_an_independent_body_edit_beyond_the_old_shared_window_can_change_the_advice(desk):
    ordinary.article(desk, "更早的独立改动")
    page = ordinary.catalog(desk)
    paused = ordinary.toggle(desk, page, page["outcomes"]["items"][0], False)
    assert not inputs(desk)
    for i in range(3):
        ordinary.article(desk, f"正文{i}")
    for i in range(5):
        focus.record(desk, f"标题{i}", ordinary.ORIGINAL)
    current = ordinary.catalog(desk)
    dismissed = focus.ideas(current)["length"]
    hidden = prefs.update(desk, dict(platform=ordinary.SITE, action="ignore", stamp=current["stamp"],
                                      suggestion=dismissed["id"], outcome_stamp=current["outcomes"]["stamp"]))
    original = paused["outcomes"]["items"][0]
    restored = ordinary.toggle(desk, hidden, original, True)
    updated = focus.ideas(restored)["length"]
    assert updated["id"] != dismissed["id"] and "最近 4 篇" in updated["evidence"]


def test_pending_scene_projection_merges_exact_copies_and_never_sends_grouping_data(desk, monkeypatch):
    from tests.plugins import test_operations_preference_adoption as adoption

    for i in range(3):
        ordinary.article(desk, "走访记录", scene=adoption.NEXT)
        ordinary.article(desk, f"采访{i}")
    page = ordinary.catalog(desk)
    proposal, calls = adoption.suggest(desk, monkeypatch, page, adoption.NEXT)
    assert proposal["basis"]["改稿统计"] == 1
    item, = calls[0]["改稿统计"]
    assert item["scene"] == adoption.NEXT and item["after"] == len(ordinary.SHORT)
    assert not {"copy_id", "vote_key", "position", "history_id", "sampling", "key"}.intersection(item)
    assert "走访记录" not in str(calls) and ordinary.ORIGINAL not in str(calls)


def test_a_part_can_move_to_another_copy_but_only_with_its_own_permission(desk):
    for title in ("甲", "乙", "丙", "甲"):
        focus.record(desk, title)
    page = ordinary.catalog(desk)
    latest, earliest = [item for item in page["outcomes"]["items"] if item["title"] == "甲？"]
    title_only = focus.choose(desk, page, latest["key"], "title")
    for field, idea in focus.ideas(page).items():
        current = focus.ideas(title_only)[field]
        assert current["id"] == idea["id"] and set(current["sources"]) == set(idea["sources"])
    hidden = focus.choose(desk, title_only, earliest["key"], "none")
    assert set(focus.ideas(hidden)) == {"headline"}
    assert len(inputs(desk)) == 3 and sum("before" in item for item in inputs(desk)) == 2
