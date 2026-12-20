"""Exercise the packaged Mac Android file workflow without contacting an Android device."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

PREVIOUS = "62a9439f58149e36be16be2ab40c9036b4901db3"
PROBES = {"seed": [], "upgrade": ["partial", "incomplete", "changed"],
          "rollback": ["saved"], "return": ["incomplete", "saved"]}


def seed(repo):
    from PIL import Image
    from plugins.operations import workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(repo), "未使用包内插件")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(Path.cwd()), "未使用演练配置")
    store = directory.store()
    buf = io.BytesIO()
    Image.new("RGB", (64, 72), "teal").save(buf, format="PNG")
    digest = store.add_asset("演练原图.png", buf.getvalue(), True)
    Path("lesson-directory").write_text(str(directory.path.relative_to(Path.cwd())))
    Path("asset-id").write_text(digest)


def verify(root, stage, digest):
    records = [json.loads(line) for line in (root / "observations").read_text().splitlines()]
    identity = (root / "transfer-id").read_text()
    enforce([r["action"] for r in records].count("write") == 1, "发生重复写入")
    enforce(all(r.get("id") == identity for r in records), "出现意外操作或原位置改变")
    probes = [r["state"] for r in records if r.get("stage") == stage]
    enforce(probes == PROBES[stage], "未按预期核对原位置")
    raw = (root / "home/desktop-data/android-bindings.json").read_text()
    enforce("OfflineFixture71" not in raw, "登记文件保留了原始设备号")
    registry = json.loads(raw)
    if stage in ("seed", "upgrade"):
        item, = registry["pending"]
        enforce(item["id"] == identity and not registry.get("copies"), "没有保留原待核对记录")
        if stage == "upgrade":
            enforce(item.get("issue") == "changed", "未保存最近一次内容不符的记录")
    else:
        item, = registry["copies"]
        enforce(not registry.get("pending") and item["id"] == identity and item["status"] == "saved",
                "恢复结果不是原图的唯一回执")
        enforce(digest not in raw and "issue" not in item, "完成记录未清理摘要或过期提示")
    print(stage, "one original write, verified probes:", probes, flush=True)


def install_transport(root, node, fixture):
    enforce(not any(char.isspace() for char in str(node)), "请选择路径不含空格的 Node 22")
    target = root / "home/Library/Android/sdk/platform-tools/adb"
    target.parent.mkdir(parents=True)
    source = Path(__file__).with_name(fixture).read_text()
    with target.open("x") as script:
        script.write(f"#!{node}\n{source}")
    target.chmod(0o700)


def run(root, args):
    env = isolated_profile(root)
    node = args.desktop_node.resolve(strict=True)
    commit = build_commit(args.app, args.built_from)
    interpreter(args.app, commit, env)
    python, repo, variables = interpreter(args.legacy_app, PREVIOUS, env)
    subprocess.run([*python, "-B", Path(__file__).resolve(), "--seed", repo], cwd=root, env=variables,
                   timeout=90, check=True)
    digest = (root / "asset-id").read_text()
    install_transport(root, node, "package-transfer-device.cjs")
    for stage, probes in PROBES.items():
        old = stage in ("seed", "rollback")
        bundle = args.legacy_app if old else args.app
        plan = dict(stage=stage, digest=digest, probes=probes)
        (root / "transfer.json").write_text(json.dumps(plan))
        command = [node, Path(__file__).with_name("package-window.mjs").resolve(), bundle.resolve(strict=True),
                   PREVIOUS if old else commit, stage, "--phone-transfer"]
        if args.simulate_focus:
            command.append("--simulate-focus")
        subprocess.run(command, cwd=root, env=env, timeout=310, check=True)
        verify(root, stage, digest)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--seed"]:
        enforce(Path.cwd().name.startswith("operations-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home"
                and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "仅限隔离演练")
        sys.addaudithook(offline)
        seed(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--legacy-app", type=Path, required=True)
        parser.add_argument("--desktop-node", type=Path, required=True)
        parser.add_argument("--simulate-focus", action="store_true", help="Simulate focus only in this disposable window")
        parser.add_argument("--built-from")
        with TemporaryDirectory(prefix="operations-upgrade-") as folder:
            run(Path(folder).resolve(), parser.parse_args())
