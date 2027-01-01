"""Alternate two source plugin versions against a private local profile, one process per operation."""
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import ROOT, archived_plugin, enforce, interpreter, isolated_profile
from upgrade_probe import offline


def _execute(prefix, source, module, operation, stage, *, multi_topic=False):
    root = Path.cwd()
    enforce(root.name.startswith(prefix) and Path(os.environ["HOME"]) == root / "home"
            and Path(os.environ["HERMES_HOME"]) == root / "home/profile", "仅使用独立演练目录")
    enforce(source in (ROOT, root / "legacy"), "演练插件目录不正确")
    sys.addaudithook(offline)
    import plugins

    if source == root / "legacy":
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import workspaces

    for item in (workspaces, import_module("plugins.operations." + module)):
        enforce(Path(item.__file__).resolve().is_relative_to(source), "演练插件版本不正确")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(root), "演练数据越界")
    print(json.dumps(stage(directory if multi_topic else directory.store(), operation, json.load(sys.stdin))))


def _run(filename, root, runtime, operation, data):
    python, source, env = runtime
    cmd = [*python, "-B", str(Path(filename).resolve()), operation, str(source)]
    result = subprocess.run(cmd, cwd=root, env=env, input=json.dumps(data), text=True,
                            stdout=subprocess.PIPE, check=True, timeout=60)
    return json.loads(result.stdout)


def replay(filename, prefix, revision, module, operations, stage, *, multi_topic=False):
    if len(sys.argv) == 3:
        operation, source = sys.argv[1:]
        enforce(operation in operations, "未知演练步骤")
        return _execute(prefix, Path(source), module, operation, stage, multi_topic=multi_topic)
    enforce(len(sys.argv) == 1, "演练不接受外部路径")
    with TemporaryDirectory(prefix=prefix) as folder:
        root = Path(folder).resolve()
        active = interpreter(None, None, isolated_profile(root))
        versions = {"active": active, "legacy": archived_plugin(root, active, revision)}
        data = {}
        for operation, version in operations.items():
            data = _run(filename, root, versions[version], operation, data)
            print(operation, "ok")


def paired(filename, prefix, revision, module, stage, compare):
    """Run the same workload twice, starting at the same path with the same seeded IDs."""
    if len(sys.argv) == 3:
        operation, source = sys.argv[1:]
        enforce(operation in ("seed", "measure"), "未知演练步骤")
        return _execute(prefix, Path(source), module, operation, stage)
    enforce(len(sys.argv) == 1, "演练不接受外部路径")
    with TemporaryDirectory(prefix=prefix) as folder:
        root = Path(folder).resolve()
        active = interpreter(None, None, isolated_profile(root))
        legacy = archived_plugin(root, active, revision)
        sample = _run(filename, root, legacy, "seed", {})
        shutil.copytree(root / "home", root / "seed")
        before = _run(filename, root, legacy, "measure", sample)
        (root / "home").rename(root / "baseline")
        (root / "seed").rename(root / "home")
        after = _run(filename, root, active, "measure", sample)
        compare(before, after)
