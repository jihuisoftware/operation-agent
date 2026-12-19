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


def _verify(call, rule):
    for term, ids in (("花茶", ["tea_123"]), ("手冲", ["coffee_456"])):
        revision = rule["revision"]
        attempt = call("begin", revision=revision, mode="trial", keyword=term)["attempt"]
        rule = call("finish", revision=revision, attempt=attempt, ids=ids)
    return rule


def test_drift_suspends_across_reopen_and_restores_only_as_unverified_steps(lesson):
    call, directory, _, _, _, _ = lesson
    verified = _verify(call, call("save", revision=0, rule=RULE))
    current = verified["revision"]
    token = call("begin", revision=current, mode="search", keyword="红茶")["attempt"]
    call("drift", revision=current, attempt=token, reason="url?token=unknown", code=400)
    call("drift", revision=current, attempt=token, worker="foreign", reason="layout", code=400)
    call("replace", revision=current, rule={**RULE, "layout": "list"}, code=400)
    blocked = call("drift", revision=current, attempt=token, reason="layout")
    assert blocked == call("status")
    assert blocked["blocked"] == "layout" and blocked["version"] == 1
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()
    for mode in ("trial", "search"):
        call("begin", revision=blocked["revision"], mode=mode, keyword="红茶", code=400)
    call("finish", revision=current, attempt=token, ids=["late"], code=400)
    changed = {**RULE, "layout": "list", "parameter": "kw"}
    revised = call("replace", revision=blocked["revision"], rule=changed)
    assert revised["version"] == 2 and revised["passes"] == 0 and not revised.get("blocked")
    call("replace", revision=blocked["revision"], rule=changed, code=400)
    history = call("history")["history"]
    assert history[0]["rule"] == RULE and history[0]["verified_at"] and history[0]["blocked"] == "layout"
    assert set(history[0]) == {"version", "rule", "verified_at", "passes", "blocked", "quality"}
    current = revised["revision"]
    for version in (True, 0, 2, 3):
        call("restore", revision=current, version=version, code=400)
    call("restore", revision=current, version=1, rule=changed, code=400)
    restored = call("restore", revision=current, version=1)
    assert restored["version"] == 3 and restored["restored_from"] == 1
    assert restored["rule"] == RULE and restored["passes"] == 0 and not restored.get("blocked")
    call("restore", revision=restored["revision"], version=2, code=400)
    call("begin", revision=restored["revision"], mode="search", keyword="红茶", code=400)
    ready = _verify(call, restored)
    assert ready["passes"] == 2 and ready["version"] == 3
    token = call("begin", revision=ready["revision"], mode="search", keyword="红茶")["attempt"]
    call("drift", revision=ready["revision"], attempt="wrong", reason="layout", code=400)
    call("finish", revision=ready["revision"], attempt=token, ids=["ok"])
    call("disable", revision=ready["revision"])
    assert call("history")["history"] == []
    assert call("status")["rule"] is None


def test_catalog_is_scoped_and_templates_omit_identity_and_validation_evidence(lesson):
    call, directory, context, client, base, scope = lesson
    path = base + "/search-lessons"

    def catalog(params):
        reply = client.get(path, params=params)
        assert reply.status_code == 200, reply.text
        return reply.json()["items"]

    assert not catalog(scope)
    saved = _verify(call, call("save", revision=0, rule=RULE))
    item, = catalog(scope)
    assert item["site"] == context["site"] and item["passes"] == 2
    assert item["template"] == {"schema": 1, "intent": "content.search", "surface": "web", "rule": RULE}
    assert set(item) == {"site", "passes", "version", "verified_at", "template", "quality"}
    call("replace", revision=saved["revision"], rule={**RULE, "path": "/find"})
    other = directory.create("同账号另一个主题", business=scope["business_id"])
    assert client.put(base + "/selection", json=other).status_code == 200
    assert not catalog(other)
    assert client.get(path, params=scope).status_code == 400
    assert not call("history", params=other)["history"]
    call("restore", version=1, revision=0, params=other, code=400)
    assert client.put(base + "/selection", json=scope).status_code == 200
    assert client.post(base, params=scope, json={"action": "remove_platform", "id": context["site"],
                       "account_id": context["account"], "business_id": scope["business_id"]}).status_code == 200
    assert not catalog(scope)
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM search_lesson_versions").fetchall()


def test_legacy_verified_lesson_is_archived_without_private_state_or_invented_dates(lesson):
    import json

    call, directory, context, _, _, scope = lesson
    legacy = {"rule": RULE, "passes": 2, "salt": "private-session-salt"}
    with directory.connection() as db:
        db.execute("DROP TABLE search_lesson_versions")
        db.execute("INSERT INTO search_lessons VALUES (?,?,?,?,?)",
                   (scope["topic_id"], context["account"], context["site"], 11, json.dumps(legacy)))
    status = call("status")
    assert status["version"] == 1 and status["revision"] == 11 and "verified_at" not in status
    candidate = call("replace", revision=11, rule={**RULE, "path": "/find"})
    assert candidate["passes"] == 0 and candidate["version"] == 2
    prior, = call("history")["history"]
    assert prior == {"rule": RULE, "passes": 2, "version": 1}
    attempt = call("begin", revision=12, mode="trial", keyword="茶")["attempt"]
    call("restore", revision=12, version=1, code=400)
    call("cancel", revision=12, attempt=attempt)
    rollback = call("restore", revision=12, version=1)
    assert rollback["passes"] == 0 and rollback["restored_from"] == 1
    with directory.connection() as db:
        for row in db.execute("SELECT snapshot FROM search_lesson_versions"):
            assert "salt" not in row[0] and "pending" not in row[0]


