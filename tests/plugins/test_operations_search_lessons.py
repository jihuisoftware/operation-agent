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

        def call(action, *, code=200, params=None, advance=True, **kwargs):
            if action in ("begin", "probe", "save", "replace", "restore") and "session" not in kwargs:
                current = client.post(base + "/search-lesson", params=scope if params is None else params,
                                      json={**context, "action": "status"})
                kwargs["session"] = current.json().get("session", "")
            if action in ("begin", "probe"):
                kwargs.setdefault("guard_version", 1)
            reply = client.post(base + "/search-lesson", params=scope if params is None else params,
                                json={**context, "action": action, **kwargs})
            assert reply.status_code == code, reply.text
            result = reply.json()
            if code == 200 and advance and action in ("begin", "probe"):
                for phase in ("navigate", "observe"):
                    call("gate", params=params, phase=phase, revision=kwargs["revision"], attempt=result["attempt"])
            return result

        yield call, Workspaces(), context, client, base, scope


RULE = {"path": "/search", "parameter": "q", "layout": "article"}


def test_localized_routes_are_exact_and_language_switch_requires_revalidation(lesson):
    call, *_ = lesson
    for path in ("/dm/search", "/ja/publish", "/zh-CN/../search", "/ja/%2fsearch", "/ja/search?send=1",
                 "/ja/search/private", "/ja/ja/search", "//ja/search"):
        call("save", revision=0, rule={**RULE, "path": path}, code=400)
    japanese = {**RULE, "path": "/ja/search"}
    call("save", revision=0, rule=japanese)
    first = call("begin", revision=1, mode="trial", keyword="コーヒー")
    call("finish", revision=1, attempt=first["attempt"], ids=["post_a"])
    second = call("begin", revision=2, mode="trial", keyword="緑茶")
    verified = call("finish", revision=2, attempt=second["attempt"], ids=["post_b"])
    assert verified["passes"] == 2
    korean = {**RULE, "path": "/ko/find"}
    current = call("replace", revision=verified["revision"], rule=korean)
    assert current["passes"] == 0 and current["rule"] == korean
    call("begin", revision=current["revision"], mode="search", keyword="커피", code=400)
    back = call("restore", revision=current["revision"], version=1)
    assert back["passes"] == 0 and back["rule"] == japanese


@pytest.mark.parametrize("path", ["/forum/search", "/ja/community/posts/find", "/en-US/docs/search/",
                                  "/library/guides/search/results"])
def test_collection_rules_bind_the_full_public_directory_through_probe_and_restore(lesson, path):
    call, *_ = lesson
    entry = {"path": path, "parameter": "q"}
    rule = {**entry, "layout": "list"}
    probe = call("probe", revision=0, keyword="公开资料", entry=entry)
    reply = {"revision": 0, "attempt": probe["attempt"], "count": 1}
    call("suggest", **reply, rule={**rule, "path": "/search"}, code=400)
    assert call("suggest", **reply, rule=rule)["suggestion"]["rule"] == rule
    verified = _verify(call, call("save", revision=0, rule=rule))
    changed = call("replace", revision=verified["revision"], rule={**rule, "path": "/blog/search"})
    assert changed["passes"] == 0
    restored = call("restore", revision=changed["revision"], version=1)
    assert restored["passes"] == 0 and restored["rule"] == rule


@pytest.mark.parametrize("path", ["/", "/ja/", "/zh-CN/"])
def test_home_search_requires_the_single_search_field_and_explicit_results_even_after_restore(lesson, path):
    call, *_ = lesson
    entry = {"path": path, "parameter": "s"}
    rule = {**entry, "layout": "region-list"}
    for invalid in ({**entry, "parameter": "q"}, {"path": "/home", "parameter": "s"},
                    {"path": "/account/", "parameter": "s"}, {"path": "/ja", "parameter": "s"}):
        call("probe", revision=0, keyword="普通词", entry=invalid, code=400)
        call("save", revision=0, rule={**invalid, "layout": "region-list"}, code=400)
    for layout in ("article", "list"):
        call("save", revision=0, rule={**entry, "layout": layout}, code=400)
    permit = call("probe", revision=0, keyword="普通词", entry=entry)
    reply = dict(revision=0, attempt=permit["attempt"], count=1)
    call("suggest", **reply, rule={**entry, "layout": "list"}, code=400)
    assert call("suggest", **reply, rule=rule)["suggestion"]["rule"] == rule
    saved = _verify(call, call("save", revision=0, rule=rule))
    changed = call("replace", revision=saved["revision"], rule=RULE)
    restored = call("restore", revision=changed["revision"], version=1)
    assert restored["rule"] == rule and restored["passes"] == 0


