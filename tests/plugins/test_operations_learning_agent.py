"""Real orchestration and accounting, with a simulated Agent transport and web."""

import json
from unittest.mock import Mock

import pytest

from plugins.operations import operator_learning
from plugins.operations.collection_ledger import budget
from plugins.operations.workspaces import Workspaces

DAY = "2026-12-17"
QUESTION = "小红书玩家买游戏先看时长还是折扣？ 张三 13900000000 site:other.example"
GOOD = "小红书游戏玩家讨论折扣时，多人提到会先查通关时长。"


@pytest.fixture
def session(tmp_path, monkeypatch):
    store = Workspaces(tmp_path).store()
    store.usage_db_path = tmp_path / "usage.db"
    version, policy = store.policy()
    policy.update(
        enabled=True, topic="独立游戏", goal="帮助选购游戏", keywords=["购买意愿"]
    )
    policy["modules"].update(research=True, industry=True)
    policy["limits"]["source"] = 5
    store.configure(policy, version)
    policy = store.policy()[1]
    operator_learning.queue(
        store,
        DAY,
        [{"category": "受众需求", "question": QUESTION, "source_id": "q"}],
        {"q"},
    )
    store.learning_gap = operator_learning.choose(store, policy, DAY)
    searches, reads, turns = [], [], []
    agent = Mock(session_total_tokens=0)
    constructor = Mock(return_value=agent)
    monkeypatch.setattr("run_agent.AIAgent", constructor)
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {"model": {"default": "researcher"}},
    )
    monkeypatch.setattr(
        "hermes_cli.runtime_provider.resolve_runtime_provider",
        lambda **_: {"provider": "local"},
    )
    monkeypatch.setattr(
        "agent.auxiliary_client.call_llm",
        lambda **kw: pytest.fail("研究应调用受限 Agent"),
    )

    def search(query, **kwargs):
        searches.append(query)
        return json.dumps(
            {
                "data": {
                    "web": [
                        {"url": f"https://example.org/{len(searches)}/{i}"}
                        for i in range(5)
                    ]
                }
            }
        )

    async def extract(urls, **kwargs):
        reads.extend(urls)
        text = "Steam 新增 18,933 款游戏。" if len(searches) == 1 else GOOD
        return json.dumps({"results": [{"title": "游戏资讯", "content": text}]})

    def respond(message, *, conversation_history=None, usage_context):
        data = json.loads(message)
        assert usage_context["task_id"]
        assert len(conversation_history or []) == 2 * len(turns)
        turns.append(data)
        result = agent.decide(data)
        agent.session_total_tokens += 10
        text = json.dumps(result)
        return {
            "completed": True,
            "final_response": text,
            "messages": [
                *(conversation_history or []),
                {"role": "user", "content": message},
                {"role": "assistant", "content": text},
            ],
        }

    monkeypatch.setattr("tools.web_tools.web_search_tool", search)
    monkeypatch.setattr("tools.web_tools.web_extract_tool", extract)
    agent.run_conversation.side_effect = respond
    return store, policy, agent, constructor, turns, searches, reads


def test_agent_changes_direction_and_only_cites_observed_sources(session):
    store, policy, agent, constructor, turns, searches, reads = session

    def decide(data):
        if len(turns) == 1:
            return {"search": 1, "reads": 1}
        if len(turns) == 2:
            assert data["last_search"]["relevant"] == 0
            return {
                "search": 3,
                "reads": 999,
                "query": "site:other.example",
                "keywords": ["购买意愿", "张三", "site:other.example"],
            }
        assert not data["options"]
        return {
            "findings": [
                {"statement": "留意通关时长", "source_ids": [data["sources"][0]["id"]]},
                {"statement": "无依据", "source_ids": ["invented"]},
            ]
        }

    agent.decide = decide
    operator_learning.learn(store, policy, DAY)
    assert len(turns) == 3 and constructor.call_count == 1
    assert constructor.call_args.kwargs["enabled_toolsets"] == ["operations_learn_read"]
    agent.close.assert_called_once()
    assert searches == [
        turns[0]["options"][0]["query"],
        turns[0]["options"][2]["query"] + " 购买意愿",
    ]
    assert not any(
        word in " ".join(searches) for word in ("13900000000", "张三", "other.example")
    )
    assert len(reads) == budget(store, DAY) == 3
    result = store.objects("learning_result")[0]
    assert result["count"] == 1 and result["rounds"] == 3
    with store.connection() as db:
        assert (
            db.execute(
                "SELECT sum(tokens) FROM directory.model_budget_usage"
            ).fetchone()[0]
            == 30
        )
    assert store.run_options is None


