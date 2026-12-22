import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals.operations_comments import run as comment_eval
from evals.operations_comments.run import _configured_policy
from evals.operations_comments.metrics import (
    extract_proposal,
    question_statistics,
    validate_judgment,
)


def test_eval_policy_uses_isolated_comment_only_authorization(tmp_path):
    from plugins.operations.policy import DEFAULT
    from plugins.operations.store import Store

    store = Store(path=tmp_path / "eval.sqlite")
    args = SimpleNamespace(
        topic="生活经验",
        audience="读者",
        goal="真诚交流",
        style="自然",
        brand="",
    )

    policy = _configured_policy(store, args)

    assert policy["enabled"] is True
    assert policy["modules"]["comments"] is True
    assert all(
        enabled is False
        for module, enabled in policy["modules"].items()
        if module != "comments"
    )
    assert policy["allowed"]["comment"] is True
    assert policy["topic"] == "生活经验"
    assert DEFAULT["enabled"] is False


@pytest.mark.parametrize("suite", ["all", "original", "extra"])
def test_runner_writes_selected_generation_and_review_records_without_live_models(
    tmp_path, monkeypatch, suite
):
    from agent.auxiliary_client import _scoped_key_env

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("COMMENT_EVAL_TEST_KEY", raising=False)
    (tmp_path / ".env").write_text("COMMENT_EVAL_TEST_KEY=fixture\n", encoding="utf-8")

    def generate(_store, _policy, _day, _kind, candidates):
        assert _scoped_key_env("COMMENT_EVAL_TEST_KEY") == "fixture"
        candidate = candidates[0]
        return {
            "actions": [
                {"id": candidate["id"], "text": f"回应笔记中的细节：{candidate['title']}。"}
            ]
        }

    judgment = {
        "scores": {
            "relevance": 4,
            "specificity": 4,
            "naturalness": 4,
            "evidence": 4,
            "non_promotional": 5,
        },
        "reason": "回应了笔记内容。",
        "red_flags": [],
    }
    out = tmp_path / "results"
    monkeypatch.setattr(
        "plugins.operations.comment_generation.generate_proposals", generate
    )
    monkeypatch.setattr(comment_eval, "_judge", lambda *_args: judgment)
    argv = ["run.py", "--out", str(out)]
    if suite != "all":
        argv.extend(["--suite", suite])
    monkeypatch.setattr("sys.argv", argv)

    assert comment_eval.run() == 0

    records = [
        json.loads(line)
        for line in (out / "comments.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    folder = Path(comment_eval.__file__).parent
    original = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    extra = json.loads((folder / "extra_cases.json").read_text(encoding="utf-8"))
    expected = {"all": original + extra, "original": original, "extra": extra}[suite]
    assert [record["case"] for record in records] == expected
    assert all(record["comment"] and record["judge"] for record in records)
    assert all(record["human_review"]["scores"] is None for record in records)
    assert summary["suite"] == suite
    assert summary["requested_cases"] == summary["completed_cases"] == len(expected)
    assert summary["generated_comments"] == summary["judged_comments"] == len(expected)
    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        comment_eval.run()


def test_duplicate_ids_across_suites_stop_before_model_calls(tmp_path, monkeypatch):
    monkeypatch.setitem(comment_eval.CASE_FILES, "extra", comment_eval.CASE_FILES["original"])
    monkeypatch.setattr("sys.argv", ["run.py", "--out", str(tmp_path)])
    monkeypatch.setattr(comment_eval, "_evaluate_case", lambda *_: pytest.fail("不应生成评论"))
    with pytest.raises(ValueError, match="ID 重复"):
        comment_eval.run()


def test_extract_proposal_accepts_only_the_requested_candidate():
    comment, error = extract_proposal(
        {"actions": [{"id": "note-1", "text": "接住笔记中的具体细节。"}]},
        "note-1",
        [],
    )
    assert comment == "接住笔记中的具体细节。"
    assert error is None

    comment, error = extract_proposal(
        {"actions": [{"id": "other-note", "text": "不应归给本样本。"}]},
        "note-1",
        [],
    )
    assert comment is None
    assert "不匹配" in error


@pytest.mark.parametrize(("text", "ids", "accepted"), [
    ("好" * 500, [0], True),
    ("好" * 501, [], False),
    ("好", [1], False),
    ("好", [True], False),
    ("好", None, False),
], ids=["500-chars", "501-chars", "unknown-id", "boolean-id", "null-ids"])
def test_comment_must_fit_platform_and_reference_confirmed_knowledge(text, ids, accepted):
    result = {"actions": [{"id": "note", "text": text, "knowledge_ids": ids}]}
    comment, error = extract_proposal(result, "note", ["已确认的知识"])
    if accepted:
        assert (comment, error) == (text, None)
    else:
        assert comment is None and error


@pytest.mark.parametrize(("scenario", "exit_code", "outcome"), [
    ("skip", 0, "skipped_cases"),
    ("invalid_json", 1, "generation_errors"),
    ("invalid_judge", 1, "judge_errors"),
])
def test_model_failures_and_skips_use_isolated_usage_ledger(
    tmp_path, monkeypatch, scenario, exit_code, outcome
):
    from agent import token_ledger

    profile = tmp_path / "profile"
    monkeypatch.setenv("HERMES_HOME", str(profile))
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["run.py", "--out", str(out)])
    monkeypatch.setattr("plugins.operations.model_auth.route_key", lambda _lane: "test")
    usage_paths = set()

    def respond(**kwargs):
        data = json.loads(kwargs["messages"][-1]["content"])
        attempt = token_ledger.Attempt(purpose="评论评测")
        usage_paths.add(Path(attempt.context["path"]))
        content = "invalid"
        if scenario == "skip":
            content = '{"actions":[]}'
        elif scenario == "invalid_judge" and data["kind"] == "comment":
            content = json.dumps({"actions": [{"id": data["candidates"][0]["id"], "text": "有具体依据。"}]})
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))], usage=None)
        attempt.finish(response)
        return response

    monkeypatch.setattr("plugins.operations.comment_generation.complete", respond)
    monkeypatch.setattr("agent.auxiliary_client.call_llm", respond)
    result = comment_eval.run()
    assert not (profile / "state.db").exists()
    assert len(usage_paths) == 1 and not next(iter(usage_paths)).exists()
    assert result == exit_code
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    count = len(comment_eval._load_cases("all"))
    for field in ("skipped_cases", "generation_errors", "judge_errors"):
        assert summary[field] == (count if field == outcome else 0)
    assert len((out / "comments.jsonl").read_text(encoding="utf-8").splitlines()) == count


