"""Exercise real scheduling and SQLite leases with local, synthetic endpoints only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime
import json
import os
import socket
import time
from uuid import uuid4

from plugins.operations import login_status, model, model_budget_ledger
from plugins.operations import phone_control, scheduling, workspace_broker, workspace_runtime
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def configured(directory, stage):
    store = directory.store()
    version, policy = store.policy()
    policy.update(enabled=True, goal="隔离运行检查", topic="合成资料", account_id="me",
                  work_start="00:00", work_end="00:01")
    policy["modules"][stage] = True
    store.configure(policy, version)
    return store


def account(store, state):
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": state,
                                 **({"account_id": "me"} if state == "logged_in" else {})})


def claimed(path):
    from tests.plugins.test_operations_write_attempts import poll, queue

    store = configured(Workspaces(path), "publish")
    store.claim("web", busy=True)
    account(store, "logged_in")
    require(queue(store), "测试稿未入队")
    command = poll(store)["command"]
    require(command and command["kind"] == "publish", "未领取测试稿")
    return store, command


def deny(store, command):
    from tests.plugins.test_operations_write_attempts import grant

    try:
        grant(store, command)
    except ValueError:
        return
    raise RuntimeError("失效任务取得了提交许可")


def receive(channel, destination):
    """Persist each simulated platform request and close the local transport without a reply."""
    with channel, channel.makefile("rb") as source, destination.open("ab") as output:
        for raw in source:
            request = json.loads(raw)
            require(request["operation"] == "publish.post", "未知的模拟平台请求")
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())


def deliver(receiver, attempt, permit):
    client, platform = socket.socketpair()
    platform.settimeout(10)
    message = {"operation": permit["operation"], "attempt": attempt["id"]}
    with ThreadPoolExecutor(max_workers=1) as pool, client:
        client.settimeout(10)
        listener = pool.submit(receive, platform, receiver)
        client.sendall(json.dumps(message).encode() + b"\n")
        client.shutdown(socket.SHUT_WR)
        require(not client.recv(1), "预期断线，意外收到确认")
        listener.result(timeout=10)


def loss_and_reconciliation(path):
    """Record every delivery at the receiver before dropping the response."""
    from tests.plugins.test_operations_write_attempts import grant, REFERENCE

    store, command = claimed(path)
    permit = grant(store, command)
    attempt = command["write_attempt"]
    require(permit["attempt_id"] == attempt["id"] and time.time() < permit["expires"], "许可已过期")
    receiver = path / "receiver.jsonl"
    deliver(receiver, attempt, permit)
    delivered = time.monotonic_ns()
    lost = {"state": "unknown", "error": "synthetic connection loss", "submitted": True}
    store.acknowledge(command["id"], "web", dict(lost), write_attempt=attempt)
    reopened = Workspaces(path).store()
    require(reopened.command(command["id"])["result"]["state"] == "unknown", "未决屏障丢失")
    deny(reopened, command)
    proof = {**REFERENCE, "state": "published", "evidence": "local receipt", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    for event in (proof, lost, proof):
        reopened.acknowledge(command["id"], "web", deepcopy(event), write_attempt=attempt)
    elapsed = time.monotonic_ns() - delivered
    with reopened.connection() as db:
        final = db.execute("SELECT state,result FROM actions").fetchone()
        outcomes = [r[0] for r in db.execute("SELECT outcome FROM write_receipts ORDER BY rowid")]
        permits = db.execute("SELECT count(*) FROM write_permits").fetchone()[0]
        charges = db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0]
    deliveries = receiver.read_text().splitlines()
    require(len(deliveries) == permits == charges == 1, "模拟平台、许可和扣费次数不符")
    require(outcomes == ["unknown", "published"] and final[0] == "published"
            and json.loads(final[1]).get("late_receipt"), "迟到回执未正确归属")
    return {"permits": permits, "deliveries": len(deliveries), "charges": charges,
            "outcomes": outcomes, "resolution_ms": elapsed / 1e6}


def interruptions(path):
    store, command = claimed(path / "logout")
    account(store, "logged_out")
    deny(store, command)
    with store.connection() as db:
        require(not db.execute("SELECT 1 FROM write_permits").fetchone(), "退出后仍有许可")
    directory = Workspaces(path / "takeover")
    store = configured(directory, "report")
    scope = store.scope
    token = str(uuid4())
    hold = {"action": "pause", "business": scope["business_id"], "topic": scope["id"],
            "account": scope["account"], "epoch": scope["run_epoch"], "id": token}
    require(phone_control.control(directory, hold)["state"] == "held", "接管失败")
    reopened = Workspaces(directory.root)
    reply = workspace_broker.poll(reopened, scope["account"], "viewer", False, read_protocol=2)
    require(reply["takeover"].get("phone") and not reply["read_endpoint"]["ready"]
            and not reply["command"], "离线重开后丢失接管")
    result = phone_control.control(reopened, {"action": "release", "id": token})
    require(result["state"] == "released", "原接管无法恢复")
    # Inject a sleep signature into the isolated dispatcher, never into elapsed-time measurements.
    with reopened.connection() as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('dispatch_clock',?)",
                   (json.dumps({"sample": [time.time() - 120, time.monotonic()]}),))
        require(scheduling.waiting_for_wake(db), "未拦截短时唤醒")
    return {"logout_denied": True, "offline_hold": True, "released": True, "wake_wait": True}


def budget(store, day):
    with store.connection() as db:
        require(not db.execute("SELECT 1 FROM directory.charges WHERE kind='model' AND day=?", (day,)).fetchone(),
                "新预算日已有扣费")
    identity = model.reserve_call(store, store.policy()[1], day)
    for _ in range(2):
        model_budget_ledger.settle(store, identity, {"usage": {"total_tokens": 7}}, None, 0)
    with store.connection() as db:
        usage = model_budget_ledger.totals(store, db, day, profile=True)
        charges = db.execute("SELECT count(*) FROM directory.charges WHERE day=? AND kind='model'", (day,)).fetchone()[0]
    require(usage == {"tokens": 7, "pending": 0, "unknown": 0} and charges == 1, "预算回执或扣费不符")
    return {"day": day, "tokens": usage["tokens"], "charges": charges}


class Workload:
    def __init__(self, root):
        self.root = root
        self.directory = Workspaces()
        require(self.directory.root.is_relative_to(root), "未绑定隔离目录")
        self.store = configured(self.directory, "report")
        self.day = None
        self.clients = ThreadPoolExecutor(max_workers=3)

    def close(self):
        self.clients.shutdown()

    def poll(self, index):
        worker = f"client-{index}"
        started = time.monotonic_ns()
        reply = workspace_broker.poll(self.directory, self.store.scope["account"], worker, False,
                                      read_protocol=2, write_protocol=1)
        if reply["heartbeat_topics"] != [self.store.scope["id"]]:
            reasons = [item["reason"] for item in reply.get("heartbeat_issues", {}).get("topics", [])]
            elapsed = (time.monotonic_ns() - started) / 1e6
            raise RuntimeError(f"心跳范围错误，窗口 {index}，耗时 {elapsed:.1f} ms，原因 {reasons}")
        return worker, reply["command"], (time.monotonic_ns() - started) / 1e6

    def tick(self):
        self.store.execution_now = datetime.now(UTC)
        day = local_day(self.store.policy()[1], self.store.execution_now)
        result = {}
        if day != self.day:
            path = self.root / "faults" / day
            result["budget"] = budget(self.store, day)
            result["interruptions"] = interruptions(path)
            result["write"] = loss_and_reconciliation(path / "loss")
            self.day = day
        queued = time.monotonic_ns()
        command_id = self.store.enqueue("account", {})
        replies = list(self.clients.map(self.poll, range(3)))
        claims = [(worker, cmd) for worker, cmd, _ in replies if cmd]
        require(len(claims) == 1 and claims[0][1]["id"] == command_id, "读取领取重复或丢失")
        wait = (time.monotonic_ns() - queued) / 1e6
        self.store.acknowledge(command_id, claims[0][0], {"state": "logged_out"})
        dispatch = json.loads(workspace_runtime.dispatch())
        require(len(dispatch) == 1 and dispatch[0]["topic_id"] == self.store.scope["id"]
                and dispatch[0]["state"] == "completed", "业务调度异常或等待唤醒")
        with self.store.connection() as db:
            row = db.execute("SELECT state FROM commands WHERE id=?", (command_id,)).fetchone()
            require(row and row[0] == "done", "读取回执未关闭")
            require(not db.execute("SELECT 1 FROM runs WHERE state='failed'").fetchone(), "调度阶段失败")
            reports = db.execute("SELECT count(*) FROM objects WHERE kind='report'").fetchone()[0]
        return {**result, "day": day, "reports": reports, "poll_ms": [r[2] for r in replies],
                "queue_ms": wait, "worker": claims[0][0], "read": command_id, "read_state": row[0]}
