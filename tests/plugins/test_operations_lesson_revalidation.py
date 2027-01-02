"""Only isolated custom-site lessons, with no platform adapter or live webpage."""
import json

from fastapi import Depends, FastAPI
import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, manual_platforms, messages, readiness, web_automation
from plugins.operations.dashboard import browser_api, workspace_api
from plugins.operations.site_comment_origin import compact
from plugins.operations.workspaces import Workspaces

RULE = dict(path="/drafts/new", title="title", body="body", order="title-first")
OTHER = dict(path="/articles/new", title="headline", body="content", order="body-first")
ARTICLE = dict(path_digest="a"*64, list="ol", marker="comment", body="p", channel="articles:comments")
VIDEO = dict(ARTICLE, channel="videos:comments")
DOCUMENT = web_automation.digest(41)
ROWS = [["comment-17", "周六营业吗"]]


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    directory = Workspaces()
    store = directory.store()
    version, policy = store.policy()
    policy["modules"].update(research=True, content=True, dm=True)
    store.configure(dict(policy, enabled=True, goal="核对本地示范", topic="门店"), version)
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    site = manual_platforms.change(directory, dict(action="add_platform", business_id=scope["business_id"],
                 account_id=store.scope["account"], name="门店演练", url="https://shop.invalid/"))["manual_platforms"][0]["id"]
    store.claim("local", busy=True)
    login = dict(worker="local", platform=site, state="logged_in", account_id="owner-test")
    login_status.observe(store, login)
    readiness.takeover(store, "local", True)
    binding = dict(worker="local", site=site, version=store.policy()[0], local=True)
    binding["generation"] = web_automation.manual_context(store, binding, local=True)["generation"]
    app = FastAPI()
    app.include_router(browser_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        def endpoint(task, default):
            def call(action="inspect", sample=1, rule=default, prior=None, code=200, **fields):
                body = dict(binding, principal=web_automation.digest(login["account_id"]), action=action,
                            sample=web_automation.digest(sample), **fields)
                if rule is not None:
                    body["rule"] = rule
                if prior:
                    body.update(review=prior["review"], issued=prior["issued"])
                response = client.post(f"/worker/{task}-lesson", params=scope, json=body)
                assert response.status_code == code, response.text
                return response.json()
            return call

        yield store, endpoint("draft", RULE), login, endpoint("notification", ARTICLE)


def library(call):
    return call("library", sample=40, rule=None, document=DOCUMENT)


def row(view, channel="draft"):
    return next(item for item in view["items"] if item["channel"] == channel)


def teach(call, rule, first, *, replace=True):
    initial = call(sample=first, rule=rule)
    if replace:
        initial = call("verify", first, rule, initial)
    call("adopt", first, rule, initial)
    verify(call, rule, first + 1)
    assert verify(call, rule, first + 2)["state"]["passes"] == 2


def no_actions(store):
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges "
                              "UNION ALL SELECT 1 FROM directory.web_draft_transfers").fetchone()
    assert not messages.listing(store, account_view=True)["total"]


def verify(call, rule, sample, *, code=200):
    return call("verify", sample, rule, call(sample=sample, rule=rule), code=code)


def test_restoring_a_draft_cannot_reuse_its_previous_pages_or_the_repair_page(lesson):
    store, call, _, _ = lesson
    teach(call, RULE, 1, replace=False)
    teach(call, OTHER, 4)
    view = library(call)
    previous, = row(view)["versions"]
    call("restore_draft", 40, None, channel="draft", issued=view["issued"], target_version=1,
         review=previous["restore"], document=DOCUMENT)
    for sample in (1, 2, 3, 4, 5, 6, 41):
        view = call(sample=sample)
        assert view["seen"] and not view["can_compare"]
        call("verify", sample, prior=view, code=400)
    assert verify(call, RULE, 42)["state"]["passes"] == 1
    assert verify(call, RULE, 43)["can_compare"]
    no_actions(store)


def test_a_confirmed_draft_change_explains_what_to_reteach_without_saving_the_new_page(lesson):
    store, call, login, _ = lesson
    teach(call, RULE, 1, replace=False)
    prior = call(sample=4, rule=OTHER)
    assert not prior["can_compare"] and not prior["state"].get("blocked")
    frozen = call("verify", 4, OTHER, prior)
    reason = {"reason": "layout", "changes": ["route", "title", "body", "order"]}
    assert frozen["state"]["suspension"] == reason
    entry = row(library(call))
    assert entry["blocked"] and entry["suspension"] == reason
    with store.workspace.connection() as db:
        raw, = db.execute("SELECT data FROM web_draft_lessons").fetchone()
        assert OTHER["path"] not in raw and login["account_id"] not in raw
    call("verify", 4, OTHER, prior, code=400)
    current = call("adopt", 7, OTHER, call(sample=7, rule=OTHER))
    assert current["state"]["passes"] == 0 and "suspension" not in current["state"]
    verify(call, OTHER, 4, code=400)
    assert not verify(call, OTHER, 8)["can_compare"]
    assert verify(call, OTHER, 9)["can_compare"]
    no_actions(store)