def test_discovery_returns_only_a_candidate_and_never_counts_as_a_trial(lesson):
    call, directory, _, client, base, scope = lesson
    entry = {"path": "/find", "parameter": "keyword"}
    candidate = {**entry, "layout": "list"}
    probe = {"revision": 0, "keyword": "公开测试", "entry": entry}
    started = call("probe", **probe)
    assert started["entry"] == entry and started["rule"] is None
    attempt = started["attempt"]
    with directory.connection() as db:
        assert db.execute("SELECT command_id FROM account_leases").fetchone()[0] == attempt
        assert "公开测试" not in db.execute("SELECT data FROM search_lessons").fetchone()[0]
    call("probe", code=400, **probe)
    call("save", revision=0, rule=RULE, code=400)
    call("finish", revision=0, attempt=attempt, ids=["ok"], code=400)
    call("drift", revision=0, attempt=attempt, reason="layout", code=400)
    observed = {"revision": 0, "attempt": attempt, "rule": candidate, "count": 3}
    for change in ({"rule": RULE}, {"rule": {**candidate, "extra": "submit"}},
                   {"count": True}, {"count": 0}, {"count": 6}, {"worker": "other"}):
        call("suggest", code=400, **{**observed, **change})
    result = call("suggest", **observed)
    assert result["suggestion"] == {"rule": candidate, "count": 3}
    assert result["rule"] is None and result["passes"] == result["revision"] == 0
    call("suggest", code=400, **observed)
    assert client.get(base + "/search-lessons", params=scope).json()["items"] == []
    assert "suggestion" not in call("status")
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()
        assert "/find" not in db.execute("SELECT data FROM search_lessons").fetchone()[0]
    saved = call("save", revision=0, rule=candidate)
    assert saved["passes"] == 0
    call("begin", revision=1, mode="search", keyword="新词", code=400)
    call("probe", code=400, **{**probe, "revision": 1})
    trial = call("begin", revision=1, mode="trial", keyword="新词")
    call("suggest", code=400, **{**observed, "revision": 1, "attempt": trial["attempt"]})
    assert call("finish", revision=1, attempt=trial["attempt"], ids=["valid"])["passes"] == 1


def test_discovery_is_bounded_to_a_foreground_get_and_rejects_stale_proposals(lesson):
    call, directory, context, client, base, _ = lesson
    entry = {"path": "/search", "parameter": "q"}
    probe = {"revision": 0, "keyword": "test", "entry": entry}
    for fields in ({"entry": None}, {"keyword": "a&post=1"}, {"entry": {**entry, "method": "post"}},
                   {"entry": {**entry, "path": "/login"}}, {"entry": {**entry, "parameter": "password"}},
                   {"entry": {**entry, "path": "https://other.example/search"}}, {"worker": "unknown"},
                   {"entry": RULE}, {"revision": False}):
        call("probe", code=400, **{**probe, **fields})
    first = call("probe", **probe)["attempt"]
    with directory.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    body = {"worker": context["worker"], "account_id": context["account"], "read_protocol": 2, "busy": True}
    assert client.post(base + "/worker/poll", json=body).json()["read_endpoint"]["generation"] > 1
    call("suggest", revision=0, attempt=first, rule=RULE, count=1, code=400)
    call("cancel", revision=0, attempt=first)
    second = call("probe", **probe)["attempt"]
    call("cancel", revision=0, attempt=first, code=400)
    call("suggest", revision=0, attempt=first, rule=RULE, count=1, code=400)
    assert call("suggest", revision=0, attempt=second, rule=RULE, count=1)["suggestion"]["rule"] == RULE


def _quality(lesson):
    _, _, _, client, base, scope = lesson
    reply = client.get(base + "/search-lessons", params=scope)
    assert reply.status_code == 200, reply.text
    item, = reply.json()["items"]
    return item.get("quality", {})


