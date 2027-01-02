"""Run a local custom-site reply through real plugin changes. Requires the historical Git object."""
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import subprocess
import sys

from evals.operations_platforms.package_upgrade import ROOT, archived_plugin, enforce, interpreter, isolated_profile

BASE = "25e7d668633fe75dc82cdb906f6d8b396e0d451b"


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("仅允许离线核对自定义网站回复")


def issue(store, data, native, slot, *, claim=True):
    from pytest import MonkeyPatch
    from tests.plugins import test_operations_inbox_transfer as transfer
    from tests.plugins.test_operations_site_reply_holds import grant

    with MonkeyPatch.context() as patch:
        row = transfer.review(store, data["site"], patch, native, slot=slot)
        transfer.approve(store, row)
        if not claim:
            return
        command = transfer.claim(store)
        grant(store, command)
        store.acknowledge(command["id"], "desk", {"state": "unknown"}, write_attempt=command["write_attempt"])


def check(store, data, native, slot):
    from pytest import MonkeyPatch
    from plugins.operations import manual_platforms
    from plugins.operations.execution.principals import ReservedEffect
    from tests.plugins import test_operations_inbox_transfer as transfer

    manual_platforms.change(store.workspace, dict(action="remove_platform", id=data["site"],
        business_id=store.scope["business_id"], account_id=store.scope["account"]))
    data["site"] = transfer.register(store)
    with MonkeyPatch.context() as patch:
        row = transfer.review(store, data["site"], patch, native, slot=slot)
        enforce("回复核对编号" in row["site_reply"].get("send_blocked", ""), "重加网站后未识别历史许可")
        try:
            transfer.approve(store, row)
        except ReservedEffect:
            return
        raise RuntimeError("不应创建新的回复命令")


def rejected(call, reason):
    try:
        call()
    except ValueError as error:
        enforce(reason in str(error), f"旧版拒绝原因异常 {error}")
        return
    raise RuntimeError("旧版接受了不支持的回复记录")


def quota_after_move(store):
    from pytest import MonkeyPatch
    from plugins.operations.workspace_execution import link_account
    from tests.plugins import test_operations_inbox_transfer as transfer
    from tests.plugins.test_operations_site_reply_holds import counts
    from tests.plugins.test_operations_site_reply_quota import limit

    with store.workspace.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES ('new-position')")
    link_account(store.workspace, store.scope["business_id"], "new-position", expected=store.scope["account"])
    current = store.workspace.store()
    current.execution_now = store.execution_now
    site = transfer.register(current)
    limit(current, 3)
    with MonkeyPatch.context() as patch:
        row = transfer.review(current, site, patch, "fourth", slot="poll:14:00")
        quota = row["site_reply"]["shared_reply_quota"]
        enforce(quota["used"] == 3 and not row["site_reply"].get("can_send"), "升级后漏算原账号预留")
        rejected(lambda: transfer.approve(current, row), "共享额度")
        enforce(counts(current) == (3, 3, 2), "超额批准不应创建命令或重复扣额")


def step(stage, data):
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces
    from tests.plugins import test_operations_inbox_transfer as transfer
    from tests.plugins.test_operations_site_reply_holds import counts

    directory = Workspaces()
    enforce(directory.root.is_relative_to(Path.cwd()), "仅允许使用临时配置")
    store = directory.store()
    store.execution_now = datetime(2027, 1, 2, 2, tzinfo=UTC)
    destination = Path.cwd() / "restored"
    backup = Path.cwd() / "business.zip"

    def first():
        version, policy = store.policy()
        store.configure(dict(policy, topic="门店", goal="核对原评论", receive_reactions=False,
                             receive=dict(reply=True, follow=False, dm=False)), version)
        data["site"] = transfer.register(store)
        issue(store, data, "original", "poll:09:00")

    def upgrade():
        check(store, data, "original", "poll:10:00")
        enforce(counts(store) == (1, 1, 1), "升级后发生重复扣额或重复许可")

    def reopen():
        check(store, data, "second", "poll:12:00")
        enforce(counts(store) == (2, 2, 2), "回退再升级后发生重复扣额或重复许可")
        portable.export_business(directory, store.scope["business_id"], backup)
        target = Workspaces(destination)
        enforce(portable.restore(target, backup)["pending"] == 2, "待核对回复数量不一致")

    def reject():
        rejected(lambda: portable.verify(backup), "迁移动作")
        rejected(lambda: Workspaces(destination), "数据格式")

    def final():
        with Workspaces(destination).connection() as db:
            rows = db.execute("SELECT state FROM transfer_effects WHERE operation='site_reply'").fetchall()
            enforce([row[0] for row in rows] == ["pending", "pending"], "旧版尝试打开后丢失防重记录")
    handlers = {"first": first, "upgrade": upgrade, "rollback": lambda: issue(store, data, "second", "poll:11:00"),
                "reopen": reopen, "reject": reject, "final": final,
                "reserve": lambda: issue(store, data, "third", "poll:13:00", claim=False),
                "quota": lambda: quota_after_move(store)}
    handlers[stage]()
    return data


STAGES = {"first": "legacy", "upgrade": "current", "rollback": "legacy", "reopen": "current",
          "reject": "legacy", "final": "current", "reserve": "legacy", "quota": "current"}


def child(stage):
    root = Path.cwd()
    enforce(root.name == "site-reply-upgrade" and Path(os.environ["HOME"]) == root / "home"
            and Path(os.environ["HERMES_HOME"]) == root / "home/profile", "请使用隔离演练目录")
    sys.addaudithook(offline)
    import plugins

    source = ROOT
    if STAGES[stage] == "legacy":
        source = root / "legacy"
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(source), "未载入指定插件版本")
    print(json.dumps(step(stage, json.load(sys.stdin))))


def test_reply_guards_and_account_budget_survive_plugin_rollbacks(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setenv("GIT_NO_LAZY_FETCH", "1")
    try:
        revision = subprocess.run(["git", "cat-file", "-e", BASE], cwd=ROOT, timeout=10, check=False)
    except FileNotFoundError:
        pytest.skip("需要 Git 才能运行跨版本回归")
    if revision.returncode:
        pytest.skip("当前检出缺少跨版本演练基线")
    root = tmp_path.resolve() / "site-reply-upgrade"
    root.mkdir()
    current = interpreter(None, None, isolated_profile(root))
    versions = {"current": current, "legacy": archived_plugin(root, current, BASE)}
    state = "{}"
    for stage, version in STAGES.items():
        python, _, env = versions[version]
        result = subprocess.run([*python, "-B", str(Path(__file__).resolve()), stage], cwd=root, env=env,
                                input=state, text=True, stdout=subprocess.PIPE, check=True, timeout=60)
        state = result.stdout


if __name__ == "__main__":
    child(sys.argv[1])
