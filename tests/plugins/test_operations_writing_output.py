"""One bounded correction for malformed outlines and independent text reviews."""
import json

import pytest

from plugins.operations import content, content_writer, review_retries
from plugins.operations.model_errors import ModelOutputError
from plugins.operations.outcomes import StageSkipped
from tests.plugins.operations_support import editorial_outline
from tests.plugins.test_operations_content_session import record_sessions
from tests.plugins.test_operations_content_writer import draft, response, setup


def test_long_outline_keeps_four_distinct_supported_points():
    value = editorial_outline({"sources": [{"id": "source"}]})
    point, = value["points"]
    value["points"] = [{"claim": "无来源"}, {**point, "source_ids": ["foreign"]},
                       *({**point, "claim": str(i)} for i in [1, 1, 2, 3, 4, 5])]
    outline = content_writer.checked_outline(value, {"source"})
    assert [p["claim"] for p in outline["points"]] == ["1", "2", "3", "4"]
    assert all(p["source_ids"] == ["source"] for p in outline["points"])


def test_outline_correction_reuses_session_and_restores_draft_tools(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    sessions = record_sessions(monkeypatch, [{"points": "异常", "api_key": "never-save-me"}, "plan", draft()])
    content.produce_content(store, policy, day, 1)
    agent, = sessions
    turns = [data for data, _ in agent.turns]
    assert [data["writing_stage"] for data in turns] == ["writing_outline", "writing_outline", "writing_draft"]
    assert "points" in turns[1]["stage_instruction"]
    assert turns[1]["sources"] == [{"id": s["id"]} for s in turns[0]["sources"]]
    assert agent.max_iterations == 3
    assert len(store.objects("writing_outline")) == len(store.objects("content")) == 1
    with store.connection() as db:
        row, = db.execute("SELECT data FROM events WHERE kind='writing_output_error'")
        assert "never-save-me" not in row[0]
        assert "异常" in json.loads(row[0])["raw_response"]
        assert db.execute("SELECT count(*) FROM model_budget_usage").fetchone()[0] == 3


@pytest.mark.parametrize("gap", [False, True])
def test_invalid_outline_never_reaches_drafting(tmp_path, monkeypatch, gap):
    store, policy, day = setup(tmp_path, monkeypatch)
    invalid = editorial_outline({"sources": [{"id": "foreign"}]})
    answers = [{"points": [], "gap": "缺少原文"}] if gap else [{}, invalid]
    sessions = record_sessions(monkeypatch, answers)
    with pytest.raises(StageSkipped if gap else ModelOutputError, match="缺少原文" if gap else "来源"):
        content.produce_content(store, policy, day, 1)
    assert len(sessions[0].turns) == len(answers)
    assert not store.objects("content") and not store.objects("writing_outline")


def test_no_outline_retry_when_call_budget_is_spent(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    store.run_options = {"model_calls": 1}
    sessions = record_sessions(monkeypatch, [{}])
    with pytest.raises(ModelOutputError, match="points"):
        content.produce_content(store, policy, day, 1)
    assert len(sessions[0].turns) == 1


def test_idle_retry_cannot_request_another_review(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    row = {**draft(), "day": day, "id": "article", "automatic_review": {"retry_pending": True}}
    calls = []

    def provider(**kwargs):
        calls.append(kwargs)
        return response({"pass": "true"})

    monkeypatch.setattr("agent.auxiliary_client.call_llm", provider)
    with pytest.raises(ModelOutputError, match="明确"):
        content.check_content(store, policy, day, 1, row, store.objects("source"))
    assert len(calls) == 1 and not store.objects("check")


@pytest.mark.parametrize("second", [None, {"pass": True, "issues": [{"message": "缺少来源"}]}, {"pass": True}])
def test_malformed_review_rechecks_only_original_manuscript_once(tmp_path, monkeypatch, second):
    store, policy, day = setup(tmp_path, monkeypatch)
    store.daily_writing = True
    row = {**draft(), "day": day, "id": "article", "review_pending": True, "version": 1, "review_policy_revision": 1}
    store.put("content", row, row["id"])
    calls = []

    def provider(**kwargs):
        calls.append(json.loads(kwargs["messages"][1]["content"]))
        if len(calls) == 2 and second:
            return response(second)
        broken = response({})
        broken.choices[0].message.content = '{"pass":true,"issues":[]'
        return broken

    monkeypatch.setattr("agent.auxiliary_client.call_llm", provider)
    if second:
        result = content.check_content(store, policy, day, 1, row, store.objects("source"))
        assert result["pass"] is (not second.get("issues"))
    else:
        with pytest.raises(ModelOutputError) as error:
            content.check_content(store, policy, day, 1, row, store.objects("source"))
        decision = {"operating_version": 1, "policy_revision": 1}
        review_retries.enqueue(store, row, decision, error.value)
        assert not decision.get("retry_pending")
        assert not store.objects("check")
    assert len(calls) == 2 and calls[0]["content"] == calls[1]["content"]
    assert not store.objects("content_release")
