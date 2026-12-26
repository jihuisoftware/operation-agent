"""Replay a single process journal and independently reconcile its persistent evidence."""
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

WEEK = 168 * 3600
NS = 1_000_000_000


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


class Journal:
    def __init__(self, output):
        self.output = output
        self.run = uuid4().hex
        self.sequence = 0
        self.previous = ""
        self.phase = "setup"

    def before_tick(self):
        self.phase = "before_tick"
        sample = {"wall_ns": time.time_ns(), "monotonic_ns": time.monotonic_ns()}
        check_boundary(self.last, sample, self.interval)
        self.phase = "workload"

    def emit(self, kind, **data):
        record = dict(data, kind=kind, run=self.run, seq=self.sequence, previous=self.previous,
                      wall_ns=time.time_ns(), monotonic_ns=time.monotonic_ns())
        if kind == "start":
            self.interval = data["interval"]
        elif kind in ("tick", "end"):
            # A sleep during work must not turn an invalid sample into a recorded success.
            self.phase = kind
            check_boundary(self.last, record, self.interval)
        line = json.dumps(record, sort_keys=True, allow_nan=False).encode() + b"\n"
        self.output.write(line)
        self.output.flush()
        os.fsync(self.output.fileno())
        self.sequence += 1
        self.previous = hashlib.sha256(line).hexdigest()
        self.last = record
        return record


def records(path):
    previous = ""
    run = None
    with path.open("rb") as stream:
        for index, line in enumerate(stream):
            check(line.endswith(b"\n"), "日志末行未写完")
            record = json.loads(line)
            if not index:
                run = record["run"]
            check(record["seq"] == index and record["run"] == run and record["previous"] == previous,
                  "日志缺行、乱序或拼接了其他进程")
            previous = hashlib.sha256(line).hexdigest()
            yield record


def _database(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def _topic(root):
    with _database(root / "workspaces.db") as directory:
        [(filename,)] = directory.execute("SELECT file FROM topics")
    path = (root / filename).resolve()
    check(path.is_relative_to(root.resolve()), "主题库超出测试目录")
    return _database(path)


def verify_day(root):
    with _topic(root / "logout") as topic:
        check(not topic.execute("SELECT 1 FROM write_permits").fetchone(), "已退出账号仍取得许可")
    with _database(root / "takeover" / "workspaces.db") as db:
        [(started, released)] = db.execute("SELECT started,released FROM phone_controls")
        check(started and released and released >= started, "接管记录不完整")
    loss = root / "loss"
    deliveries = [json.loads(line) for line in (loss / "receiver.jsonl").read_text().splitlines()]
    with _topic(loss) as db:
        [(attempt, operation)] = db.execute("SELECT attempt,operation FROM write_permits")
        receipts = list(db.execute("SELECT attempt,outcome FROM write_receipts ORDER BY rowid"))
        [(state, result)] = db.execute("SELECT state,result FROM actions")
    check(deliveries == [{"attempt": attempt, "operation": "publish.post"}] and operation == "publish.post",
          "模拟平台接收次数或身份不符")
    check(receipts == [(attempt, "unknown"), (attempt, "published")] and state == "published"
          and json.loads(result).get("late_receipt"), "迟到结果未归于原尝试")
    with _database(loss / "workspaces.db") as db:
        check(list(db.execute("SELECT amount FROM charges WHERE kind='publish'")) == [(1,)], "发布扣费不符")


def reconcile(root, days, reads):
    directory = root / "profile" / "plugin-data" / "operations"
    with _database(directory / "workspaces.db") as db:
        check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "目录库完整性异常")
        charges = list(db.execute("SELECT day,amount FROM charges WHERE kind='model' ORDER BY day"))
        usage = list(db.execute("SELECT profile_day,tokens FROM model_budget_usage ORDER BY profile_day"))
    check(charges == [(d, 1) for d in days] and usage == [(d, 7) for d in days], "跨日预算对账不符")
    with _topic(directory) as db:
        check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "主题库完整性异常")
        actual = dict(db.execute("SELECT id,worker FROM commands WHERE state='done' AND kind='account'"))
        check(actual == reads and not db.execute("SELECT 1 FROM commands WHERE state!='done'").fetchone(),
              "任务或执行窗口与日志不一致")
        check(not db.execute("SELECT 1 FROM actions").fetchone(), "只读调度意外生成外部动作")
        reports = [r[0] for r in db.execute("SELECT day FROM runs WHERE stage='report' AND state='completed' ORDER BY day")]
        check(reports == days or reports == days[:-1], "已结束的运营日缺少日报")
    for day in days:
        verify_day(root / "faults" / day)
    return len(reports)


def latency(samples):
    values = sorted(samples)
    result = {"count": len(values)}
    if values:
        result["max"] = round(values[-1], 3)
    if len(values) >= 100:
        result.update(p50=round(values[math.ceil(len(values) * .50) - 1], 3),
                      p95=round(values[math.ceil(len(values) * .95) - 1], 3))
    return result


