"""A foreground web lesson stays with one account, topic, worker and revision."""

import pytest
from starlette.testclient import TestClient


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    from plugins.operations.workspaces import Workspaces

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = "/api/plugins/operations/workspaces"
        catalog = client.get(base).json()
        business = catalog["businesses"][0]
        scope = {"business_id": business["id"], "topic_id": catalog["topics"][0]["id"]}
        account = business["account"]
        page = client.post(base, params=scope, json={
            "action": "add_platform", "name": "新站", "url": "https://public.example.org/",
            "business_id": business["id"], "account_id": account,
        }).json()["manual_platforms"][0]
        poll = {"account_id": account, "worker": "foreground", "read_protocol": 2, "busy": True}
        assert client.post(base + "/worker/poll", json=poll).json()["read_endpoint"]["ready"]
        context = {"site": page["id"], "worker": poll["worker"], "epoch": catalog["run_epoch"], "account": account}

        def call(action, *, code=200, params=None, **kwargs):
            reply = client.post(base + "/search-lesson", params=scope if params is None else params,
                                json={**context, "action": action, **kwargs})
            assert reply.status_code == code, reply.text
            return reply.json()

        yield call, Workspaces(), context, client, base, scope


RULE = {"path": "/search", "parameter": "q", "layout": "article"}


def test_user_demonstration_needs_two_independent_trials_before_one_off_search(lesson):
    call, directory, _, _, _, _ = lesson
    assert call("status") == {"origin": "https://public.example.org", "revision": 0, "rule": None, "passes": 0}
    saved = call("save", revision=0, rule=RULE)
    assert saved["rule"] == RULE and saved["revision"] == 1
    call("begin", revision=1, mode="search", keyword="手冲", code=400)
    first = call("begin", revision=1, mode="trial", keyword="咖啡")
    call("begin", revision=1, mode="trial", keyword="茶", code=400)
    call("finish", revision=1, attempt="wrong", ids=["abc"], code=400)
    call("finish", revision=1, attempt=first["attempt"], ids=["abc"], worker="other", code=400)
    call("finish", revision=1, attempt=first["attempt"], ids=["https://evil.example"], code=400)
    step = call("finish", revision=1, attempt=first["attempt"], ids=["abc"])
    assert step["passes"] == 1 and step["revision"] == 2
    call("finish", revision=1, attempt=first["attempt"], ids=["abc"], code=400)
    call("begin", revision=2, mode="trial", keyword="咖啡", code=400)
    second = call("begin", revision=2, mode="trial", keyword="乌龙茶")
    call("finish", revision=2, attempt=second["attempt"], ids=["abc"], code=400)
    call("cancel", revision=2, attempt=second["attempt"])
    last = call("begin", revision=2, mode="trial", keyword="乌龙茶")
    verified = call("finish", revision=2, attempt=last["attempt"], ids=["def"])
    assert verified["passes"] == 2 and verified["revision"] == 3
    search = call("begin", revision=3, mode="search", keyword="手冲")
    assert call("finish", revision=3, attempt=search["attempt"], ids=[]) == verified
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()
        state = db.execute("SELECT data FROM search_lessons").fetchone()[0]
        assert not any(value in state for value in ("咖啡", "乌龙茶", "手冲", "foreground", "xsec_token"))
    call("disable", revision=2, code=400)
    disabled = call("disable", revision=3)
    assert disabled["rule"] is None and disabled["passes"] == 0
    call("begin", revision=3, mode="search", keyword="手冲", code=400)
    assert disabled == call("status")


def test_rule_cannot_encode_writes_or_escape_the_selected_site(lesson):
    call, directory, context, client, base, scope = lesson
    for change in ({"path": "//evil.org/search"}, {"path": "/publish"}, {"path": "/search#pay"},
                   {"parameter": "token"}, {"layout": "iframe"}, {"script": "click()"},
                   {"origin": "https://different.example"}, {"permission": "submit"}):
        call("save", revision=0, rule={**RULE, **change}, code=400)
    for change in ({"epoch": True}, {"epoch": context["epoch"] + 1}, {"account": "other"},
                   {"site": "wechat"}, {"worker": "other"}, {"revision": False}):
        call("save", code=400, **{"revision": 0, "rule": RULE, **change})
    call("save", revision=0, rule=RULE, params={}, code=400)
    assert call("status")["revision"] == 0
    call("save", revision=0, rule=RULE)
    for word in ("", "https://evil.org", "q&action=post", "a" * 81):
        call("begin", revision=1, keyword=word, mode="trial", code=400)
    attempt = call("begin", revision=1, keyword="示例", mode="trial")["attempt"]
    call("disable", revision=1)
    call("finish", attempt=attempt, revision=1, ids=["id"], code=400)
    assert client.post(base, params=scope, json={"action": "remove_platform", "id": context["site"],
                       "account_id": context["account"], "business_id": scope["business_id"]}).status_code == 200
    call("status", code=400)
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()
        assert not db.execute("SELECT * FROM search_lessons").fetchall()


def test_changing_topic_stops_trial_but_allows_release_without_carrying_a_rule(lesson):
    call, directory, context, client, base, scope = lesson
    other = directory.create("另一个主题", business=scope["business_id"])
    call("save", revision=0, rule=RULE)
    token = call("begin", revision=1, keyword="公开示范", mode="trial")["attempt"]
    assert client.put(base + "/selection", json=other).status_code == 200
    call("finish", revision=1, attempt=token, ids=["post_1"], code=400)
    call("cancel", revision=1, attempt=token)
    call("status", code=400)
    assert call("status", params=other)["rule"] is None
    call("save", params=other, revision=0, rule=RULE)
    other_token = call("begin", params=other, revision=1, keyword="公开示范", mode="trial")["attempt"]
    call("cancel", revision=1, attempt=token, code=400)
    with directory.connection() as db:
        assert db.execute("SELECT command_id FROM account_leases").fetchone()[0] == other_token
    assert client.post(base, params=other, json={"action": "remove_platform", "id": context["site"],
                       "account_id": context["account"], "business_id": scope["business_id"]}).status_code == 200
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()
        assert not db.execute("SELECT * FROM search_lessons").fetchall()


def test_reconnect_cannot_verify_old_attempt_or_release_newer_lease(lesson):
    call, directory, context, client, base, _ = lesson
    call("save", revision=0, rule=RULE)
    token = call("begin", revision=1, keyword="手冲", mode="trial")["attempt"]
    with directory.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    body = {"worker": context["worker"], "account_id": context["account"], "read_protocol": 2, "busy": True}
    assert client.post(base + "/worker/poll", json=body).json()["read_endpoint"]["generation"] > 1
    call("finish", revision=1, attempt=token, ids=["item_1"], code=400)
    with directory.connection() as db:
        db.execute("UPDATE account_leases SET expires=0")
    current = call("begin", revision=1, keyword="手冲", mode="trial")["attempt"]
    call("finish", revision=1, attempt=token, ids=["item_2"], code=400)
    call("cancel", revision=1, attempt=token, code=400)
    assert call("finish", revision=1, attempt=current, ids=["item_1"])["passes"] == 1
