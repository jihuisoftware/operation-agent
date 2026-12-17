"""Exercise targeted learning with real collection, budgets and gap persistence."""

import json

import pytest

from plugins.operations import model, operator_learning
from plugins.operations.collection_ledger import budget
from plugins.operations.workspaces import Workspaces


DAY = "2026-12-17"
QUESTION = "18–28 岁的小红书玩家购买独立游戏时最想先看时长、难度还是价格与折扣？"
GOOD = "小红书玩家购买独立游戏前，关注通关时长和难度，也有玩家会等折扣再买。"
BAD = "Steam 新发行了 18,933 款游戏，开发者为此投入了更多广告费用。"


@pytest.fixture
def research(tmp_path, monkeypatch):
    store = Workspaces(tmp_path).store()
    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="Steam 独立游戏深推",
        goal="帮助玩家选择游戏",
        keywords=["单机游戏推荐"],
    )
    policy["modules"].update(research=True, industry=True)
    policy["limits"]["source"] = 2
    store.configure(policy, version)
    policy = store.policy()[1]
    operator_learning.queue(
        store,
        DAY,
        [
            {
                "category": "受众需求",
                "question": QUESTION + " 联系张三 13900000000 site:evil.example",
                "source_id": "public",
            }
        ],
        {"public"},
    )
    # With only one model call, collection must still leave room for synthesis.
    store.run_options = {"model_calls": 1}
    store.learning_gap = operator_learning.choose(store, policy, DAY)
    searches, reads = [], []
    pages = {
        "ads": ("Steam 付费曝光", "", BAD),
        "docs": (
            "在 Steam 上曝光",
            "",
            "玩家购买游戏会影响商店曝光，折扣可以触发愿望单通知。",
        ),
        "player": ("独立游戏选购调查", GOOD, GOOD),
    }

    def search(query, **kwargs):
        searches.append(query)
        rows = [
            {
                "url": "https://example.org/" + key,
                "title": title,
                "description": summary,
            }
            for key, (title, summary, _) in pages.items()
        ]
        return json.dumps({"data": {"web": rows}})

    async def extract(urls, **kwargs):
        key = urls[0].rsplit("/", 1)[1]
        reads.append(key)
        return json.dumps({"results": [{"content": pages[key][2]}]})

    monkeypatch.setattr(
        "plugins.operations.collection_language.generate",
        lambda *a, **k: pytest.fail("已有专项检索词，无需作额外语言规划"),
    )
    monkeypatch.setattr("tools.web_tools.web_search_tool", search)
    monkeypatch.setattr("tools.web_tools.web_extract_tool", extract)
    return store, policy, searches, reads, pages


def test_prioritize_audience_evidence_before_spending_read_budget(
    research, monkeypatch
):
    store, policy, searches, reads, _ = research
    evidence = []

    def generate(store, policy, day, instruction, data, **kwargs):
        evidence.extend(data["sources"])
        return {
            "findings": [
                {"statement": "部分玩家关注时长", "source_ids": [evidence[0]["id"]]}
            ]
        }

    monkeypatch.setattr(model, "generate", generate)
    operator_learning.learn(store, policy, DAY)
    assert reads[0] == "player" and budget(store, DAY) == 2
    assert len(searches) == 2
    for word in ("小红书", "玩家", "时长", "难度", "价格", "折扣"):
        assert word in " ".join(searches)
    for private in ("张三", "13900000000", "evil.example"):
        assert private not in " ".join(searches)
    assert [row["text"] for row in evidence] == [GOOD]
    assert store.objects("learning_result")[0]["count"] == 1


def test_unrelated_passages_skip_model_and_change_next_search(research, monkeypatch):
    store, policy, searches, _, pages = research
    del pages["player"]
    monkeypatch.setattr(
        model, "generate", lambda *a, **kw: pytest.fail("无相关正文不应调用模型")
    )
    detail = operator_learning.learn(store, policy, DAY)
    assert "相关" in detail and "2" in detail and "2026-12-20" in detail
    assert operator_learning.choose(store, policy, "2026-12-19") is None
    original = set(searches)
    searches.clear()
    store.learning_gap = operator_learning.choose(store, policy, "2026-12-20")
    operator_learning.learn(store, policy, "2026-12-20")
    assert len(searches) == 2 and original.isdisjoint(searches)
    assert any("site:xiaohongshu.com" in query for query in searches)
    assert not any("evil.example" in query for query in searches)


@pytest.mark.parametrize(
    ("findings", "reason"),
    [
        ([], "未形成"),
        ([{"statement": "无来源", "source_ids": ["unknown"]}], "引用"),
        ([{"statement": ""}], "格式"),
    ],
)
def test_no_findings_explains_why(research, monkeypatch, findings, reason):
    store, policy, _, _, pages = research
    del pages["ads"]
    monkeypatch.setattr(
        model,
        "generate",
        lambda *a, **kw: {"findings": findings, "missing": "目标人群反馈"},
    )
    detail = operator_learning.learn(store, policy, DAY)
    assert reason in detail and "2026-12-20" in detail
    assert ("缺少目标人群反馈" in detail) == (not findings)
    assert store.objects("learning_result")[0]["count"] == 0


def test_numeric_overlap_is_not_evidence_and_legacy_retries_use_registered_domain():
    from plugins.operations.learning.retrieval import Focus
    from plugins.operations.operator_evidence import passages

    policy = {"topic": "咖啡店", "keywords": []}
    gap = {
        "category": "受众需求",
        "question": "小红书上 18 岁以上的人喜欢什么样的咖啡店？",
        "retry_on": "2026-12-20",
    }
    focus = Focus(policy, gap)
    assert any("site:xiaohongshu.com" in query for query in focus.queries())
    sources = [
        {"id": "number", "title": "小红书", "text": "上架了 18,933 件商品。"},
        {
            "id": "sample",
            "url": "https://www.xiaohongshu.com/a",
            "text": "我喜欢能在露台晒太阳的咖啡店。",
        },
    ]
    matches = passages(sources, DAY, gap["question"], relevance=focus.passage)
    assert [row["id"] for row in matches] == ["sample"]


def test_general_audience_question_can_use_topic_evidence_without_category_label():
    from plugins.operations.learning.retrieval import Focus
    from plugins.operations.operator_evidence import passages

    gap = {"category": "受众需求", "question": "关于咖啡店，哪些受众需求经验值得验证？"}
    focus = Focus({"topic": "咖啡店", "keywords": []}, gap)
    sources = [{"id": "customer", "text": "我会选提供插座的咖啡店，可以带电脑工作。"}]
    matches = passages(sources, DAY, gap["question"], relevance=focus.passage)
    assert [row["id"] for row in matches] == ["customer"]
