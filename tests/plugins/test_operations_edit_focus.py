"""Allow authors to keep headline edits without teaching body corrections, and vice versa."""
import json

import pytest

from plugins.operations import content_edits, content_release, writing_learning, writing_outcomes
from plugins.operations import writing_preferences as prefs
from plugins.operations.operator_memory import identity
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_writing_edits as ordinary

initial_desk = ordinary.desk
SITE = ordinary.SITE


@pytest.fixture
def desk(initial_desk):
    page = ordinary.catalog(initial_desk)
    prefs.update(initial_desk, dict(page, action="save", values={**page["values"], "headline": "点明主题"}))
    return initial_desk


def change(store, key, title, text):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(db.execute("SELECT data FROM objects WHERE id=?", (key,)).fetchone()[0])
        content_edits.write(db, key, current, dict(title=title, body=text, asset_ids=[], source_ids=[],
                            manual_revision=True, manual=True, writing_draft_id="draft-" + key))


def record(store, name, text=ordinary.SHORT):
    key = ordinary.article(store, name)
    change(store, key, name + "？", text)
    return key


def choose(store, page, sample, focus, **extra):
    body = dict(action="edit_focus", sample=sample, focus=focus, platform=SITE, stamp=page["stamp"],
                outcome_stamp=page["outcomes"]["stamp"])
    return prefs.update(store, {**body, **extra})


def ideas(page):
    return {next(iter(row["changes"])): row for row in page["suggestions"]}


def test_title_and_body_use_only_their_own_changed_works_as_denominators(desk):
    for i in range(3):
        record(desk, f"改标题{i}", ordinary.ORIGINAL)
        ordinary.article(desk, f"改正文{i}")
    page = ordinary.catalog(desk)
    result = ideas(page)
    assert set(result) == {"headline", "length"}
    assert set(result["headline"]["sources"]) == {f"改标题{i}？" for i in range(3)}
    assert set(result["length"]["sources"]) == {f"改正文{i}" for i in range(3)}
    assert all("最近 3 篇" in row["evidence"] for row in result.values())


def test_partial_withdrawal_recomputes_suggestions_and_filters_model_inputs(desk):
    keys = [record(desk, f"访谈{i}") for i in range(3)]
    original = [content_release.manuscript(desk, key) for key in keys]
    version = desk.policy()
    page = ordinary.catalog(desk)
    assert set(ideas(page)) == {"headline", "length"}
    row = page["outcomes"]["items"][0]
    key = row["key"]
    title = choose(desk, page, key, "title")
    assert set(ideas(title)) == {"headline"}
    assert ideas(title)["headline"]["id"] == ideas(page)["headline"]["id"]
    assert title["outcomes"]["items"][0]["focus"] == "title"
    assert title["outcomes"]["items"][0]["changes"] == ["标题改为问句"]
    assert title["outcomes"]["items"][0]["included"]
    with pytest.raises(DraftConflict):
        choose(desk, page, key, "all")
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(title, action="accept", suggestion=ideas(page)["length"]["id"]))

    def evidence():
        with desk.connection() as db:
            current, _, _, rows = prefs.editor(desk, db, SITE, *version)
            report = writing_outcomes.collect(desk, db, current, version[1], SITE)
        return writing_learning.context(desk, version[1], "2027-01-02", SITE, current, rows, report)["改稿统计"]

    assert evidence()[0] == dict(scene=ordinary.SCENE, question_title_added=True)
    body = choose(desk, title, key, "body")
    assert "标题改为问句" not in body["outcomes"]["items"][0]["changes"]
    assert set(ideas(body)) == {"length"}
    assert "question_title_added" not in evidence()[0] and evidence()[0]["after"] == len(ordinary.SHORT)
    full = choose(desk, body, key, "all")
    assert full["suggestions"] == page["suggestions"]
    assert "访谈" not in str(evidence()) and ordinary.SHORT not in str(evidence())
    assert full["revision"] == page["revision"] and desk.policy() == version
    assert original == [content_release.manuscript(desk, key) for key in keys]
    assert not desk.objects("content_release")