def test_public_directory_never_interprets_an_unknown_segment_as_a_search_permission(lesson):
    call, *_ = lesson
    for path in ("/forum/login/search", "/payment/search", "/en/account/search", "/forum/send",
                 "/en/../docs/search", "/forum/%2Fsearch", "/docs//search", "/forum/search?submit=1",
                 "/forum/posts/search#pay", "/forum/posts/messages/search", "/docs/docs/search",
                 "/posts/blog/search", "/forum/s", "/forum/results", "/ja/ja/docs/search",
                 "/forum/search\n", "/forum/secret123/search"):
        entry = {"path": path, "parameter": "q"}
        call("probe", revision=0, keyword="普通词", entry=entry, code=400)
        call("save", revision=0, rule={**entry, "layout": "list"}, code=400)
    assert call("status")["revision"] == 0


def test_accents_use_a_single_trial_identity_without_admitting_url_or_control_syntax(lesson):
    call, *_ = lesson
    call("save", revision=0, rule=RULE)
    for invalid in ("café&post", "a\u202eb", "كتاب?token", "珈琲\u200b", "a\n私信", "咖啡÷测试"):
        call("begin", revision=1, mode="trial", keyword=invalid, code=400)
    first = call("begin", revision=1, mode="trial", keyword="Café")
    call("finish", revision=1, attempt=first["attempt"], ids=["post_a"])
    call("begin", revision=2, mode="trial", keyword="cafe\u0301", code=400)
    second = call("begin", revision=2, mode="trial", keyword="차")
    assert call("finish", revision=2, attempt=second["attempt"], ids=["post_b"])["passes"] == 2


def test_user_demonstration_needs_two_independent_trials_before_one_off_search(lesson):
    call, directory, _, _, _, _ = lesson
    status = call("status")
    assert len(status.pop("session")) == 64
    assert status == {"origin": "https://public.example.org", "revision": 0, "rule": None, "passes": 0}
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
    assert {**disabled, "session": saved["session"]} == call("status")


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


def test_returning_to_the_previous_topic_does_not_reactivate_an_interrupted_trial(lesson):
    call, directory, _, client, base, scope = lesson
    other = directory.create("第二主题", business=scope["business_id"])
    call("save", revision=0, rule=RULE)
    token = call("begin", revision=1, keyword="手冲", mode="trial")["attempt"]
    for selected in (other, scope):
        assert client.put(base + "/selection", json=selected).status_code == 200
    call("finish", revision=1, attempt=token, ids=["item_1"], code=400)
    assert call("status")["passes"] == 0
    assert _quality(lesson)["trial"]["unknown"] == 1
    next_attempt = call("begin", revision=1, keyword="手冲", mode="trial")
    assert next_attempt["attempt"] != token


@pytest.mark.parametrize("change", ["other-window", "away-and-back", "reconnected"])
def test_confirmation_from_an_old_panel_cannot_start_a_fresh_attempt(lesson, change):
    call, directory, context, client, base, scope = lesson
    saved = call("save", revision=0, rule=RULE)
    key = saved["session"]
    worker = context["worker"]
    if change == "away-and-back":
        other = directory.create("另一主题", business=scope["business_id"])
        for selected in (other, scope):
            client.put(base + "/selection", json=selected).raise_for_status()
    else:
        if change == "other-window":
            worker = "another"
        else:
            with directory.connection() as db:
                db.execute("UPDATE read_endpoints SET seen=0")
        client.post(base + "/worker/poll", json={"worker": worker, "account_id": context["account"],
                                                 "read_protocol": 2, "busy": True}).raise_for_status()
    for action, fields in (("begin", {"mode": "trial", "keyword": "公开测试"}), ("replace", {"rule": RULE})):
        call(action, revision=1, session=key, worker=worker, code=400, **fields)
    latest = call("status", worker=worker)
    assert latest["session"] != key
    new = call("begin", worker=worker, session=latest["session"], advance=False,
               revision=1, mode="trial", keyword="公开测试")
    call("cancel", worker=worker, revision=1, attempt=new["attempt"])


