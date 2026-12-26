"""Run a new isolated operations soak, or reconcile an existing evidence directory."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
from tempfile import mkdtemp
import time

import psutil

from soak_evidence import Journal, NS, review, WEEK

ROOT = Path(__file__).resolve().parents[2]
SUITE = Path(__file__).resolve().parent


def isolate(root):
    # Set these before importing the agent, plugin, test helpers or profile resolution.
    keep = {"PATH", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR", "PATHEXT"}
    for key in set(os.environ) - keep:
        del os.environ[key]
    home = root / "profile"
    home.mkdir()
    (home / "config.yaml").write_text("{}")
    os.environ.update(HOME=str(root), USERPROFILE=str(root), HERMES_HOME=str(home),
                      HERMES_RUNTIME_DIR=str(root / "runtime"), PYTHONDONTWRITEBYTECODE="1",
                      TMPDIR=str(root), TEMP=str(root), TMP=str(root))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))


def preflight(root):
    paths = ["plugins/operations", "evals/operations_platforms", "tests/plugins/test_operations_write_attempts.py"]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", *paths], cwd=ROOT, text=True, timeout=30)
    if not dirty:
        snapshot = root / "snapshot"
        archive = subprocess.check_output(["git", "archive", revision, "plugins/operations"], cwd=ROOT, timeout=30)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as bundle:
            bundle.extractall(snapshot, filter="data")
        import plugins
        plugins.__path__.insert(0, str(snapshot / "plugins"))
    receipt = root / "rollback.log"
    with receipt.open("xb") as log:
        subprocess.run([sys.executable, str(SUITE / "portable-rollback.py")], cwd=ROOT,
                       stdout=log, stderr=subprocess.STDOUT, timeout=150, check=True)
    output = receipt.read_bytes()
    return {"revision": revision, "pinned": not dirty, "rollback": hashlib.sha256(output).hexdigest()}


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("隔离环境禁止网络访问或启动外部进程")


def stop(_signum, _frame):
    raise KeyboardInterrupt


def drive(workload, journal, target, interval):
    process = psutil.Process()
    first = None
    while True:
        begin = time.monotonic_ns()
        journal.before_tick()
        if shutil.disk_usage(workload.root).free < 1024 ** 3:
            journal.phase = "storage"
            raise RuntimeError("磁盘可用空间低于 1 GiB")
        sample = workload.tick()
        item = journal.emit("tick", **sample, rss=process.memory_info().rss, cpu_seconds=time.process_time(),
                            work_ms=(time.monotonic_ns() - begin) / 1e6)
        first = first or item
        elapsed = min(item[k] - first[k] for k in ("monotonic_ns", "wall_ns"))
        if elapsed >= target * NS:
            return
        time.sleep(max(0., interval - (time.monotonic_ns() - begin) / NS))


def execute(root, target, interval):
    isolate(root)
    prepared = preflight(root)
    if target == WEEK and not prepared["pinned"]:
        raise RuntimeError("七天运行需要干净的插件、验收脚本和测试样本")
    sys.addaudithook(offline)
    from soak_workload import Workload
    from plugins.operations import workspace_runtime

    if prepared["pinned"] and not Path(workspace_runtime.__file__).resolve().is_relative_to(root / "snapshot"):
        raise RuntimeError("运营插件未从固定版本加载")
    signal.signal(signal.SIGTERM, stop)
    with (root / "journal.jsonl").open("xb") as output:
        journal = Journal(output)
        journal.emit("start", schema=1, target=target, interval=interval, pid=os.getpid(), **prepared)
        try:
            workload = Workload(root)
            try:
                drive(workload, journal, target, interval)
            finally:
                workload.close()
            journal.emit("end")
        except KeyboardInterrupt:
            journal.emit("interrupted")
            return 130
        except Exception as exc:
            journal.emit("failed", reason=type(exc).__name__, phase=journal.phase)
            raise
    result = review(root)
    (root / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--seconds", type=int, default=60)
    mode.add_argument("--week", action="store_true")
    mode.add_argument("--report", type=Path)
    parser.add_argument("--interval", type=int, default=10)
    parser.add_argument("--parent", type=Path, help="Existing directory for a new, private test directory")
    args = parser.parse_args()
    if not __debug__:
        parser.error("请勿关闭验收断言")
    if args.report:
        try:
            result = review(args.report.resolve())
        except (KeyError, TypeError, ValueError, OSError) as exc:
            parser.error(f"无法核对这次运行的证据：{exc}")
        print(json.dumps(result, indent=2))
        return 0 if result["state"] == "reconciled" else 2
    if not 1 <= args.interval <= 30 or not 1 <= args.seconds < WEEK:
        parser.error("间隔须为 1 至 30 秒，短测须在 1 至 604799 秒之间，七天验收使用 --week")
    root = Path(mkdtemp(prefix="operations-soak-", dir=args.parent)).resolve()
    print(root, flush=True)
    return execute(root, WEEK if args.week else args.seconds, args.interval)


if __name__ == "__main__":
    sys.exit(main())