def test_undo_does_not_reactivate_the_other_field_or_allow_stale_scope_changes(desk):
    key = record(desk, "店内采访")
    page = ordinary.catalog(desk)
    sample = page["outcomes"]["items"][0]["key"]
    for invalid in ("", "assets", 1, None):
        with pytest.raises(ValueError):
            choose(desk, page, sample, invalid)
    with pytest.raises(DraftConflict):
        choose(desk, page, sample, "title", platform="weibo")
    with pytest.raises(DraftConflict):
        choose(desk, page, sample, "title", outcome_stamp=None)
    title = choose(desk, page, sample, "title")
    change(desk, key, "店内采访", ordinary.SHORT)
    hidden = ordinary.catalog(desk)
    row, = hidden["outcomes"]["items"]
    assert row["focus"] == "title" and not row["included"]
    with pytest.raises(DraftConflict):
        choose(desk, title, sample, "body")
    change(desk, key, "店内采访？", ordinary.SHORT)
    restored = ordinary.catalog(desk)
    row, = restored["outcomes"]["items"]
    assert row["included"] and row["focus"] == "title"
    paused = ordinary.toggle(desk, restored, row, False)
    assert not paused["outcomes"]["items"][0]["included"]
    assert paused["outcomes"]["items"][0]["focus"] == "none"


def test_independent_negative_examples_and_dismissal_survive_other_field_changes(desk):
    for i in range(3):
        record(desk, f"共同{i}")
    for i in range(2):
        record(desk, f"保留篇幅{i}", ordinary.ORIGINAL + "还是先打招呼。")
    page = ordinary.catalog(desk)
    assert set(ideas(page)) == {"headline"}
    ignored = prefs.update(desk, dict(page, action="ignore", suggestion=ideas(page)["headline"]["id"],
                                       outcome_stamp=page["outcomes"]["stamp"]))
    key = ignored["outcomes"]["items"][0]["key"]
    shorter = choose(desk, ignored, key, "title")
    assert set(ideas(shorter)) == {"length"}
    assert "最近 4 篇" in ideas(shorter)["length"]["evidence"]
    assert not choose(desk, shorter, key, "all")["suggestions"]


def test_claiming_preferences_under_a_new_scope_keeps_the_original_withdrawal(desk):
    policy = desk.policy()[1]
    with desk.connection() as db:
        business, topic, slot, account, platform = prefs.binding(desk, db, policy, SITE)
        current = identity(business, topic, slot, account, platform)
        prior = identity(business, topic, slot, account, policy.get("topic"), platform)
    skill = dict(prefs.snapshot(desk, policy, SITE), scope=prior)
    key = desk.put("content", dict(title="记录", body=ordinary.ORIGINAL, production_input="采访",
                                   writing_skill=skill, asset_ids=[], source_ids=[]))
    change(desk, key, "记录？", ordinary.SHORT)
    sample = identity("writing-outcome", prior, key)
    with desk.connection() as db:
        db.execute("""UPDATE objects SET id=?,data=json_set(data,'$.key',?,
                   '$.excluded_outcomes',json_array(?),'$.edit_focus',json_object(?,'title'))
                   WHERE id=?""", ("writing-preferences:" + prior, prior, sample, sample, "writing-preferences:" + current))
    migrated = ordinary.catalog(desk)
    row, = migrated["outcomes"]["items"]
    assert row["focus"] == "title" and row["changes"] == ["标题改为问句"]
    restored = choose(desk, migrated, row["key"], "all")
    assert restored["outcomes"]["items"][0]["focus"] == "all"


def test_scoped_api_rejects_duplicate_requests_and_expired_recommendations(tmp_path, monkeypatch):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import workspace_api, writing_preferences_api
    from tests.plugins.test_operations_portable_assets import workspace

    directory = workspace(tmp_path / "edit", monkeypatch)
    store = directory.store()
    record(store, "手动改稿")
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(writing_preferences_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    path = "/writing-preferences"
    with TestClient(app) as client:
        page = client.get(path, params=dict(scope, platform=SITE)).json()
        sample, = page["outcomes"]["items"]
        command = dict(action="edit_focus", platform=SITE, stamp=page["stamp"], sample=sample["key"],
                       outcome_stamp=page["outcomes"]["stamp"], focus="title")
        result = client.put(path, params=scope, json=command)
        assert result.status_code == 200 and result.json()["outcomes"]["items"][0]["focus"] == "title"
        assert client.put(path, params=scope, json=command).status_code == 409
        stale = dict(command, action="save", recommended=True, values={**page["values"], "length": "详细展开"})
        assert client.put(path, params=scope, json=stale).status_code == 409
        other = directory.create("独立场景", business=scope["business_id"])
        assert client.put(path, params=other, json=command).status_code == 409
        fresh = client.get(path, params=dict(other, platform=SITE)).json()
        assert "outcomes" not in fresh
        assert ordinary.catalog(store)["values"] == page["values"]
