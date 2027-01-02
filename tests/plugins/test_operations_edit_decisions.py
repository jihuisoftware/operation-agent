"""An editorial decision affects one saved preference, never later unrelated edits."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from plugins.operations import content_release, writing_preferences as prefs
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_edit_focus as focus
from tests.plugins import test_operations_writing_edits as ordinary

initial_desk = focus.initial_desk
desk = focus.desk


def setup(store):
    keys = [focus.record(store, name) for name in ("开场甲", "走访乙", "采访丙")]
    return ordinary.catalog(store), keys


def choose(store, page, action, field="length"):
    return prefs.update(store, dict(platform=ordinary.SITE, action=action, stamp=page["stamp"],
                                    suggestion=focus.ideas(page)[field]["id"], outcome_stamp=page["outcomes"]["stamp"]))


def save(store, page, **changes):
    return prefs.update(store, dict(platform=ordinary.SITE, action="save", stamp=page["stamp"],
                                    values={**page["values"], **changes}))


def command(page, index=0):
    return dict(action="undo_edit_decision", platform=ordinary.SITE, stamp=page["stamp"],
                decision=page["edit_decisions"][index]["id"])


def test_undo_one_accepted_suggestion_keeps_other_preferences_and_never_edits_a_work(desk):
    page, keys = setup(desk)
    before = [content_release.manuscript(desk, k) for k in keys]
    saved = choose(desk, page, "accept")
    first, = saved["edit_decisions"]
    assert first["kind"] == "accept" and first["field"] == "length" and first["can_undo"]
    assert first["before"] == page["values"]["length"] and first["after"] == "简短几句"
    assert "3 篇" in first["evidence"] and "走访乙" not in str(first)
    also = choose(desk, saved, "accept", "headline")
    changed = save(desk, also, notes="保留本人改的语气")
    stale = command(saved)
    with pytest.raises(DraftConflict):
        prefs.update(desk, stale)
    undo = command(changed, 1)
    result = prefs.update(desk, undo)
    assert result["values"] == dict(changed["values"], length=page["values"]["length"])
    assert result["values"]["headline"] == "直接提问" and result["revision"] == changed["revision"] + 1
    assert result["edit_decisions"][1]["undone"] and not result["suggestions"]
    assert result["edit_decisions"][0]["can_undo"]
    assert result["current_reason"] == "撤销改稿建议 · 篇幅"
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(undo, stamp=result["stamp"]))
    assert before == [content_release.manuscript(desk, k) for k in keys]
    assert not desk.objects("content_release")


def test_reconsidering_a_dismissal_only_returns_a_still_supported_suggestion(desk):
    page, keys = setup(desk)
    hidden = choose(desk, page, "ignore")
    item, = hidden["edit_decisions"]
    assert item["kind"] == "ignore" and item["can_undo"] and "length" not in focus.ideas(hidden)
    visible = prefs.update(desk, command(hidden))
    assert focus.ideas(visible)["length"] == focus.ideas(page)["length"]
    assert visible["revision"] == page["revision"] and visible["values"] == page["values"]
    assert visible["stamp"] != page["stamp"]
    again = choose(desk, visible, "ignore")
    assert command(again)["decision"] != command(hidden)["decision"]
    with pytest.raises(DraftConflict):
        prefs.update(desk, command(hidden))
    ordinary.edit(desk, keys[0], ordinary.ORIGINAL)
    result = prefs.update(desk, command(again))
    assert "length" not in focus.ideas(result) and result["values"] == page["values"]


def test_same_field_changed_then_changed_back_is_no_longer_undoable(desk):
    page, _ = setup(desk)
    saved = choose(desk, page, "accept")
    manual = save(desk, saved, length="详细展开")
    restored = save(desk, manual, length=saved["values"]["length"])
    for latest in (manual, restored):
        assert not latest["edit_decisions"][0]["can_undo"]
    with pytest.raises(DraftConflict):
        prefs.update(desk, command(restored))
    assert ordinary.catalog(desk)["values"] == restored["values"]


def test_undo_after_history_expires_never_guesses_an_old_value(desk):
    page, _ = setup(desk)
    latest = choose(desk, page, "accept")
    for number in range(21):
        latest = save(desk, latest, notes=f"写法说明 {number}")
    decision, = latest["edit_decisions"]
    assert not decision["can_undo"] and decision["blocked"] == "history"
    with pytest.raises(DraftConflict):
        prefs.update(desk, command(latest))
    assert ordinary.catalog(desk)["revision"] == latest["revision"]


def test_two_views_cannot_revoke_the_same_change_twice(desk):
    page, _ = setup(desk)
    initial = choose(desk, page, "accept")
    body = command(initial)
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=10)
        try:
            prefs.update(desk, body)
            return True
        except DraftConflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [False, True]
    latest = ordinary.catalog(desk)
    assert latest["revision"] == initial["revision"] + 1 and latest["values"] == page["values"]


def test_undo_is_bound_to_the_displayed_topic_account_and_login_period(tmp_path, monkeypatch):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import workspace_api, writing_preferences_api
    from tests.plugins.test_operations_portable_assets import workspace
    from tests.plugins.test_operations_trial_generation import login

    directory = workspace(tmp_path / "edit-decisions", monkeypatch)
    store = directory.store()
    login(store, ordinary.SITE)
    page, keys = setup(store)
    login(store, ordinary.SITE, account="other")
    login(store, ordinary.SITE)
    with pytest.raises(DraftConflict):
        choose(store, page, "accept")
    accepted = choose(store, ordinary.catalog(store), "accept")
    undo = command(accepted)
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    other = directory.create("独立调研", business=scope["business_id"])
    app = FastAPI()
    app.include_router(writing_preferences_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    path = "/writing-preferences"
    with TestClient(app) as client:
        assert client.put(path, params=other, json=undo).status_code == 409
        assert client.put(path, params=scope, json=dict(undo, platform="weibo")).status_code == 409
        assert not client.get(path, params=dict(scope, platform=ordinary.SITE, article=keys[0])).json()["edit_decisions"]
        login(store, ordinary.SITE, account="other")
        assert not ordinary.catalog(store)["edit_decisions"]
        login(store, ordinary.SITE)
        assert client.put(path, params=scope, json=undo).status_code == 409
        fresh = client.get(path, params=dict(scope, platform=ordinary.SITE)).json()
        assert fresh["values"] == accepted["values"]
        assert client.put(path, params=scope, json=dict(command(fresh), values=page["values"])).status_code == 400
        result = client.put(path, params=scope, json=command(fresh))
        assert result.status_code == 200 and result.json()["values"] == page["values"]
        assert client.put(path, params=scope, json=command(fresh)).status_code == 409


def test_undo_restores_the_exact_previous_avoidance_text_and_does_not_reveal_titles(desk):
    initial = save(desk, ordinary.catalog(desk), avoid="保留作品中的出处")
    for name in ("标题甲", "标题乙", "标题丙"):
        key = ordinary.article(desk, name)
        with desk.connection() as db:
            db.execute("""UPDATE objects SET data=json_set(data,'$.content.body',?)
                       WHERE kind='content_edit_history' AND json_extract(data,'$.content_id')=?""",
                       (ordinary.ORIGINAL + "你怎么想？", key))
    page = ordinary.catalog(desk)
    current = choose(desk, page, "accept", "avoid")
    assert current["values"]["avoid"] == "保留作品中的出处、不要用提问收尾"
    decision, = current["edit_decisions"]
    assert "标题甲" not in str(decision)
    assert decision["before"] == initial["values"]["avoid"]
    assert prefs.update(desk, command(current))["values"] == initial["values"]


def test_preexisting_dismissals_have_no_invented_decision_or_undo_target(desk):
    page, _ = setup(desk)
    dismissed = focus.ideas(page)["length"]["id"]
    with desk.connection() as db:
        current = prefs.read(desk, db, desk.policy()[1], ordinary.SITE)
        current["ignored"] = [dismissed]
        prefs.persist(db, current)
    latest = ordinary.catalog(desk)
    assert "length" not in focus.ideas(latest) and not latest["edit_decisions"]
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(platform=ordinary.SITE, action="undo_edit_decision", stamp=latest["stamp"],
                                decision=dismissed))


def test_decision_list_is_bounded_and_does_not_copy_work_text_into_preferences(desk):
    page, _ = setup(desk)
    original = page["values"]
    for _ in range(31):
        page = choose(desk, page, "ignore")
        page = prefs.update(desk, command(page))
    decisions = page["edit_decisions"]
    assert len(decisions) == len({d["id"] for d in decisions}) == 30
    assert all(d["undone"] and not d["can_undo"] for d in decisions)
    assert page["values"] == original and set(focus.ideas(page)) == {"length", "headline"}
    settings, = desk.objects("writing_preferences")
    for text in (ordinary.ORIGINAL, ordinary.SHORT, "开场甲", "走访乙", "采访丙"):
        assert text not in str(settings["edit_decisions"])
