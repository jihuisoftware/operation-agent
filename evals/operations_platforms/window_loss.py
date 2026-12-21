"""Exit a real v0.3.0 worker between claim and receipt, then reopen the same isolated profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile
from upgrade_probe import offline, seed, unchanged


def previous(legacy):
    import plugins

    plugins.__path__.insert(0, str(legacy / "plugins"))
    from plugins.operations import workspace_broker, workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(legacy), "旧版插件来源错误")
    directory = workspaces.Workspaces()
    store = directory.store()
    seed(store)
    command = workspace_broker.poll(directory, store.scope["account"], "lost", False)["command"]
    enforce(command and command["kind"] == "verify", "旧版未领取原评论的只读核对")
    Path("claimed.json").write_text(json.dumps({"id": command["id"], "at": time.time()}))
    print("original worker exited during verification without a receipt", flush=True)


def resume():
    from plugins.operations import action_details, workspace_broker, workspaces
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    directory = workspaces.Workspaces()
    store = directory.store()
    expected = json.loads(Path("expected.json").read_text())
    claimed = json.loads(Path("claimed.json").read_text())
    account = store.scope["account"]
    key = claimed["id"]

    def heartbeat():
        return workspace_broker.poll(directory, account, "replacement", True, read_protocol=2)

    heartbeat()
    enforce(store.command(key)["state"] == "running", "旧窗口尚在心跳有效期内就被顶替")
    wait = claimed["at"] + HEARTBEAT_SECONDS + 0.5 - time.time()
    enforce(0 < wait <= HEARTBEAT_SECONDS + 1, "未能在原窗口断开前接入")
    time.sleep(wait)
    heartbeat()
    result = store.command(key)
    enforce(result["state"] == "done" and result["result"]["error_code"] == "READ_SESSION_ENDED",
            "原只读核对仍占用账号")
    unchanged(store, expected)
    review = action_details.detail(store, expected["action"])
    enforce(review["tracking"]["state"] == "needs_attention", "原评论不再提示人工核对")
    enforce("断开" in review["issue"]["help"] and not review["can_check_comment"],
            "没有提交前基线的旧评论不得直接核对或重新发送")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.account_leases").fetchone(), "账号仍被占用")
        enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "产生了新的写入许可")
        enforce(db.execute("SELECT count(*) FROM commands WHERE kind='verify'").fetchone()[0] == 1,
                "自动重放了原命令")
    fresh = store.enqueue("account", {})
    taken = workspace_broker.poll(directory, account, "replacement", False, read_protocol=2)["command"]
    enforce(taken and taken["id"] == fresh, "新窗口不能正常领取登录检查")
    try:
        store.acknowledge(key, "lost", {"state": "confirmed", "evidence": "late"})
    except ValueError as exc:
        enforce("执行者不匹配" in str(exc), "旧回执因非预期原因失败")
    else:
        raise RuntimeError("接受了已断线窗口的核对回执")
    with store.connection() as db:
        enforce(db.execute("SELECT command_id FROM directory.account_leases").fetchone()[0] == fresh,
                "迟到回执释放了新任务")
    unchanged(store, expected)
    print(f"after {time.time() - claimed['at']:.1f}s one new login check, one unknown original, no replay or grant")


def run():
    with TemporaryDirectory(prefix="operations-loss-") as folder:
        root = Path(folder).resolve()
        current = interpreter(None, None, isolated_profile(root))
        _, legacy, env = archived_plugin(root, current)
        for mode in ("previous", "resume"):
            subprocess.run([sys.executable, "-B", Path(__file__).resolve(), mode, legacy],
                           env=env, cwd=root, timeout=70, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        run()
    else:
        enforce(Path.cwd().name.startswith("operations-loss-") and
                Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "需要独立临时配置")
        sys.addaudithook(offline)
        if sys.argv[1] == "previous":
            previous(Path(sys.argv[2]))
        else:
            resume()
