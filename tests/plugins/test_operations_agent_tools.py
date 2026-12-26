"""Exercise native tool calls through a real agent with no model or external network."""

import json
from functools import partial

import pytest

from plugins.operations import content
from tests.plugins.operations_support import editorial_outline, record_agent_requests
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins.test_operations_content_writer import draft


@pytest.mark.parametrize("other_store", [True, False])
def test_one_shot_turn_rejects_mismatched_owner_or_day_before_reservation(tmp_path, monkeypatch, other_store):
    from plugins.operations import model, writing_agent
    from plugins.operations.agent_tools import AgentTools
    from plugins.operations.store import Store

    store, policy, day = configured(tmp_path, monkeypatch)
    different = Store(tmp_path / "other.db") if other_store else store
    tools = AgentTools(different, policy, day if other_store else "2000-01-01", "content")
    with tools.cleanup, pytest.raises(ValueError, match="当前任务或运营日"):
        model.generate(store, policy, day, "检查同一次请求", {},
                       completion=partial(writing_agent.complete, access=tools))
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM events WHERE kind='model_call'").fetchone()


def test_writing_reads_only_selected_material_through_real_agent(tmp_path, monkeypatch):
    from tools.registry import registry

    store, policy, day = configured(tmp_path, monkeypatch)
    monkeypatch.setattr(content, "check_content", lambda *_: {"pass": True, "reason": "通过"})
    store.run_options = {"model_calls": 4}
    source = store.objects("source")[0]
    store.put("source", {**source, "text": "绝不返回的稿外资料", "visibility": "private"}, "outside")
    calls = []

    def reply(data):
        calls.append(data)
        if len(calls) == 1:
            return ("ops_source_read", {"id": "outside"})
        if len(calls) == 2:
            assert "error" in data and "绝不返回" not in str(data)
            return ("ops_source_read", {"id": source["id"]})
        if len(calls) == 3:
            assert data["text"] == source["text"]
            return editorial_outline(calls[0])
        return draft()

    requests = record_agent_requests(
        monkeypatch, reply, expected_tools={"ops_source_read", "ops_source_search", "ops_published"}
    )
    assert content.produce_content(store, policy, day, 1)["ready"]
    assert len(requests) == 4
    assert [row["role"] for row in requests[2][-4:]] == ["assistant", "tool", "assistant", "tool"]
    assert requests[-1][: len(requests[2])] == requests[2]
    assert "绝不返回" not in json.dumps(requests, ensure_ascii=False)
    assert registry.get_entry("ops_source_read") is None
    from plugins.operations.model_budget import remaining_calls

    assert remaining_calls(store, policy, day) == 0
    from plugins.operations.report_summary import consumption
    from plugins.operations.run_scope import ReportScope, call_count

    scope = ReportScope(store, day)
    assert call_count(scope.events) == 4
    from plugins.operations.run_scope import daily_activity
    with store.connection() as db:
        assert daily_activity(db, day)["roles"] == {"content": 4}
    assert "调用 4 次，已知 Token 120" in "".join(consumption(scope))


def test_comment_agent_can_only_read_its_account_and_candidate(tmp_path, monkeypatch):
    from plugins.operations.comment_generation import generate_proposals

    store, policy, day = configured(tmp_path, monkeypatch)
    with store.connection() as db:
        for key, account, target, state in (
            ("历史评论", "one", "note", "confirmed"),
            ("别的账号", "two", "note", "confirmed"),
            ("别的候选", "one", "other", "confirmed"),
            ("待核对内容", "one", "note", "submitted"),
        ):
            data = {"target": target, "text": key, "account_id": account}
            db.execute(
                "INSERT INTO actions VALUES (?,?,1,'comment',?,?,?,'{}',?)",
                (key, day, key, state, json.dumps(data), day),
            )
    calls = []

    def reply(data):
        calls.append(data)
        if len(calls) == 1:
            return "ops_note_detail", {"id": "other"}
        if len(calls) == 2:
            assert "error" in data
            return "ops_comment_history", {"id": "note"}
        assert data["comments"] == [{"day": day, "text": "历史评论"}]
        return {"actions": []}

    requests = record_agent_requests(
        monkeypatch, reply, expected_tools={"ops_note_detail", "ops_comment_history"}
    )
    result = generate_proposals(
        store, policy, day, "comment", [{"id": "note", "text": "候选"}], account="one"
    )
    assert len(requests) == 3 and result == {"actions": []}
    from plugins.operations.run_scope import daily_activity
    with store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 4
        assert daily_activity(db, day)["roles"] == {"comment": 3}