def check_boundary(previous, current, interval):
    wall = current["wall_ns"] - previous["wall_ns"]
    steady = current["monotonic_ns"] - previous["monotonic_ns"]
    check(min(wall, steady) > 0, "时钟回退")
    check(abs(wall - steady) < 10 * NS, "休眠或系统时钟跳变")
    check(max(wall, steady) <= max(60, interval * 3) * NS, "连续性中断，心跳间隔过长")
    return max(wall, steady) / NS


def _daily(sample, days):
    day = sample["day"]
    if days and days[-1] == day:
        check(not any(key in sample for key in ("budget", "write", "interruptions")), "当日演练重复")
        return
    current = date.fromisoformat(day)
    check(day == current.isoformat() and (not days or current == date.fromisoformat(days[-1]) + timedelta(days=1)),
          "运营日期跳变")
    check(sample["budget"] == {"day": day, "charges": 1, "tokens": 7}, "每日预算异常")
    interruptions = sample["interruptions"]
    check(all(interruptions[k] is True for k in ("logout_denied", "offline_hold", "released", "wake_wait")),
          "中断与撤权演练未通过")
    write = sample["write"]
    check(write["outcomes"] == ["unknown", "published"] and
          write["deliveries"] == write["permits"] == write["charges"] == 1, "写入回执异常")
    days.append(day)


def _time(event):
    return datetime.fromtimestamp(event["wall_ns"] / NS, UTC).isoformat() if event else None


def _failure(previous, event, interval, receipt):
    detail = {"phase": event.get("phase", "unknown"), "reason": event.get("reason", "unknown"),
              "rollback": "verified" if receipt else "missing",
              "wall_seconds": (event["wall_ns"] - previous["wall_ns"]) / NS,
              "steady_seconds": (event["monotonic_ns"] - previous["monotonic_ns"]) / NS}
    try:
        check_boundary(previous, event, interval)
    except ValueError as exc:
        detail["boundary"] = str(exc)
    return detail


def review(root):
    stream = records(Path(root) / "journal.jsonl")
    head = next(stream, None)
    check(head and head["kind"] == "start" and head["schema"] == 1, "缺少启动记录")
    receipt = Path(root) / "rollback.log"
    present = receipt.is_file()
    if present:
        rollback = receipt.read_bytes()
        check(rollback and hashlib.sha256(rollback).hexdigest() == head["rollback"], "回滚记录与启动凭据不符")
    interval = head["interval"]
    check(1 <= interval <= 30 and 1 <= head["target"] <= WEEK, "无效运行参数")
    first = last = None
    previous = head
    days, reads, polls, queues = [], {}, [], []
    peak = gap = 0
    state = "incomplete"
    failure = None
    for event in stream:
        check(state == "incomplete", "终止后出现其他记录")
        if event["kind"] in ("failed", "interrupted"):
            state = event["kind"]
            if state == "failed":
                failure = _failure(previous, event, interval, present)
            continue
        gap = max(gap, check_boundary(previous, event, interval))
        previous = event
        if event["kind"] == "end":
            state = "ended"
            continue
        check(event["kind"] == "tick" and len(event["poll_ms"]) == 3, "缺少并发轮询证据")
        check(event["read"] not in reads and event["read_state"] == "done", "读取回执重复或未完成")
        _daily(event, days)
        reads[event["read"]] = event["worker"]
        first, last = first or event, event
        polls.extend(event["poll_ms"])
        queues.append(event["queue_ms"])
        peak = max(peak, event["rss"])
    check(present or state == "failed", "缺少回滚记录")
    elapsed = min(last[k] - first[k] for k in ("monotonic_ns", "wall_ns")) / NS if first else 0
    result = {"run": head["run"], "revision": head["revision"], "pinned": head["pinned"],
              "first_tick": _time(first), "last_tick": _time(last),
              "state": state, "target_seconds": head["target"],
              "elapsed_seconds": elapsed, "days": days, "reads": len(reads), "max_gap_seconds": gap,
              "peak_rss_bytes": peak, "poll_ms": latency(polls), "queue_ms": latency(queues),
              "cpu_seconds": last["cpu_seconds"] if last else 0,
              "rss_change_bytes": last["rss"] - first["rss"] if last else 0,
              "eligible_for_week_review": False}
    if failure:
        result["failure"] = failure
    if state == "ended":
        check(elapsed >= head["target"], "实测时间不足")
        result["reports"] = reconcile(Path(root), days, reads)
        result["state"] = "reconciled"
        result["eligible_for_week_review"] = bool(
            elapsed >= WEEK and len(days) >= 8 and head["pinned"] and head["target"] == WEEK and result["reports"] >= 7)
    return result