def _verify(call, rule):
    for term, ids in (("花茶", ["tea_123"]), ("手冲", ["coffee_456"])):
        revision = rule["revision"]
        attempt = call("begin", revision=revision, mode="trial", keyword=term)["attempt"]
        rule = call("finish", revision=revision, attempt=attempt, ids=ids)
    return rule


@pytest.mark.parametrize("layout", [
    "region-list", "region-article", "heading-list", "heading-article",
    "articles-list", "posts-article", "notes-list", "articles-article", "posts-list", "notes-article",
])
def test_result_region_survives_rule_history_but_never_restores_a_read_grant(lesson, layout):
    call, *_ = lesson
    rule = {**RULE, "layout": layout}
    call("save", revision=0, rule={**rule, "selector": "#arbitrary"}, code=400)
    call("save", revision=0, rule={**rule, "layout": "region-anything"}, code=400)
    call("save", revision=0, rule={**rule, "layout": "recommended-list"}, code=400)
    verified = _verify(call, call("save", revision=0, rule=rule))
    assert verified["rule"] == rule and verified["passes"] == 2
    changed = call("replace", revision=verified["revision"], rule=RULE)
    assert changed["passes"] == 0
    assert call("history")["history"][0]["rule"] == rule
    restored = call("restore", revision=changed["revision"], version=1)
    assert restored["rule"] == rule and restored["passes"] == 0
    call("begin", revision=restored["revision"], mode="search", keyword="茶", code=400)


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
    assert set(item) == {"site", "passes", "version", "verified_at", "template", "quality", "revision"}
    assert item["revision"] == saved["revision"]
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


def access(lesson, action, revision, *, code=200, **overrides):
    _, _, context, client, base, scope = lesson
    request = {key: context[key] for key in ("account", "epoch", "site")}
    request.update(action=action, revision=revision, version=1)
    result = client.post(base + "/search-lessons", params=scope, json={**request, **overrides})
    assert result.status_code == code, result.text
    return result.json()


@pytest.mark.parametrize("phase", ["navigate", "observe"])
def test_catalog_pause_revokes_the_live_phase_without_losing_prior_validation(lesson, phase):
    call, directory, _, client, base, scope = lesson
    verified = _verify(call, call("save", revision=0, rule=RULE))
    revision = verified["revision"]
    old = call("begin", revision=revision, mode="search", keyword="红茶", advance=False)
    attempt = old["attempt"]
    if phase == "observe":
        call("gate", phase="navigate", revision=revision, attempt=attempt)
    for wrong in ({"epoch": 0}, {"account": "other"}, {"version": False}, {"version": 7}, {"worker": "other"}):
        access(lesson, "pause", revision, code=400, **wrong)
    stopped = access(lesson, "pause", revision)
    assert stopped["paused"] and stopped["passes"] == 2
    assert stopped["quality"]["search"]["paused"] == 1
    assert stopped["quality"]["search"]["running"] == 0
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert client.get(base + "/search-lessons", params=scope).json()["items"] == [stopped]
    call("gate", phase=phase, revision=revision, attempt=attempt, code=400)
    call("finish", revision=revision, attempt=attempt, ids=["old"], code=400)
    call("begin", revision=stopped["revision"], mode="search", keyword="绿茶", code=400)
    call("replace", revision=stopped["revision"], rule=RULE, code=400)
    access(lesson, "resume", revision, code=400)
    restored = access(lesson, "resume", stopped["revision"])
    assert not restored.get("paused") and restored["passes"] == 2 and restored["version"] == 1
    assert restored["quality"] == stopped["quality"]
    call("gate", phase=phase, revision=restored["revision"], attempt=attempt, code=400)
    fresh = call("begin", revision=restored["revision"], mode="search", keyword="绿茶")
    call("cancel", revision=revision, attempt=attempt, code=400)
    call("finish", revision=restored["revision"], attempt=fresh["attempt"], ids=["new"])
    assert _quality(lesson)["search"]["success"] == 1