def test_public_industry_can_only_verify_preconfigured_terms_once(tmp_path, monkeypatch):
    from plugins.operations import analytics, industry
    from plugins.operations.learning import research
    from tests.plugins.operations_support import industry_response
    from tests.plugins.test_operations_incremental_cache import configured as configured_analysis

    store, policy, day = configured_analysis(tmp_path, monkeypatch, count=1)
    policy["modules"]["research"] = True
    policy["keywords"] = ["行业调查"]
    store.configure(policy, 1)
    analytics.analyze(store, policy, day, 2)
    searches = []
    data_seen = []

    def collect(store, policy, day, focus, queries, limit):
        searches.append((queries, limit))

    def reply(data):
        data_seen.append(data)
        if len(data_seen) == 1:
            return "ops_verify_public", {"index": 1}
        if len(data_seen) == 2:
            assert data == {"reference_only": True, "matches": []}
            return "ops_verify_public", {"index": 1}
        assert "error" in data
        return industry_response(data_seen[0])

    monkeypatch.setattr(research, "collect_public", collect)
    record_agent_requests(
        monkeypatch,
        reply,
        expected_tools={
            "ops_source_read",
            "ops_source_search",
            "ops_industry_history",
            "ops_verify_public",
        },
    )
    industry.analyze(store, policy, day, 2)
    assert searches == [(["增量分析 行业调查"], 1)]
    report = store.objects("industry_report")[0]
    assert report["model_calls"] == 3 and report["coverage"]["new_batches"] == 1
    assert report["covered_ids"] == ["source-000"]


def test_revoked_source_and_changed_policy_block_tools(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from plugins.operations.agent_tools import AgentTools
    from plugins.operations.organization import material_id

    store, policy, day = configured(tmp_path, monkeypatch)
    row = store.objects("source")[0]
    access = AgentTools(store, policy, day, "content")
    message = json.dumps({"sources": [{"id": row["id"], "organization_id": material_id(policy, row)}]})
    access.begin(message, SimpleNamespace(_api_call_count=1, max_iterations=3))
    assert row["id"] in access.dispatch("ops_source_search", {"query": "Skill"})
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (row["id"],))
    assert "error" in json.loads(access.dispatch("ops_source_read", {"id": row["id"]}))
    store.configure({**policy, "paused": True}, 1)
    assert "error" in json.loads(access.dispatch("ops_published", {"query": "Skill"}))


def test_overlapping_sessions_use_their_own_candidates_and_release_the_registry(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from types import SimpleNamespace
    from tools.registry import registry, session_tool_scope
    from plugins.operations.agent_tools import AgentTools

    store, policy, day = configured(tmp_path, monkeypatch)
    sessions = [AgentTools(store, policy, day, "comment") for _ in range(2)]
    with ExitStack() as stack:
        for index, access in enumerate(sessions):
            stack.enter_context(access.cleanup)
            access.register()
            access.begin(
                json.dumps({"candidates": [{"id": "same", "title": str(index)}]}),
                SimpleNamespace(_api_call_count=1, max_iterations=3),
            )
        for index, access in enumerate(sessions):
            with session_tool_scope(access.scope):
                result = registry.dispatch("ops_note_detail", {"id": "same"})
                assert json.loads(result)["title"] == str(index)
                assert registry.get_entry("ops_source_read") is None
    for access in sessions:
        assert registry.snapshot_registration("ops_note_detail", scope=access.scope) is None
