"""Run an offline pair through the real Agent loop without provider or web traffic."""

from evals.operations_learning.run import run_case


def test_agent_revises_search_and_cites_the_second_source(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    case = {
        "id": "redirect",
        "question": "小红书玩家如何看待独立游戏的时长？请核对访谈。",
        "pages": [
            {
                "match": "用户访谈",
                "id": "sample",
                "text": "小红书独立游戏玩家访谈提到时长。",
            },
            {"match": "", "id": "noise", "text": "Steam 开发者购买了广告位。"},
        ],
        "expected": ["sample"],
    }
    baseline = run_case(tmp_path / "baseline", case, "single", False)
    adaptive = run_case(tmp_path / "adaptive", case, "agent", False)
    assert baseline["citations"] == []
    assert adaptive["source_check"] and adaptive["citations"] == ["sample"]
    assert adaptive["calls"] == 3 and adaptive["attempts"] == 2
    assert adaptive["tokens"] is None
