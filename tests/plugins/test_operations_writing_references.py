"""A style selection is not standing permission to keep using an unavailable manuscript."""
import json

import pytest

from plugins.operations import writing_learning, writing_preferences as prefs
from plugins.operations.training import book, coach
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.test_operations_portable_assets import photo, workspace
from tests.plugins.test_operations_training_evidence import SITE, act, inputs


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return workspace(tmp_path / "local", monkeypatch).store()


def put(store, **fields):
    return store.put("content", {"title": "访谈手记", "body": "门边的石凳上有两片叶子。",
                                 "platform": SITE, **fields})


def mark(store, key, **fields):
    page = prefs.catalog(store, SITE)
    row = next(row for row in page["articles"] if row["id"] == key)
    return prefs.update(store, dict(platform=SITE, article=key, text_key=row["text_key"],
                                    content_revision=row["revision"], stamp=page["stamp"], **fields))


def choose(store, key):
    mark(store, key, action="feedback", rating="reference")
    return mark(store, key, action="score", score=5, tags=["specific"], note="保留细节")


def writing(store):
    skill, _, scores = prefs.writing_inputs(store, store.policy()[1], SITE, "如何走访")
    context = inputs(store)
    assert context["writing_skill"].get("examples", []) == skill.get("examples", [])
    assert context["article_scores"] == scores
    return skill.get("examples", []), scores


def test_old_unscoped_work_stays_on_its_own_platform_even_after_other_platform_fills_the_list(desk):
    key = put(desk)
    foreign = put(desk, platform="weibo", title="其他平台")
    page = prefs.catalog(desk, SITE)
    assert [row["id"] for row in page["articles"]] == [key]
    other = prefs.catalog(desk, "weibo")["articles"][0]
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(platform=SITE, stamp=page["stamp"], action="feedback", rating="reference",
                                article=foreign, text_key=other["text_key"]))
    for index in range(150):
        put(desk, title=f"别处{index}", platform="weibo")
    assert [row["id"] for row in prefs.catalog(desk, SITE)["articles"]] == [key]
    assert [row["id"] for row in book.catalog(desk, SITE)["works"]] == [key]


def test_withdrawn_source_pauses_reference_and_rating_but_the_author_can_remove_both(desk):
    source = desk.put("source", {"title": "现场记录", "text": "先记下物件的位置。"})
    key = put(desk, source_ids=[source])
    selected = choose(desk, key)
    assert all(writing(desk))
    assert book.catalog(desk, SITE)["library"][0]["id"] == key
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
    assert writing(desk) == ([], [])
    assert not book.catalog(desk, SITE)["library"]
    page = prefs.catalog(desk, SITE)
    assert page["articles"][0]["unavailable"] and page["score_summary"]["count"] == 0
    assert page["scores"] == selected["scores"] and page["feedback"] == selected["feedback"]
    with pytest.raises(DraftConflict):
        mark(desk, key, action="feedback", rating="like")
    with pytest.raises(DraftConflict):
        mark(desk, key, action="score", score=3)
    mark(desk, key, action="feedback", rating="remove")
    mark(desk, key, action="score", score=None)
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='source' WHERE id=?", (source,))
    assert writing(desk) == ([], [])
    page = prefs.catalog(desk, SITE)
    assert not page["feedback"] and not page["scores"] and not desk.objects("content_release")


def test_a_new_source_edition_does_not_silently_replace_the_basis_of_an_imported_work(desk):
    from plugins.operations.publication_sources import document

    source = desk.put("source", {"title": "口述记录", "text": "木椅放在门外。"})
    with desk.connection() as db:
        _, edition = document(db, desk.policy()[1], source)
    key = put(desk, source_ids=[source], organization_ids=[edition])
    page = choose(desk, key)
    assert all(writing(desk))
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text','木椅放在门内。') WHERE id=?", (source,))
    assert writing(desk) == ([], [])
    with pytest.raises(ValueError, match="来源依据"):
        act(desk, "import", article=key, content_revision=page["articles"][0]["revision"])


def test_training_library_unmark_preserves_feedback_on_an_unrelated_work(desk):
    first = put(desk)
    other = put(desk, title="第二篇")
    choose(desk, first)
    mark(desk, other, action="feedback", rating="like")
    example, = book.catalog(desk, SITE)["library"]
    act(desk, "library_remove_work", example_id=first, revision=example["revision"])
    page = prefs.catalog(desk, SITE)
    assert set(page["feedback"]) == {other} and page["scores"][first]["score"] == 5
    refs, scores = writing(desk)
    assert not refs and len(scores) == 1


def test_in_flight_recommendation_and_save_recheck_current_image_consent(desk, monkeypatch):
    from plugins.operations.workspace_resources import withdraw_asset

    raw = photo("green")
    image = desk.add_asset("手记.png", raw, True)
    key = put(desk, asset_ids=[image])
    page = choose(desk, key)
    original = desk.policy()

    def withdraw(_store, _policy, _day, _instruction, data, **_):
        assert data["文章评分"] and data["写法反馈"]
        assert "石凳" not in json.dumps(data, ensure_ascii=False)
        withdraw_asset(desk, image)
        return {"values": dict(page["values"], length="详细展开"), "reason": "旧建议"}

    monkeypatch.setattr(writing_learning.model, "generate", withdraw)
    with pytest.raises(DraftConflict):
        writing_learning.generate(desk, dict(page, mode="suggest"))
    assert writing(desk) == ([], [])
    desk.add_asset("手记.png", raw, True)
    assert all(writing(desk))
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(page, action="save", recommended=True, values=dict(page["values"], length="详细展开")))
    assert desk.policy() == original and prefs.catalog(desk, SITE)["values"] == page["values"]


def test_shared_image_withdrawn_in_another_topic_also_invalidates_an_imported_exercise(desk):
    from plugins.operations.workspace_resources import withdraw_asset

    image = desk.add_asset("现场.png", photo("blue"), True)
    key = put(desk, asset_ids=[image])
    choose(desk, key)
    entry, = book.catalog(desk, SITE)["works"]
    page = act(desk, "import", article=key, content_revision=entry["revision"])
    version, policy = desk.policy()
    with desk.connection() as db:
        data, current, _, _ = book.load(desk, db, SITE, version, policy)
        item, row = book.locate(data, page["selected"])
        coach.correction(row, item, dict(score=4, note="用细节开头", range="当前平台", explicit=True))
        coach.learn(data, row, {"summary": "选择开头", "signals": []})
        book.save(db, data, current)
    assert inputs(desk)["训练记忆"]
    business = desk.scope["business_id"]
    peer = desk.workspace.create("第二主题", business=business)["topic_id"]
    withdraw_asset(desk.workspace.store(business, peer), image)
    assert writing(desk) == ([], [])
    assert not inputs(desk)["训练记忆"]
    assert book.catalog(desk, SITE)["unavailable_reviews"] == [page["selected"]]
    with pytest.raises(DraftConflict):
        act(desk, "import", article=key, content_revision=entry["revision"])


@pytest.mark.parametrize("change", [{"visibility": "private"}, {"revoked": True}, {"editorial_hold": True}])
def test_hidden_work_no_longer_contributes_even_when_its_text_has_not_changed(desk, change):
    key = put(desk)
    choose(desk, key)
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_patch(data,?) WHERE id=?", (json.dumps(change), key))
    assert writing(desk) == ([], [])
    assert not prefs.catalog(desk, SITE)["articles"]
    page = book.catalog(desk, SITE)
    assert not page["works"] and not page["library"]
