"""Do not produce a performance comparison from mismatched or partial T17 measurements."""
import json
from pathlib import Path

import pytest

from evals.operations_platforms.poll_evidence import comparison, read

DATA = Path(__file__).resolve().parents[2] / "evals" / "operations_platforms"
BEFORE = DATA / "poll-http-before.jsonl"
AFTER = DATA / "poll-http-after.jsonl"
SWEEP = DATA / "poll-http-sweep.jsonl"


@pytest.mark.parametrize("before,after", [(BEFORE, AFTER), (AFTER, SWEEP)])
def test_comparison_includes_all_matched_measurements_and_both_directions(before, after):
    rows = read(before)
    candidates = read(after)
    assert len(rows) == len(candidates)
    assert all(a["polls"] == b["polls"] for a, b in zip(rows, candidates, strict=True))
    report = list(comparison(before, after))
    assert "两秒复测" in report[-1] and "两秒空闲" in report[-2] and "长负载" in report[-3]
    with pytest.raises(ValueError, match="不同构建"):
        list(comparison(after, after))


@pytest.mark.parametrize("damage", ["truncated", "mixed", "auth", "slow", "unserved", "ack", "opens", "invalid_time", "groups"])
def test_rejects_untrustworthy_comparison_input(tmp_path, damage):
    lines = BEFORE.read_text(encoding="utf-8").splitlines()
    loaded = json.loads(lines[-3])
    if damage == "truncated":
        lines.pop()
    elif damage == "groups":
        paced = json.loads(lines[-1])
        paced["open_groups"][0]["requests"] -= 1
        lines[-1] = json.dumps(paced)
    else:
        if damage == "mixed":
            loaded["build"] = "f" * 40
        if damage == "auth":
            loaded["authenticated"] = False
        if damage == "slow":
            loaded["cold_max_turns"] = loaded["topics"] + 1
        if damage == "unserved":
            loaded["serviced"][0] += 1
            loaded["serviced"][1] -= 1
        if damage == "ack":
            loaded["acknowledged"] -= 1
        if damage == "opens":
            loaded["opens"] += loaded["polls"]
        if damage == "invalid_time":
            loaded["poll_ms"]["max"] = 0
        lines[-3] = json.dumps(loaded)
    broken = tmp_path / "incomplete.jsonl"
    broken.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError):
        list(comparison(broken, AFTER))
