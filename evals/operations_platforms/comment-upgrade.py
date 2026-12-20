"""Open one inbox with the last unnumbered plugin, upgrade, roll back, then re-open."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from package_upgrade import ROOT, archived_plugin, enforce, interpreter
from upgrade_inbox import register
from upgrade_probe import offline

PRIOR = "4a1e0842b8d7efb24bc72b044bdb06ae5d64fdf1"


def run(root):
    home = root / "home"
    home.mkdir()
    current = interpreter(None, None, {
        "PATH": os.defpath, "HOME": str(home), "HERMES_HOME": str(home / "profile"),
        "HERMES_RUNTIME_DIR": str(home / "runtime"), "HERMES_DISABLE_LAZY_INSTALLS": "1",
        "UV_OFFLINE": "1", "PYTHONDONTWRITEBYTECODE": "1",
    })
    previous = archived_plugin(root, current, PRIOR)
    for stage in ("before", "upgrade", "rollback", "return"):
        python, _, env = previous if stage in ("before", "rollback") else current
        subprocess.run([*python, "-B", Path(__file__).resolve(), stage], env=env, cwd=root, check=True, timeout=60)


def exercise(stage):
    import plugins

    legacy = stage in ("before", "rollback")
    base = Path.cwd() / "legacy" if legacy else ROOT
    if legacy:
        plugins.__path__.insert(0, str(base / "plugins"))
    from plugins.operations import shared_inbox, workspaces

    enforce(Path(shared_inbox.__file__).resolve().is_relative_to(base), "未加载指定版本")
    store = workspaces.Workspaces().store()
    enforce(store.workspace.root.is_relative_to(Path.cwd()), "业务库不在临时目录")
    if stage == "before":
        register(store, enforce)
    original, retired = json.loads(Path("phone-comment-fixture.json").read_text())

    def send(share, action="receive", **fields):
        return shared_inbox.handle(store, {**share, "action": action, **fields})

    peer = Path("peer.json")
    if stage == "before":
        other = dict(original, event=str(uuid4()), device=original["device"][:8] + "d" * 56)
        result = send(other)
        enforce(result["state"] == "linked" and "sequence" not in result, "必须由未编号的旧版创建")
        peer.write_text(json.dumps(other))
        send(original, event=str(uuid4()), comment="")
        return
    other = json.loads(peer.read_text())
    rows = shared_inbox.listing(store)["items"]
    if stage == "rollback":
        # This code imports the original writer, including its positional INSERT.
        shared_inbox.handle(store, {"action": "withdraw", "id": rows[0]["id"]})
        send(other, event=str(uuid4()), comment="another")
        return
    expected = [(1, 3), (2, 2), (1, 1)] if stage == "upgrade" else [(2, 4), (2, 2), (1, 1)]
    enforce([(row["phone"], row["sequence"]) for row in rows] == expected, "历史线索编号被复用或改变")
    for device, event in enumerate((original, other), start=1):
        enforce(send(event, "receipt") == dict(state="linked", phone=device, sequence=device), "找回了其他来源")
    enforce(send(retired, "receipt") == {"state": "withdrawn"}, "撤回被撤销")
    with store.connection() as db:
        enforce(not db.execute("PRAGMA directory.foreign_key_check").fetchone(), "编号引用损坏")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone(), "产生执行动作")
    print(stage, expected, "original receipts verified, no action")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with TemporaryDirectory(prefix="comment-upgrade-") as folder:
            run(Path(folder).resolve())
    else:
        enforce(Path.cwd().name.startswith("comment-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home"
                and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "仅可使用临时演练配置")
        sys.addaudithook(offline)
        exercise(sys.argv[1])
