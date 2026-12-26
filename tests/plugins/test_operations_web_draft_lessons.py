"""A foreground demonstration is structural evidence, never a grant to fill or submit."""
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, manual_platforms, readiness, web_automation
from plugins.operations.workspaces import Workspaces

RULE = dict(path="/drafts/new", title="title", body="body", order="title-first")
OTHER = dict(path="/articles/new", title="headline", body="content", order="body-first")


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    directory = Workspaces()
    store = directory.store()
    slot = store.scope["account"]
    owner = dict(business_id=store.scope["business_id"], account_id=slot)
    site = manual_platforms.change(directory, dict(owner, action="add_platform", name="演示站",
                                  url="https://draft.example/"))["manual_platforms"][0]["id"]
    store.claim("desk", busy=True)
    login = dict(worker="desk", platform=site, state="logged_in", account_id="private-account")
    login_status.observe(store, login)
    readiness.takeover(store, "desk", True)
    binding = dict(site=site, worker="desk", version=store.policy()[0], local=True)
    generation = web_automation.manual_context(store, binding, local=True)["generation"]
    scope = dict(business_id=owner["business_id"], topic_id=store.scope["id"])
    path = "/api/plugins/operations/worker/draft-lesson"
    with TestClient(web_server.app) as client:
        assert client.post(path, params=scope, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def call(action="inspect", sample=1, rule=RULE, prior=None, code=200, **extra):
            body = dict(binding, action=action, sample=web_automation.digest(sample) if type(sample) is int else sample, rule=rule,
                        principal=web_automation.digest(login["account_id"]), generation=generation)
            if prior:
                body.update(review=prior["review"], issued=prior["issued"])
            response = client.post(path, params=scope, json={**body, **extra})
            assert response.status_code == code, response.text
            return response.json()

        yield store, call, login, owner


def test_two_independent_pages_freeze_and_revert_without_any_input_or_submission(lesson):
    store, call, login, owner = lesson
    preview = call()
    assert preview["state"] is None
    call("adopt", code=400)
    first = call("adopt", prior=preview)
    assert first["state"]["passes"] == 0
    call("adopt", prior=preview, code=400)
    call("verify", prior=first, code=400)
    second = call("verify", 2, prior=call(sample=2))
    assert second["state"]["passes"] == 1
    call("verify", 2, prior=second, code=400)
    verified = call("verify", 3, prior=call(sample=3))
    assert verified["state"]["passes"] == 2
    assert "permit" not in verified
    call("fill", 3, prior=verified, code=400)
    call("submit", 3, prior=verified, code=400)
    change = call(sample=4, rule=OTHER)
    call("adopt", 4, OTHER, change, code=400)
    drift = call("verify", 4, OTHER, change)
    assert drift["state"]["blocked"] and drift["state"]["rule"] == RULE
    replaced = call("adopt", 4, OTHER, drift)
    assert replaced["state"]["previous"] == RULE and replaced["state"]["passes"] == 0
    restored = call("restore", 4, OTHER, replaced)
    assert restored["state"]["rule"] == RULE and restored["state"]["passes"] == 0
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        data, = db.execute("SELECT data FROM directory.web_draft_lessons").fetchone()
        assert login["account_id"] not in data
    assert call("forget", 4, OTHER, restored)["state"] is None
    call("adopt", prior=preview, code=400)
    call("adopt", prior=first, code=400)
    call("adopt", prior=call())
    manual_platforms.change(store.workspace, dict(owner, action="remove_platform", id=login["platform"]))
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM web_draft_lessons").fetchone()


def test_length_check_only_projects_public_current_drafts_after_verification(lesson):
    store, call, _, _ = lesson
    current = store.put("content", {"title": "茶🍵", "body": "春天\r\n茶🍵"})
    for extra in ({"debug_id": "debug"}, {"visibility": "private"}, {"body": "验证码"},
                  {"body": ""}, {"title": "银行卡"}):
        store.put("content", {"title": "不可见", "body": "不公开", **extra})
    pending = store.put("content", {"title": "已排期", "body": "不会显示"})
    store.put("content_release", {"state": "scheduled"}, "content-release:" + pending)
    first = call("adopt", prior=call())
    call("compare", prior=first, code=400)
    call("verify", 2, prior=call(sample=2))
    verified = call("verify", 3, prior=call(sample=3))
    assert verified["can_compare"] and "drafts" not in verified
    result = call("compare", 3, prior=verified)
    assert result["drafts"] == [{"title": "茶🍵", "title_units": 3, "body_units": 6}]
    assert result["state"] == verified["state"]
    assert "春天" not in json.dumps(result, ensure_ascii=False)
    store.put("content", {"title": "修订", "body": "新", "parent_content_id": current, "revision_index": 1})
    assert [v["title"] for v in call("compare", 3, prior=result)["drafts"]] == ["修订"]
    changed = call(sample=4, rule=OTHER)
    assert not changed["can_compare"]
    call("compare", 4, OTHER, changed, code=400)
    blocked = call("verify", 4, OTHER, changed)
    call("compare", 3, prior=verified, code=400)
    assert not blocked["can_compare"]


def test_mismatched_scope_expired_reviews_and_extra_input_are_rejected(lesson):
    store, call, login, _ = lesson
    preview = call()
    call(worker=[], code=400)
    for change in ({"text": "外部正文"}, {"site": "xiaohongshu"}, {"worker": "another"},
                   {"command_id": "not-a-lesson"}, {"principal": "a" * 64}, {"sample": "raw"},
                   {"version": True}, {"generation": True}, {"rule": dict(RULE, path="/messages/new")},
                   {"rule": dict(RULE, title="password")}, {"rule": dict(RULE, selector="input")}):
        call(code=400, **change)
    call("adopt", sample=2, prior=preview, code=400)
    call("adopt", prior=preview, rule=OTHER, code=400)
    call("adopt", prior=preview, issued=preview["issued"] - 100, code=400)
    login_status.observe(store, dict(login, account_id="different"))
    call("adopt", prior=preview, code=400)
    login_status.observe(store, login)
    call("adopt", prior=preview, code=400)
    fresh = call()
    readiness.takeover(store, "desk", False)
    readiness.takeover(store, "desk", True)
    call("adopt", prior=fresh, code=400)
    assert "private-account" not in json.dumps(preview)
