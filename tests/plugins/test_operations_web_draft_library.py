"""A changed website must not prevent withdrawing the operator's draft lesson."""

import json

import pytest

from plugins.operations import login_status, readiness
from plugins.operations.training import sites
from tests.plugins import test_operations_web_draft_lessons as drafts

lesson = drafts.lesson


def catalog(call, **extra):
    return call("library", rule=None, **extra)


def update(call, view, *, erase=False, **extra):
    (row,) = view["items"]
    fields = dict(issued=view["issued"], channel="draft", review=row["erase" if erase else "pause"])
    return call("erase_draft" if erase else "pause_draft", rule=None, **{**fields, **extra})


def target(store, login):
    with store.connection() as db:
        return sites.target(store, db, login["platform"])


def test_pause_blocks_training_advice_and_an_outstanding_preview_without_a_new_editor(lesson):
    store, call, login, _ = lesson
    assert catalog(call)["items"] == []
    old = call()
    _, comparison, choice = drafts._verified_draft(store, call)
    consent = dict(choice, accept_autosave=True, ticket=call("preview", prior=comparison, **choice)["ticket"])
    active, stamp = target(store, login)
    assert active["verified"]
    view = catalog(call)
    (row,) = view["items"]
    assert row["version"] == 1 and row["passes"] == 2 and not row["blocked"]
    assert row["channel"] == "draft" and row["pause"] != row["erase"]
    assert set(row) == {"channel", "blocked", "pause", "erase", "passes", "version", "previous"}
    assert all(
        token not in json.dumps(view, ensure_ascii=False)
        for token in ("茶🍵", "早春", login["account_id"], "draft.example", "/drafts/")
    )
    paused = update(call, view)
    (item,) = paused["items"]
    assert item["blocked"] and "pause" not in item
    updated, current = target(store, login)
    assert updated["blocked"] and not updated["verified"] and current != stamp
    assert not call()["can_compare"]
    call("fill", prior=comparison, code=400, **consent)
    update(call, view, erase=True, code=400)
    assert update(call, paused, erase=True)["items"] == []
    assert catalog(call)["items"] == [] and call()["state"] is None
    call("adopt", prior=old, code=400)
    update(call, paused, erase=True, code=400)
    assert store.objects("content")[0]["body"] == "早春\r\n记录"
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()


@pytest.mark.parametrize("recorded", [True, False])
def test_reteaching_after_independent_removal_cannot_resend_the_same_manuscript(lesson, recorded):
    store, call, _, _ = lesson
    _, comparison, choice = drafts._verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    attempt = call("fill", prior=comparison, ticket=preview["ticket"], accept_autosave=True, **choice)
    if recorded:
        call("record", prior=comparison, attempt=attempt["attempt"])
    paused = update(call, catalog(call))
    assert update(call, paused, erase=True)["items"] == []
    call("record", prior=comparison, attempt=attempt["attempt"], code=400)
    adopted = call("adopt", 5, prior=call(sample=5))
    assert not adopted["can_compare"] and adopted["state"]["passes"] == 0
    for sample in (6, 7):
        call("verify", sample, prior=call(sample=sample))
    (row,) = call("compare", 8, prior=call(sample=8))["drafts"]
    assert row["transfer"] == ("filled" if recorded else "uncertain") and "option" not in row
    call("preview", 8, prior=call(sample=8), code=400, **choice)


def test_management_requires_the_exact_scope_action_and_live_revision(lesson):
    store, call, login, _ = lesson
    drafts._verified_draft(store, call)
    view = catalog(call)
    (row,) = view["items"]
    call("library", code=400)
    catalog(call, selector="form", code=400)
    catalog(call, principal="1" * 64, code=400)
    for fields in (
        dict(review=row["erase"]),
        dict(channel="legacy"),
        dict(sample=9),
        dict(issued=view["issued"] - 91),
        dict(issued=True),
        dict(include_training=True),
        dict(field_limits={"body": -1, "title": -1}),
        dict(worker="other"),
    ):
        update(call, view, code=400, **fields)
    call("forget", prior={"issued": view["issued"], "review": row["erase"]}, code=400)
    assert call()["can_compare"]
    login_status.observe(store, dict(login, account_id="other"))
    catalog(call, code=400)
    login_status.observe(store, login)
    update(call, view, code=400)
    refreshed = catalog(call)
    readiness.takeover(store, login["worker"], False)
    update(call, refreshed, erase=True, code=400)
    catalog(call, code=400)


def test_pause_does_not_restore_a_previous_layout_or_reuse_its_verifications(lesson):
    store, call, _, _ = lesson
    drafts._verified_draft(store, call)
    drift = call("verify", 4, drafts.OTHER, call(sample=4, rule=drafts.OTHER))
    call("adopt", 4, drafts.OTHER, drift)
    view = catalog(call)
    assert view["items"][0]["previous"]
    paused = update(call, view)
    assert paused["items"][0]["previous"] and paused["items"][0]["blocked"]
    reinstated = call("restore", 5, prior=call(sample=5))
    assert reinstated["state"]["passes"] == 0 and not reinstated["can_compare"]
    update(call, paused, erase=True, code=400)
    call("compare", 5, prior=reinstated, code=400)
