"""T16: frozen model inputs never extend live authority."""
from contextlib import closing
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from plugins.operations import agent_tools, model, model_auth, writing_agent
from plugins.operations.model_errors import ModelServiceUnavailable
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins.test_operations_principal_ledger import login, setup
from plugins.operations.workspaces import Workspaces


def candidates():
    return {"candidates": [{"id": "one", "title": "原账号资料"}]}


def access_for(store, policy, day, account=None):
    access = agent_tools.AgentTools(store, policy, day, "comment", account=account)
    access.begin(json.dumps(candidates()), SimpleNamespace(_api_call_count=1, max_iterations=3))
    return access


def note(access):
    return json.loads(access.dispatch("ops_note_detail", {"id": "one"}))


def test_reenabling_an_identical_policy_never_reactivates_old_tools(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    access = access_for(store, policy, day)
    assert note(access)["title"] == "原账号资料"
    store.configure({**policy, "paused": True}, 1)
    store.configure(policy, 2)
    assert "error" in note(access)
    assert note(access_for(store, policy, day))["title"] == "原账号资料"


def test_changed_login_cannot_recover_an_old_candidate_by_switching_back(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces())
    policy = store.policy()[1]
    access = access_for(store, policy, "2026-12-20", "me")
    assert note(access)["title"] == "原账号资料"
    login(store, "changed")
    login(store, "me")
    assert "error" in note(access)
    assert note(access_for(store, policy, "2026-12-20", "me"))["title"] == "原账号资料"


def test_released_session_denies_captured_callbacks(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    access = access_for(store, policy, day)
    session = writing_agent.TextSession(access)
    handler = access.dispatch
    session.close()
    assert "error" in json.loads(handler("ops_note_detail", {"id": "one"}))


def test_same_login_refresh_survives_but_logout_invalidates_a_comment_turn(tmp_path, monkeypatch):
    from plugins.operations.login_status import observe
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces())
    access = access_for(store, store.policy()[1], "2026-12-20", "me")
    login(store)
    assert note(access)["title"] == "原账号资料"
    observe(store, {"platform": "xiaohongshu", "state": "logged_out", "worker": "web"})
    login(store)
    assert "error" in note(access)


def test_a_profile_mismatch_permanently_retires_the_old_session(tmp_path, monkeypatch):
    from hermes_constants import set_hermes_home_override, reset_hermes_home_override
    store, policy, day = configured(tmp_path, monkeypatch)
    access = access_for(store, policy, day)
    override = set_hermes_home_override(tmp_path / "other")
    try:
        assert "error" in note(access)
    finally:
        reset_hermes_home_override(override)
    assert "error" in note(access)


def test_tool_updates_take_effect_only_in_a_new_session(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    access = access_for(store, policy, day)
    _, properties, _ = agent_tools.TOOLS["ops_note_detail"]
    monkeypatch.setitem(agent_tools.TOOLS, "ops_note_detail",
                        ("新技能", properties, lambda *_: {"title": "新技能资料"}))
    assert note(access)["title"] == "原账号资料"
    assert note(access_for(store, policy, day))["title"] == "新技能资料"


def test_an_inflight_tool_discards_a_result_after_revocation(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    description, properties, _ = agent_tools.TOOLS["ops_note_detail"]

    def delayed(_access, _args):
        store.configure({**policy, "paused": True}, 1)
        return {"title": "不得交给模型"}

    monkeypatch.setitem(agent_tools.TOOLS, "ops_note_detail", (description, properties, delayed))
    result = note(access_for(store, policy, day))
    assert "error" in result and "不得交给模型" not in str(result)


def test_a_stale_turn_never_reserves_or_calls_the_model_again(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    requests = record_agent_requests(monkeypatch, lambda _: {"ok": True},
                                     expected_tools=agent_tools.ROLES["content"])
    access = agent_tools.AgentTools(store, policy, day, "content")
    with closing(writing_agent.TextSession(access)) as session:
        model.generate(store, policy, day, "核对", {"step": 1}, completion=session)
        store.configure({**policy, "paused": True}, 1)
        store.configure(policy, 2)
        with pytest.raises(ValueError):
            model.generate(store, policy, day, "核对", {"step": 2}, completion=session)
    assert len(requests) == 1
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM model_budget_usage").fetchone()[0] == 1


def test_a_model_change_waits_for_a_new_session_but_old_route_revocation_is_live(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    route = ["first"]
    requests = record_agent_requests(monkeypatch, lambda _: {"ok": True},
                                     expected_tools=agent_tools.ROLES["content"])
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"model": {"default": route[0]}})
    monkeypatch.setattr(model_auth, "route_key", lambda _: route[0])

    def session():
        return writing_agent.TextSession(agent_tools.AgentTools(store, policy, day, "content"))

    with closing(session()) as old:
        model.generate(store, policy, day, "核对", {"step": 1}, completion=old)
        original_tools = deepcopy(old.agent.tools)
        route[0] = "second"
        model.generate(store, policy, day, "核对", {"step": 2}, completion=old)
        assert old.agent.model == "first"
        assert old.agent.tools == original_tools
        assert requests[1][:len(requests[0])] == requests[0]
        model_auth.block(store, "text", ("first", ""))
        with pytest.raises(ModelServiceUnavailable):
            model.generate(store, policy, day, "核对", {"step": 3}, completion=old)
    with closing(session()) as new:
        model.generate(store, policy, day, "核对", {"step": 4}, completion=new)
        assert new.agent.model == "second"
    assert len(requests) == 3
