"""Operations soak evidence must describe one uninterrupted process and a reconciled receiver."""
import hashlib
import json
import sqlite3

import pytest

from evals.operations_platforms.soak_evidence import (
    Journal, NS, WEEK, check_boundary, latency, reconcile, records, review,
)
from evals.operations_platforms.soak_workload import Workload


@pytest.fixture
def observed(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(profile))
    (profile / "config.yaml").write_text("{}")
    workload = Workload(tmp_path)
    try:
        first = workload.tick()
        again = workload.tick()
    finally:
        workload.close()
    assert first["day"] == again["day"] or "budget" in again
    assert first["read"] != again["read"]
    return sorted({first["day"], again["day"]}), {event["read"]: event["worker"] for event in (first, again)}


def test_receiver_replay_detected_even_with_one_local_success(observed, tmp_path):
    days, reads = observed
    assert reconcile(tmp_path, days, reads) >= len(days) - 1
    file = tmp_path / "faults" / days[0] / "loss" / "receiver.jsonl"
    file.write_bytes(file.read_bytes() * 2)
    with pytest.raises(ValueError, match="模拟平台"):
        reconcile(tmp_path, days, reads)


def test_local_settlement_without_a_matching_charge_is_not_accepted(observed, tmp_path):
    days, reads = observed
    db = sqlite3.connect(tmp_path / "faults" / days[0] / "loss" / "workspaces.db")
    try:
        with db:
            db.execute("UPDATE charges SET amount=2 WHERE kind='publish'")
    finally:
        db.close()
    with pytest.raises(ValueError, match="扣费"):
        reconcile(tmp_path, days, reads)


def test_wrong_worker_is_not_counted_as_a_success(observed, tmp_path):
    days, reads = observed
    reads[next(iter(reads))] = "other-window"
    with pytest.raises(ValueError, match="执行窗口"):
        reconcile(tmp_path, days, reads)


@pytest.mark.parametrize("wall,steady", [(65, 65), (WEEK, 2), (2, WEEK), (-1, 1), (1, 0)])
def test_stalled_heartbeats_and_clock_jumps_cannot_supply_elapsed_time(wall, steady):
    first = {"wall_ns": 1, "monotonic_ns": 1}
    after = {"wall_ns": 1 + wall * NS, "monotonic_ns": 1 + steady * NS}
    with pytest.raises(ValueError):
        check_boundary(first, after, 10)


def start(output, root):
    receipt = b"test rollback receipt"
    (root / "rollback.log").write_bytes(receipt)
    journal = Journal(output)
    journal.emit("start", schema=1, interval=10, target=WEEK, pinned=False,
                 revision="test", rollback=hashlib.sha256(receipt).hexdigest())
    return journal


def test_eof_interruption_and_forged_summary_do_not_grant_a_pass(tmp_path):
    path = tmp_path / "journal.jsonl"
    with path.open("xb") as output:
        journal = start(output, tmp_path)
        assert review(tmp_path)["state"] == "incomplete"
        journal.emit("interrupted")
    (tmp_path / "summary.json").write_text(json.dumps({"eligible_for_week_review": True}))
    result = review(tmp_path)
    assert not result["eligible_for_week_review"] and result["state"] == "interrupted"
    (tmp_path / "rollback.log").write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="回滚"):
        review(tmp_path)


def test_a_short_run_cannot_be_presented_as_a_week_by_appending_end(tmp_path):
    with (tmp_path / "journal.jsonl").open("xb") as output:
        start(output, tmp_path).emit("end")
    with pytest.raises(ValueError, match="实测时间不足"):
        review(tmp_path)


def test_damaged_log_and_two_short_processes_cannot_be_combined(tmp_path):
    path = tmp_path / "journal.jsonl"
    with path.open("xb") as output:
        start(output, tmp_path).emit("interrupted")
        start(output, tmp_path).emit("interrupted")
    with pytest.raises(ValueError, match="拼接"):
        list(records(path))
    first, second, *_ = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(first + second[:-1])
    with pytest.raises(ValueError, match="末行"):
        list(records(path))
    path.write_bytes(first.replace(b'"test"', b'"changed"') + second)
    with pytest.raises(ValueError, match="缺行"):
        list(records(path))


def test_latency_does_not_report_percentiles_from_short_runs():
    assert "p95" not in latency(list(range(7)))
    assert latency(list(range(100, 0, -1)))["p95"] == 95


def test_legacy_failure_keeps_clock_evidence_even_if_temporary_receipt_was_removed(tmp_path, monkeypatch):
    from evals.operations_platforms import soak_evidence as evidence
    from types import SimpleNamespace

    wall = iter([100 * NS, 136 * NS])
    steady = iter([10 * NS, 20 * NS])
    monkeypatch.setattr(evidence, "time", SimpleNamespace(time_ns=lambda: next(wall), monotonic_ns=lambda: next(steady)))
    with (tmp_path / "journal.jsonl").open("xb") as output:
        start(output, tmp_path).emit("failed", reason="RuntimeError")
    (tmp_path / "rollback.log").unlink()
    result = review(tmp_path)
    assert result["state"] == "failed" and not result["eligible_for_week_review"]
    assert result["reads"] == 0 and result["elapsed_seconds"] == 0
    assert result["failure"]["wall_seconds"] == 36 and result["failure"]["steady_seconds"] == 10
    assert result["failure"]["boundary"] == "休眠或系统时钟跳变"
    assert result["failure"]["rollback"] == "missing"
    (tmp_path / "rollback.log").write_bytes(b"different")
    with pytest.raises(ValueError, match="回滚"):
        review(tmp_path)


@pytest.mark.parametrize("phase", ["before_tick", "tick", "end"])
def test_clock_change_stops_before_work_and_never_writes_a_partial_tick(tmp_path, monkeypatch, phase):
    from evals.operations_platforms import soak_evidence as evidence
    from types import SimpleNamespace

    wall = iter([100 * NS, 136 * NS, 137 * NS])
    steady = iter([10 * NS, 20 * NS, 21 * NS])
    monkeypatch.setattr(evidence, "time", SimpleNamespace(time_ns=lambda: next(wall), monotonic_ns=lambda: next(steady)))
    with (tmp_path / "journal.jsonl").open("xb") as output:
        journal = start(output, tmp_path)
        with pytest.raises(ValueError, match="休眠"):
            if phase == "before_tick":
                journal.before_tick()
            else:
                journal.emit(phase)
        journal.emit("failed", reason="ValueError", phase=journal.phase)
    result = review(tmp_path)
    assert result["failure"]["phase"] == phase
    assert result["failure"]["rollback"] == "verified" and result["reads"] == 0
    assert not result["eligible_for_week_review"]


def test_missing_receipt_cannot_be_used_for_a_normal_run(tmp_path):
    with (tmp_path / "journal.jsonl").open("xb") as output:
        start(output, tmp_path).emit("end")
    (tmp_path / "rollback.log").unlink()
    with pytest.raises(ValueError, match="缺少回滚记录"):
        review(tmp_path)