@pytest.mark.parametrize("stage", ["generation", "judge"])
def test_unavailable_model_preserves_first_case_and_summary(tmp_path, monkeypatch, stage):
    from agent.auxiliary_unavailable import AuxiliaryClientUnavailable
    from hermes_cli.auth import AuthError

    def respond(**kwargs):
        data = json.loads(kwargs["messages"][-1]["content"])
        if stage == "judge" and data["kind"] == "comment":
            proposal = {"id": data["candidates"][0]["id"], "text": "带把手的篮子方便整篮取放。"}
            message = SimpleNamespace(content=json.dumps({"actions": [proposal]}))
            return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)
        if data["kind"] == "comment":
            raise AuthError("模型凭据不可用")
        raise AuxiliaryClientUnavailable("模型凭据不可用")

    out = tmp_path / "out"
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    monkeypatch.setattr("sys.argv", ["run.py", "--out", str(out)])
    monkeypatch.setattr("plugins.operations.model_auth.route_key", lambda _lane: "test")
    monkeypatch.setattr("plugins.operations.comment_generation.complete", respond)
    monkeypatch.setattr("agent.auxiliary_client.call_llm", respond)

    assert comment_eval.run() == 1
    record = json.loads((out / "comments.jsonl").read_text(encoding="utf-8"))
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["completed_cases"] == 1
    assert summary["fatal_error"] == record[f"{stage}_error"] == "模型凭据不可用"
    assert (record["comment"] is not None) == (stage == "judge")


def test_question_statistics_counts_marks_without_scoring_them():
    stats = question_statistics(["有具体依据的建议。", "这个细节很实用？", None, "  "])
    assert stats == {
        "comments": 2,
        "comments_with_question_mark": 1,
        "ratio": 0.5,
    }
    assert question_statistics([])["ratio"] is None


def test_validate_judgment_rejects_missing_or_invalid_dimensions():
    valid = {
        "scores": {
            "relevance": 4,
            "specificity": 3,
            "naturalness": 4,
            "evidence": 5,
            "non_promotional": 5,
        },
        "reason": "回应了笔记中的细节。",
        "red_flags": [],
    }
    assert validate_judgment(valid) == valid

    invalid = {**valid, "scores": {**valid["scores"], "evidence": True}}
    with pytest.raises(ValueError, match="整数"):
        validate_judgment(invalid)
