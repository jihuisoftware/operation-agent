"""Anonymous origin, completeness and eligibility of personal writing ratings."""
import hashlib
import json

import pytest

from evals.operations_creation import ballot
from evals.operations_creation.cases import CASES


def synthetic(tmp_path):
    pairs, rows = [], []
    order = [1, 0] * 5
    for i, (case, flip) in enumerate(zip(CASES, order, strict=True)):
        pairs.append({"task": case[1], "old": {"passed": False}, "new": {"passed": True}})
        side = ("左边", "右边")[flip]
        ratings = ["不发", "不发"]
        ratings[flip] = "原样可发" if i < 6 else "需修改"
        choice = side if i < 7 else ("平局" if i == 7 else "都不发")
        rows.append(dict(task=case[1], vote=choice, newSide=side, left=ratings[0], right=ratings[1], note=f"合成备注{i}"))
    raw = json.dumps(dict(pairs=pairs, tokens=0)).encode()
    key = hashlib.sha256(raw).hexdigest()[:16]
    (tmp_path / "results.json").write_bytes(raw)
    (tmp_path / f"order-{key}.json").write_text(json.dumps(order))
    return dict(trial=key, score=dict(wins=7, losses=0, ready=6, previous=0, met=True), results=rows)


def test_recomputes_eligibility_and_shows_disagreement_with_the_model(tmp_path):
    data = synthetic(tmp_path)
    path = tmp_path / "votes.json"
    path.write_text(json.dumps(data))
    output = ballot.score(tmp_path, path)
    assert output["投票"] == {"新版": 7, "旧版": 0, "平局": 1, "都不发": 2}
    assert output["原样可发"] == {"新版": 6, "旧版": 0}
    assert output["达到偏好门槛"]
    assert output["模型通过但本人未选原样可发"]["新版"] == [case[1] for case in CASES[6:]]
    assert output["逐题"][0]["备注"] == "合成备注0"
    assert output["每篇原样可发所用Token"]["旧版"] is None
    assert not (tmp_path / "盲评.html").exists()


@pytest.mark.parametrize("corrupt", [
    pytest.param(lambda data: data["score"].update(wins=9), id="summary"),
    pytest.param(lambda data: data.update(trial="other"), id="trial"),
    pytest.param(lambda data: data["results"][0].update(newSide="左边"), id="orientation"),
    pytest.param(lambda data: data["results"].pop(), id="incomplete"),
])
def test_rejects_mismatched_or_incomplete_votes(tmp_path, corrupt):
    data = synthetic(tmp_path)
    corrupt(data)
    path = tmp_path / "votes.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        ballot.score(tmp_path, path)


def test_never_reconstructs_missing_randomization(tmp_path):
    data = synthetic(tmp_path)
    order = tmp_path / f"order-{data['trial']}.json"
    order.rename(tmp_path / "saved.json")
    path = tmp_path / "votes.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        ballot.score(tmp_path, path)
    assert not order.exists()