@pytest.mark.parametrize("probe", [False, True])
def test_phase_order_is_single_use_and_required_before_reading(lesson, probe):
    import time

    call, _, context, client, base, scope = lesson
    if not probe:
        call("save", revision=0, rule=RULE)
    revision = 0 if probe else 1
    action = "probe" if probe else "begin"
    args = {"entry": {"path": "/search", "parameter": "q"}} if probe else {"mode": "trial"}
    args.update(revision=revision, keyword="茶")
    assert client.post(base + "/search-lesson", params=scope, json={**context, **args, "action": action}).status_code == 400
    call(action, guard_version=True, code=400, **args)
    begin = call(action, advance=False, **args)
    assert begin["guard_version"] == 1
    fields = dict(revision=revision, attempt=begin["attempt"])
    final = "suggest" if probe else "finish"
    result = dict(rule=RULE, count=1) if probe else dict(ids=["post_1"])
    call(final, **fields, **result, code=400)
    call("gate", **fields, phase="observe", code=400)
    for phase in ("navigate", "observe"):
        call("gate", **fields, phase=phase, worker="wrong", code=400)
        call("gate", **fields, phase=phase, command="submit", code=400)
        accepted = call("gate", **fields, phase=phase)
        assert accepted["phase"] == phase and accepted["attempt"] == fields["attempt"]
        assert time.time() < accepted["expires"] <= time.time() + 5
        call("gate", **fields, phase=phase, code=400)
        if phase == "navigate":
            call(final, **fields, **result, code=400)
    call(final, **fields, **result)
    call("gate", **fields, phase="observe", code=400)


@pytest.mark.parametrize("probe", [False, True])
def test_loading_check_is_optional_single_use_and_does_not_authorize_data_or_navigation(lesson, probe):
    call, *_ = lesson
    if not probe:
        call("save", revision=0, rule=RULE)
    revision = 0 if probe else 1
    params = {"entry": {"path": "/search", "parameter": "q"}} if probe else {"mode": "trial"}
    permit = call("probe" if probe else "begin", revision=revision, keyword="春茶", advance=False, **params)
    fields = {"revision": revision, "attempt": permit["attempt"]}
    assert permit["wait_for_results"] is True
    call("gate", **fields, phase="ready", code=400)
    call("gate", **fields, phase="navigate")
    call("gate", **fields, phase="ready", worker="other", code=400)
    assert call("gate", **fields, phase="ready")["phase"] == "ready"
    for phase in ("ready", "navigate"):
        call("gate", **fields, phase=phase, code=400)
    end = "suggest" if probe else "finish"
    result = {"rule": RULE, "count": 1} if probe else {"ids": ["post_tea"]}
    call(end, **fields, **result, code=400)
    call("gate", **fields, phase="observe")
    call("gate", **fields, phase="ready", code=400)
    call(end, **fields, **result)


def test_reconnected_worker_must_not_continue_an_old_permit(lesson):
    call, directory, context, client, base, _ = lesson
    call("save", revision=0, rule=RULE)
    attempt = call("begin", revision=1, mode="trial", keyword="红茶", advance=False)["attempt"]
    call("gate", revision=1, attempt=attempt, phase="navigate")
    with directory.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    poll = {"worker": context["worker"], "account_id": context["account"], "read_protocol": 2, "busy": True}
    assert client.post(base + "/worker/poll", json=poll).json()["read_endpoint"]["generation"] > 1
    call("gate", revision=1, attempt=attempt, phase="observe", code=400)
    call("cancel", revision=1, attempt=attempt, reason="paused")
    assert _quality(lesson)["trial"]["unknown"] == 1


@pytest.mark.parametrize("reason", ["layout", "method"])
def test_manual_resume_does_not_clear_rule_drift_or_upgrade_permissions(lesson, reason):
    call = lesson[0]
    call("save", revision=0, rule=RULE)
    attempt = call("begin", revision=1, mode="trial", keyword="红茶")["attempt"]
    stopped = call("drift", revision=1, attempt=attempt, reason=reason)
    access(lesson, "resume", stopped["revision"], code=400)
    access(lesson, "pause", stopped["revision"], code=400)
    assert call("status")["blocked"] == reason


