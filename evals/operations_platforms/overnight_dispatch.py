"""Isolated day rollover: a lost comment receipt, held topic, two close reports and a rollback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import sqlite3
import time
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "584c9112017c704dedf3ce2fce197d26581aa3a6"


def open_topic(directory, data, name="original"):
    return directory.store(data["business"], data[name])


def tick(now, wall, awake):
    from plugins.operations import scheduling, workspace_runtime

    with patch.object(scheduling, "clock_sample", return_value=(wall, awake)):
        return {row["topic_id"]: row for row in json.loads(workspace_runtime.dispatch(now))}


def seed(directory, data):
    from plugins.operations import scheduling
    from tests.plugins import test_operations_comment_receipts as comments
    from tests.plugins import test_operations_daily_close as closing_day
    from tests.plugins.test_operations_principal_ledger import login

    # Keep the lost action and the close reports on the same operating day.
    # Wake before opening, recover in the work window before the first new comment slot.
    store = directory.store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="原评论", goal="核对回执", account_id="me",
                  timezone="UTC", work_start="09:00", work_end="21:00")
    policy["modules"] = {name: name == "comments" for name in policy["modules"]}
    store.configure(policy, version)
    login(store)
    data.update(original=store.scope["id"], business=store.scope["business_id"])
    ident = store.reserve_action(comments.action(target=comments.BASELINE["target"]), store.policy()[0])
    command = comments.poll(store)["command"]
    comments.grant(store, command, comment_baseline=comments.BASELINE)
    with store.connection() as db:
        day = db.execute("SELECT day FROM actions WHERE id=?", (ident,)).fetchone()[0]
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
    data.update(identity=ident, command=command, day=day)
    for name in ("interrupted", "saved"):
        data[name] = directory.create(name, business=data["business"])["topic_id"]
        peer = open_topic(directory, data, name)
        closing_day.enable(peer)
        closing_day.closing(peer, day)
        if name == "saved":
            closing_day.report.daily_report(peer, day)
            data["snapshot"] = peer.objects("report")
    with directory.connection() as db, patch.object(scheduling, "clock_sample", return_value=(1000, 100)):
        enforce(not scheduling.waiting_for_wake(db), "初始时钟不应处于等待状态")


def wake(directory, data):
    now = datetime.fromisoformat(data["day"]).replace(hour=8, tzinfo=UTC) + timedelta(days=1)
    data["now"] = now.isoformat()
    for wall, awake in ((37000, 101), (37019, 120)):
        rows = tick(now, wall, awake)
        enforce(len(rows) == 3 and all("睡眠" in row["detail"] for row in rows.values()), "唤醒保护提前结束")
    store = open_topic(directory, data)
    with closing(sqlite3.connect(store.path)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        results = tick(now, 37021, 122)
        blocked = results[data["original"]]
        enforce(blocked["state"] == "pending" and "数据库正忙" in blocked["detail"], "未区分暂时占用")
        for name in ("interrupted", "saved"):
            enforce(results[data[name]]["state"] == "completed", "锁定主题阻塞了其他日结")
    verify_reports(directory, data)


def verify_reports(directory, data):
    from tests.plugins import test_operations_daily_close as closing_day

    for name in ("interrupted", "saved"):
        store = open_topic(directory, data, name)
        item, = store.objects("report")
        enforce(item["topic_id"] == data[name] and item["day"] == data["day"], "日报归属发生变化")
        enforce(closing_day.notices(store) == [item["id"]], "日报提醒遗漏或重复")
        enforce(len(store.objects("report_detail")) == 1, "日报明细数量不符")
        with store.connection() as db:
            enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                    "日结主题产生了网页操作")
        if name == "saved":
            enforce([item] == data["snapshot"], "已有日报被覆盖")
        else:
            enforce(item["delayed"], "未登记补报")


def opening_check(store, now):
    from plugins.operations.workspace_broker import poll

    probes = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(tick, now, 44221, 7322)
        deadline = time.monotonic() + 15
        while not future.done() and time.monotonic() < deadline:
            result = poll(store.workspace, store.scope["account"], "replacement", False,
                          read_protocol=2, write_protocol=1)
            command = result["command"]
            if not command:
                time.sleep(0.08)
                continue
            enforce(command["kind"] == "account" and command["payload"].get("resume_probe")
                    and not command.get("write_attempt"), "登录复核前派发了其他任务")
            probes.append(command["id"])
            store.acknowledge(command["id"], "replacement", {"state": "unknown"},
                              read_attempt=command.get("read_attempt"))
        result = future.result(timeout=3)
    enforce(len(probes) == 1, "登录不明时应只检查一次")
    return result


def recover(directory, data):
    from plugins.operations import readiness, web_control

    store = open_topic(directory, data)
    store.claim("web", busy=True)
    now = datetime.fromisoformat(data["now"])
    tick(now, 37022, 123)
    with store.connection() as db:
        check, = db.execute("SELECT kind,payload FROM commands WHERE id!=?", (data["command"]["id"],))
        enforce(check["kind"] == "verify" and json.loads(check["payload"])["verification_action_id"] == data["identity"],
                "失联后没有仅核对原评论")
    peer = open_topic(directory, data, "saved")
    readiness.takeover(peer, "operator", True)
    enforce(not store.claim("other"), "接管期间其他窗口领取了任务")
    with store.connection() as db:
        enforce(web_control.state(store, db, "operator")["owned"], "原账号接管失效")
    readiness.takeover(peer, "operator", False)
    enforce(not store.claim("other"), "旧核对在交还后自行恢复")
    live = now + timedelta(hours=2)
    data["live"] = live.isoformat()
    result = opening_check(store, live)
    enforce(result[data["original"]]["state"] == "completed", "工作时段没有恢复原主题")
    with store.connection() as db:
        paused = db.execute("SELECT state FROM runs WHERE day=? AND stage='comments'",
                            (live.date().isoformat(),)).fetchall()
        enforce([row[0] for row in paused] == ["paused"], "未确认身份时评论阶段没有暂停")
    verify_reports(directory, data)


def rollback(directory, data):
    from tests.plugins import test_operations_comment_receipts as comments

    store = open_topic(directory, data)
    comments.ack(store, data["command"], comments.PROOF)
    enforce(store.command(data["command"]["id"])["result"]["state"] == "confirmed", "原始迟到回执无法核实")
    verify_reports(directory, data)


def audit(directory, data):
    from plugins.operations import dispatch_status

    tick(datetime.fromisoformat(data["live"]) + timedelta(minutes=1), 44281, 7382)
    verify_reports(directory, data)
    status = dispatch_status.reports(directory, directory.catalog())[data["original"]]
    enforce(status["state"] == "recovered" and status["failures"] == 1, "调度恢复记录不符")
    store = open_topic(directory, data)
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "重复写入许可")
        enforce(db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1, "产生了额外动作")
        action = db.execute("SELECT day,state FROM actions WHERE id=?", (data["identity"],)).fetchone()
        enforce(action["day"] == data["day"] and action["state"] == "confirmed", "迟到回执未归入原日原动作")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='comment'").fetchone()[0] == 1,
                "评论扣额不符")
        enforce(db.execute("SELECT count(*) FROM commands WHERE kind NOT IN ('verify','account')").fetchone()[0] == 1,
                "出现额外网页操作")
        enforce(db.execute("SELECT count(*) FROM commands WHERE kind='account'").fetchone()[0] == 1,
                "重启后重复检查登录")
        enforce(not db.execute("SELECT 1 FROM directory.account_leases").fetchone(), "遗留账号占用")
        enforce(not db.execute("SELECT 1 FROM directory.principal_leases").fetchone(), "遗留平台身份占用")
        enforce(not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call','usage')").fetchone(),
                "出现模型调用")


STEPS = {"seed": seed, "wake": wake, "recover": recover, "rollback": rollback, "audit": audit}


def stage(directory, operation, data):
    STEPS[operation](directory, data)
    return data


if __name__ == "__main__":
    replay(__file__, "ops-overnight-", BASE, "workspace_runtime",
           dict(seed="legacy", wake="active", recover="active", rollback="legacy", audit="active"),
           stage, multi_topic=True)
