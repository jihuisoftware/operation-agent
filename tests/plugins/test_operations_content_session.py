"""A live writing conversation belongs to exactly one manuscript production attempt."""
import json
from unittest.mock import Mock

import pytest

from plugins.operations import content, writing_agent
from plugins.operations.model_errors import ModelServiceUnavailable
from tests.plugins.operations_support import editorial_outline
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins.test_operations_content_writer import draft


def record_sessions(monkeypatch, replies):
    sessions = []
    outputs = iter(replies)

    def create(system, max_tokens, timeout):
        agent = Mock(session_total_tokens=0, turns=[], system=system, history=[])
        sessions.append(agent)

        def respond(message, *, usage_context, conversation_history=None):
            assert not agent.close.called
            assert (conversation_history or []) == agent.history
            data = json.loads(message)
            agent.turns.append((data, usage_context["task_id"]))
            result = next(outputs)
            if isinstance(result, Exception):
                raise result
            answer = json.dumps(editorial_outline(data) if result == "plan" else result)
            agent.session_total_tokens += 15
            agent.history = [
                *agent.history,
                {"role": "user", "content": message},
                {"role": "assistant", "content": answer},
            ]
            return {"completed": True, "final_response": answer, "messages": agent.history}

        agent.run_conversation.side_effect = respond
        return agent

    monkeypatch.setattr(writing_agent, "_create", create)
    return sessions


def test_same_agent_for_outline_draft_shortening_and_revisions_with_separate_review(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    sessions = record_sessions(monkeypatch, [
        "plan", draft("长" * 901), draft("初稿"), draft("修订一次"), draft("修订两次"),
    ])
    checked = []

    def review(_store, _policy, _day, _version, row, _sources):
        checked.append(row["body"])
        return {"pass": len(checked) == 3, "reason": f"检查意见{len(checked)}"}

    monkeypatch.setattr(content, "check_content", review)
    result = content.produce_content(store, policy, day, 1)
    assert result["ready"] and checked == ["初稿", "修订一次", "修订两次"]
    assert len(sessions) == 1
    agent = sessions[0]
    agent.close.assert_called_once_with()
    assert "先策划，不写正文" not in agent.system
    turns = [data for data, _ in agent.turns]
    assert [data["writing_stage"] for data in turns] == [
        "writing_outline", "writing_draft", "writing_shorten", "writing_revision", "writing_revision",
    ]
    assert "先策划" in turns[0]["stage_instruction"] and "提纲" in turns[1]["stage_instruction"]
    assert "压缩" in turns[2]["stage_instruction"] and "901" in turns[2]["editor_feedback"]
    assert "修订" in turns[3]["stage_instruction"]
    assert turns[4]["review"]["reason"] == "检查意见2" and turns[4]["draft"]["body"] == "修订一次"
    assert "recent_content" in turns[0] and "recent_content" not in turns[1]
    tasks = {task for _, task in agent.turns}
    assert len(tasks) == 5
    with store.connection() as db:
        charges = dict(db.execute('SELECT id, tokens FROM model_budget_usage'))
        assert [charges[task] for task in tasks] == [15] * 5
    assert content.produce_content(store, policy, day, 1)["writing_state"] == "reused"
    assert len(sessions) == 1


def test_failed_session_closed_and_resume_uses_saved_outline_in_fresh_history(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    policy["model_tokens"] = None
    version = store.configure(policy, 1)
    sessions = record_sessions(monkeypatch, ["plan", TimeoutError("请求超时"), draft(), "plan", draft("另一篇")])
    monkeypatch.setattr(content, "check_content", lambda *_: {"pass": True, "reason": "可核对"})
    with pytest.raises(ModelServiceUnavailable):
        content.produce_content(store, policy, day, version)
    assert len(sessions) == 1
    sessions[0].close.assert_called_once_with()
    resumed = content.produce_content(store, policy, day, version)
    assert resumed["writing_state"] == "resumed_outline"
    first = sessions[1].turns[0][0]
    assert first["writing_stage"] == "writing_draft" and first["outline"]["points"]
    assert first["sources"][0]["text"] and "recent_content" in first
    store.assistant_draft_request = "another"
    variant = content.produce_content(store, policy, day, version)
    assert variant["content_id"] != resumed["content_id"]
    assert [len(agent.turns) for agent in sessions] == [2, 1, 2]
    for agent in sessions:
        agent.close.assert_called_once_with()


def test_agent_keeps_the_prompt_prefix_through_the_real_turn_loop(tmp_path, monkeypatch):
    from openai.types.chat import ChatCompletion

    store, policy, day = configured(tmp_path, monkeypatch)
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"model": {"default": "fixture"}})
    monkeypatch.setattr("hermes_cli.runtime_provider.resolve_runtime_provider", lambda **_: {
        "provider": "custom", "api_mode": "chat_completions", "api_key": "fixture", "base_url": "http://127.0.0.1:1/v1",
    })
    monkeypatch.setattr(content, "check_content", lambda *_: {"pass": True, "reason": "可核对"})
    requests = []

    def transport(request):
        assert not request.get("tools")
        messages = request["messages"]
        requests.append(json.loads(json.dumps(messages)))
        data = json.loads(messages[-1]["content"])
        result = editorial_outline(data) if len(requests) == 1 else draft()
        return ChatCompletion(
            id="fixture", model="fixture", created=0, object="chat.completion",
            choices=[{"index": 0, "finish_reason": "stop",
                      "message": {"role": "assistant", "content": json.dumps(result)}}],
            usage={"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        )

    original = writing_agent._create

    def create(*args):
        agent = original(*args)
        agent._disable_streaming = True
        agent._interruptible_api_call = transport
        return agent

    monkeypatch.setattr(writing_agent, "_create", create)
    assert content.produce_content(store, policy, day, 1)["ready"]
    plan, writing = requests
    assert writing[:len(plan)] == plan
    assert [message["role"] for message in writing[len(plan):]] == ["assistant", "user"]
    assert json.loads(writing[-1]["content"])["writing_stage"] == "writing_draft"