def test_identical_account_name_and_worker_in_another_profile_do_not_import_a_confirmation(lesson, tmp_path):
    from plugins.operations import manual_platforms, search_lessons, workspace_broker
    from plugins.operations.workspaces import Workspaces

    call, _, context, _, _, _ = lesson
    original = _verify(call, call("save", revision=0, rule=RULE))
    other = Workspaces(tmp_path / "separate")
    store = other.store()
    account = store.scope["account"]
    page, = manual_platforms.change(other, dict(action="add_platform", name="新站", url=original["origin"] + "/",
                                                account_id=account, business_id=store.scope["business_id"]))["manual_platforms"]
    workspace_broker.poll(other, account, context["worker"], True, read_protocol=2)
    request = dict(site=page["id"], worker=context["worker"], epoch=store.scope["run_epoch"], account=account)
    empty = search_lessons.request(store, dict(**request, action="status"))
    assert not empty["rule"] and empty["session"] != original["session"]
    with pytest.raises(ValueError, match="学习窗口"):
        search_lessons.request(store, dict(**request, action="save", session=original["session"], revision=0, rule=RULE))
    own = search_lessons.request(store, dict(**request, action="save", session=empty["session"], revision=0, rule=RULE))
    assert own["passes"] == 0
    assert not search_lessons.request(store, dict(**request, action="history"))["history"]
    assert call("status")["passes"] == 2


def test_revoked_lease_and_removed_website_reject_both_gate_and_cancellation(lesson):
    call, directory, context, client, base, scope = lesson
    saved = call("save", revision=0, rule=RULE)
    active = call("begin", revision=1, mode="trial", keyword="红茶", advance=False)
    old = dict(attempt=active["attempt"], revision=1)
    call("gate", phase="navigate", **old)
    client.post(base, params=scope, json={"action": "remove_platform", "id": context["site"],
                                         "account_id": context["account"], "business_id": scope["business_id"]}).raise_for_status()
    call("gate", phase="observe", code=400, **old)
    call("cancel", code=400, **old)
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    page, = client.post(base, params=scope, json={"action": "add_platform", "name": "新站", "url": saved["origin"],
                                                 "account_id": context["account"], "business_id": scope["business_id"]}).json()["manual_platforms"]
    assert page["id"] != context["site"]
    call("save", site=page["id"], session=saved["session"], rule=RULE, revision=0, code=400)
    assert call("status", site=page["id"])["rule"] is None


def test_trial_feedback_counts_terminal_causes_once_and_preserves_them_only_for_that_version(lesson):
    call, *_ = lesson
    saved = call("save", revision=0, rule=RULE)
    attempt = call("begin", revision=saved["revision"], mode="trial", keyword="没有")["attempt"]
    empty = call("finish", revision=1, attempt=attempt, ids=[], code=400)
    call("cancel", revision=1, attempt=attempt)
    assert "没有找到结果" in empty["detail"]
    first = call("begin", revision=1, mode="trial", keyword="红茶")["attempt"]
    call("finish", revision=1, attempt=first, ids=["post_one", "post_two"])
    next_attempt = call("begin", revision=2, mode="trial", keyword="绿茶")["attempt"]
    duplicate = call("finish", revision=2, attempt=next_attempt, ids=["post_two", "post_one"], code=400)
    assert "与第一次相同" in duplicate["detail"]
    call("finish", revision=2, attempt=next_attempt, ids=["post_other"], code=400)
    call("cancel", revision=2, attempt=next_attempt)
    interrupted = call("begin", revision=2, mode="trial", keyword="花茶")["attempt"]
    call("cancel", revision=2, attempt=interrupted, reason="failed")
    trial = _quality(lesson)["trial"]
    assert (trial["started"], trial["success"], trial["failed"], trial["empty"]) == (4, 1, 3, 0)
    assert trial["no_results"] == trial["same_results"] == 1
    assert call("status")["passes"] == 1
    call("replace", revision=2, rule={**RULE, "layout": "region-list"})
    assert not _quality(lesson)
    previous = call("history")["history"][0]
    assert previous["quality"]["trial"] == trial
    assert all(word not in str(previous) for word in ("红茶", "绿茶", "post_one", "post_two", next_attempt))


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
    call("cancel", revision=1, attempt=first, reason="no_results", code=400)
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
    assert stats["trial"]["no_results"] == 1 and "same_results" not in stats["trial"]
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