def test_repairing_one_comment_list_blocks_old_visits_without_blocking_a_sibling(lesson):
    store, _, login, call = lesson
    workspace_api.save_pull_platforms({"platforms": [login["platform"]]})
    teach(call, ARTICLE, 1, replace=False)
    teach(call, VIDEO, 1, replace=False)
    ready = call("prepare", prior=call())
    old = call("seal", prior=ready, fingerprint=compact(ROWS))
    changed = dict(ARTICLE, marker="id", body="marked", path_digest="c" * 64)
    pending = call(rule=changed, sample=5)
    assert pending["pending_changes"] == ["route", "marker", "text"]
    assert not row(library(call), ARTICLE["channel"])["blocked"]
    frozen = call("verify", 5, changed, pending)
    assert "pending_changes" not in frozen
    view = library(call)
    item = row(view, ARTICLE["channel"])
    assert item["suspension"] == {"reason": "layout", "changes": ["route", "marker", "text"]}
    assert "suspension" not in row(view, VIDEO["channel"])
    assert all(v not in json.dumps(view) for v in (login["account_id"], "c" * 64, web_automation.digest(5)))
    call("receive", rule=ARTICLE, prior=old, rows=ROWS, code=400)
    call("adopt", 5, changed, frozen)
    verify(call, changed, 2, code=400)
    verify(call, changed, 3, code=400)
    verify(call, changed, 6)
    call("prepare", rule=changed, prior=call(rule=changed), code=400)
    verify(call, changed, 7)
    assert call(rule=changed)["matches"] and call(rule=VIDEO)["state"]["passes"] == 2
    no_actions(store)


def test_manual_pause_does_not_claim_a_layout_change_and_erasure_forgets_old_visits(lesson):
    store, _, _, call = lesson
    teach(call, ARTICLE, 1, replace=False)
    view = library(call)
    entry = row(view, ARTICLE["channel"])
    paused = call("pause_list", rule=None, sample=40, channel=ARTICLE["channel"], issued=view["issued"],
                  review=entry["pause"], document=DOCUMENT)
    current = row(paused, ARTICLE["channel"])
    assert current["suspension"] == {"reason": "manual", "changes": []}
    fresh = call("adopt", 5, ARTICLE, call(rule=ARTICLE, sample=5))
    verify(call, ARTICLE, 41, code=400)
    verify(call, ARTICLE, 3, code=400)
    call("forget", 5, ARTICLE, fresh)
    assert not call(rule=ARTICLE, sample=3)["seen"]
    assert library(call)["items"] == []
    no_actions(store)


def test_old_freezes_do_not_guess_a_reason_or_mark_pages_as_verified(lesson):
    store, call, _, _ = lesson
    teach(call, RULE, 1, replace=False)
    with store.workspace.connection() as db:
        db.execute("UPDATE web_draft_lessons SET data=json_set(data,'$.blocked',json('true'))")
    item = row(library(call))
    assert item["blocked"] and "suspension" not in item
    fresh = call("adopt", 4, RULE, call(sample=4))
    assert not fresh["can_compare"] and fresh["state"]["passes"] == 0
    verify(call, RULE, 2, code=400)
    no_actions(store)


def test_old_preview_and_stale_management_actions_stay_invalid_after_repair(lesson):
    store, call, _, _ = lesson
    store.put("content", dict(title="营业日", body="周六十点开门", source_ids=[],
                              authorship=dict(kind="human_original", declared=True)))
    teach(call, RULE, 1, replace=False)
    comparison = call("compare", prior=call())
    choice = dict(option=comparison["drafts"][0]["option"], limits={"title": -1, "body": -1})
    preview = call("preview", prior=comparison, **choice)
    fresh = library(call)
    pause = dict(rule=None, sample=40, channel="draft", issued=fresh["issued"], document=DOCUMENT,
                 review=row(fresh)["pause"])
    paused = call("pause_draft", **pause)
    assert row(paused)["suspension"]["reason"] == "manual"
    call("pause_draft", code=400, **pause)
    teach(call, RULE, 11, replace=False)
    assert call(sample=13)["can_compare"]
    call("fill", prior=comparison, ticket=preview["ticket"], accept_autosave=True, code=400, **choice)
    no_actions(store)


def test_repeated_repairs_bound_the_local_digests_and_do_not_store_observed_labels(lesson):
    store, call, _, _ = lesson
    for index in range(6):
        rule = dict(RULE, title="semantic", field_digest=str(index) * 64)
        teach(call, rule, 1 + index * 3, replace=index > 0)
    view = library(call)
    assert len(row(view)["versions"]) == 3
    with store.workspace.connection() as db:
        raw, = db.execute("SELECT data FROM web_draft_lessons").fetchone()
        recent = json.loads(raw)["samples"]
        assert len(recent) == len(set(recent)) == 12
        assert recent == [web_automation.digest(sample) for sample in range(7, 19)]
        assert all(token not in str(view) for token in recent)
    no_actions(store)


def test_account_switch_and_return_do_not_reactivate_old_change_confirmation(lesson):
    store, _, login, call = lesson
    teach(call, ARTICLE, 1, replace=False)
    changed = dict(ARTICLE, list="ul")
    prior = call(rule=changed, sample=4)
    login_status.observe(store, dict(login, account_id="different"))
    call("verify", 4, changed, prior, code=400)
    login_status.observe(store, login)
    call("verify", 4, changed, prior, code=400)
    assert not row(library(call), ARTICLE["channel"])["blocked"]
    no_actions(store)


def test_original_page_restore_also_requires_two_new_documents(lesson):
    store, _, _, call = lesson
    teach(call, ARTICLE, 1, replace=False)
    changed = dict(ARTICLE, list="ul")
    teach(call, changed, 4)
    restored = call("restore", 7, changed, call(sample=7, rule=changed))
    assert restored["state"]["rule"] == ARTICLE and restored["state"]["passes"] == 0
    verify(call, ARTICLE, 2, code=400)
    verify(call, ARTICLE, 6, code=400)
    assert verify(call, ARTICLE, 8)["state"]["passes"] == 1
    assert verify(call, ARTICLE, 9)["state"]["passes"] == 2
    no_actions(store)