def test_quality_separates_trial_search_and_unconfirmed_work_without_replaying(lesson):
    import json

    call, directory, _, _, _, _ = lesson
    saved = call("save", revision=0, rule=RULE)
    assert not _quality(lesson)
    call("begin", revision=1, mode="search", keyword="手冲", code=400)
    assert not _quality(lesson)
    first = call("begin", revision=1, mode="trial", keyword="测试")["attempt"]
    live = _quality(lesson)["trial"]
    assert live["started"] == live["running"] == 1 and live["success"] == 0
    call("finish", revision=1, attempt=first, ids=[], code=400)
    assert _quality(lesson)["trial"]["failed"] == 1
    call("cancel", revision=1, attempt=first, worker="other", code=400)
    call("cancel", revision=1, attempt=first)
    assert _quality(lesson)["trial"]["started"] == 1
    verified = _verify(call, saved)
    revision = verified["revision"]
    assert _quality(lesson)["trial"]["success"] == 2
    for reason in ("paused", "failed", "blocked", "unknown"):
        attempt = call("begin", revision=revision, mode="search", keyword="手冲")["attempt"]
        for invalid in ("success", "takeover", "https://private.example", True):
            call("cancel", revision=revision, attempt=attempt, reason=invalid, code=400)
        call("cancel", revision=revision, attempt=attempt, reason=reason)
        call("cancel", revision=revision, attempt=attempt, reason=reason, code=400)
        call("finish", revision=revision, attempt=attempt, ids=["late"], code=400)
    for ids in ([], ["private_id"]):
        attempt = call("begin", revision=revision, mode="search", keyword="手冲")["attempt"]
        call("finish", revision=revision, attempt=attempt, ids=ids)
        call("finish", revision=revision, attempt=attempt, ids=ids, code=400)
    stats = _quality(lesson)
    assert stats["trial"]["started"] == 3
    assert stats["search"] == {"started": 6, "success": 2, "empty": 1, "paused": 1, "blocked": 1,
                               "unknown": 1, "running": 0, "failed": 1, "takeover": 0}
    assert call("status")["revision"] == revision
    assert all(token not in json.dumps(stats, ensure_ascii=False) for token in (attempt, "private_id", "手冲", "foreground"))
    with directory.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()


def test_expiry_and_reconnect_are_unknown_once_even_when_version_is_replaced(lesson):
    call, directory, context, client, base, _ = lesson
    verified = _verify(call, call("save", revision=0, rule=RULE))
    revision = verified["revision"]
    key = call("begin", revision=revision, mode="search", keyword="红茶")["attempt"]
    with directory.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    assert _quality(lesson)["search"]["unknown"] == 1
    poll = {"worker": context["worker"], "account_id": context["account"], "read_protocol": 2, "busy": True}
    client.post(base + "/worker/poll", json=poll).raise_for_status()
    call("cancel", revision=revision, attempt=key, reason="paused")
    assert _quality(lesson)["search"]["paused"] == 0
    expired = call("begin", revision=revision, mode="search", keyword="红茶")["attempt"]
    with directory.connection() as db:
        db.execute("UPDATE account_leases SET expires=0")
    assert _quality(lesson)["search"]["unknown"] == 2
    newer = call("begin", revision=revision, mode="search", keyword="绿茶")["attempt"]
    call("cancel", revision=revision, attempt=expired, reason="failed", code=400)
    assert _quality(lesson)["search"]["running"] == 1
    call("drift", revision=revision, attempt=newer, reason="target")
    assert _quality(lesson)["search"]["failed"] == 1
    after = call("replace", revision=revision + 1, rule={**RULE, "layout": "list"})
    assert _quality(lesson) == {}
    previous = call("history")["history"][0]["quality"]
    assert previous["search"]["started"] == 3 and previous["search"]["unknown"] == 2
    assert previous["search"]["failed"] == 1 and previous["search"]["running"] == 0
    trial = call("begin", revision=after["revision"], mode="trial", keyword="绿茶")["attempt"]
    with directory.connection() as db:
        db.execute("UPDATE account_leases SET expires=0")
    call("restore", revision=after["revision"], version=1)
    history = call("history")["history"]
    assert history[0]["quality"]["trial"]["unknown"] == 1 and history[1]["quality"] == previous
    assert _quality(lesson) == {}
    call("cancel", revision=after["revision"], attempt=trial, reason="paused", code=400)


def test_account_takeover_settles_only_its_lesson_and_does_not_credit_a_late_finish(lesson):
    from plugins.operations import readiness

    call, directory, context, client, base, _ = lesson
    call("save", revision=0, rule=RULE)
    key = call("begin", revision=1, mode="trial", keyword="茶")["attempt"]
    store = directory.store()
    assert readiness.takeover(store, "human", True, only_if_idle=True)["needs_confirmation"]
    assert _quality(lesson)["trial"]["running"] == 1
    readiness.takeover(store, "human", True)
    readiness.takeover(store, "human", False)
    poll = {"worker": context["worker"], "account_id": context["account"], "read_protocol": 2, "busy": True}
    client.post(base + "/worker/poll", json=poll).raise_for_status()
    call("finish", revision=1, attempt=key, ids=["late"], code=400)
    current = call("begin", revision=1, mode="trial", keyword="茶")["attempt"]
    assert _quality(lesson)["trial"]["takeover"] == 1
    call("cancel", revision=1, attempt=current)
    stats = _quality(lesson)["trial"]
    assert stats["unknown"] == 1 and stats["started"] == 2 and stats["success"] == 0