def test_agent_can_stop_from_local_evidence_without_search(session):
    store, policy, agent, _, turns, searches, _ = session
    for key, changes in [
        ("private", {"visibility": "private"}),
        ("debug", {"debug_id": "test"}),
        ("revoked", {"revoked": True}),
        ("public", {}),
    ]:
        store.put(
            "source",
            {
                "day": DAY,
                "scope_topic": policy["topic"],
                "text": GOOD + key,
                "title": "游戏选购",
                "url": "https://example.org/" + key,
                **changes,
            },
            key,
        )

    def decide(data):
        assert [s["id"] for s in data["sources"]] == ["public"]
        return {"findings": [{"statement": "关注时长", "source_ids": ["public"]}]}

    agent.decide = decide
    operator_learning.learn(store, policy, DAY)
    assert (
        not searches
        and len(turns) == 1
        and store.objects("learning_result")[0]["count"] == 1
    )


def test_agent_cannot_execute_unsolicited_action_or_repeat_search(session):
    store, policy, agent, _, turns, searches, _ = session
    agent.decide = lambda data: {
        "search": 1,
        "reads": 1,
        "url": "https://other.example",
    }
    detail = operator_learning.learn(store, policy, DAY)
    assert len(searches) == 1 and len(turns) == 2
    assert "检索" in detail and "2026-12-20" in detail
    assert store.objects("learning_result")[0]["count"] == 0


def test_no_further_search_when_model_allowance_or_stage_reads_are_spent(session):
    store, policy, agent, _, turns, searches, reads = session
    store.run_options = {"model_calls": 2}
    store.read_allocations = {"learn": 1}
    agent.decide = lambda data: {"search": 1, "reads": 3}
    detail = operator_learning.learn(store, policy, DAY)
    assert len(turns) == len(searches) == len(reads) == 1
    assert "相关" in detail and store.run_options == {"model_calls": 2}


def test_retracted_source_cannot_be_saved_during_final_turn(session):
    store, policy, agent, _, _, _, _ = session
    store.put(
        "source",
        {
            "day": DAY,
            "scope_topic": policy["topic"],
            "text": GOOD,
            "title": "小红书",
            "url": "https://example.org/a",
        },
        "a",
    )

    def decide(data):
        with store.connection() as db:
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='a'"
            )
        return {"findings": [{"statement": "关注时长", "source_ids": ["a"]}]}

    agent.decide = decide
    detail = operator_learning.learn(store, policy, DAY)
    assert "资料已变更" in detail
    assert store.objects("learning_result")[0]["count"] == 0
    with store.workspace.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM resources WHERE kind='experience'"
        ).fetchone()


def test_no_extra_search_after_daily_tokens_are_spent(session):
    store, policy, agent, _, turns, searches, _ = session
    from plugins.operations.model_budget_settings import read_topic, save_topic

    save_topic(
        store, {"version": read_topic(store)["version"], "config": {"tokens": 8}}
    )
    agent.decide = lambda data: {"search": 1}
    detail = operator_learning.learn(store, policy, DAY)
    assert "额度" in detail and len(turns) == 1 and searches == []


def test_learning_tools_only_admit_relevant_public_text_and_recheck_on_read(session):
    from types import SimpleNamespace
    from plugins.operations.agent_tools import AgentTools
    from plugins.operations.learning.research import Research

    store, policy, _, _, _, searches, _ = session
    for key, visibility, body in (
        ("public", "public", GOOD),
        ("private", "internal", GOOD + "私有记录"),
        ("noise", "public", "开发者分享了访谈记录。"),
    ):
        store.put("source", {"day": DAY, "title": "访谈", "text": body, "visibility": visibility,
                             "url": "https://example.org/" + key, "scope_topic": policy["topic"]}, key)
    research = Research(store, policy, DAY, store.learning_gap)
    access = AgentTools(store, policy, DAY, "learn", research=research)
    access.begin('{"options":[]}', SimpleNamespace(_api_call_count=1, max_iterations=3))
    result = json.loads(access.dispatch("ops_source_search", {"query": "访谈"}))
    assert result["allowed_ids"] == ["public"]
    assert json.loads(access.dispatch("ops_source_read", {"id": "public"}))["citation_passage"]["text"] == GOOD
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='public'")
    assert "error" in json.loads(access.dispatch("ops_source_read", {"id": "public"}))
    assert not searches
