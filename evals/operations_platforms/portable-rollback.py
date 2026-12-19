"""Offline transfer, interrupted install, v0.3.0 reader and return to the working tree."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
BASE = "1992246c0c7014377bc097153f0225288217bcbb"

OLD_READER = """
import sys, plugins
from pathlib import Path
plugins.__path__.insert(0, str(Path.cwd() / 'plugins'))
from plugins.operations import portable, workspaces
assert Path(workspaces.__file__).resolve().is_relative_to(Path.cwd())
root = Path(sys.argv[1])
workspaces.Workspaces(root / 'unchanged')
try:
    workspaces.Workspaces(root / 'destination')
except ValueError as exc:
    assert '数据格式已变化' in str(exc)
else:
    raise AssertionError('Old client opened a directory with restored effects')
try:
    portable.verify(root / 'migration.zip')
except ValueError as exc:
    assert '备份版本' in str(exc)
else:
    raise AssertionError('Old client accepted a new transfer format')
"""

INTERRUPT = """
import os, sys
from pathlib import Path
from plugins.operations import portable
from plugins.operations.workspaces import Workspaces
root = Path(sys.argv[1])
publish = portable.publish_exclusive
def stop_after_first_link(source, target):
    publish(source, target)
    if target.suffix == '.db':
        os._exit(73)
portable.publish_exclusive = stop_after_first_link
portable.restore(Workspaces(root / 'destination'), root / 'migration.zip')
"""


def exercise(root):
    sys.path.insert(0, str(ROOT))
    os.environ.update(HOME=str(root), HERMES_HOME=str(root / "isolated"), HERMES_RUNTIME_DIR=str(root / "runtime"))
    from plugins.operations import portable, portable_effects
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_principal_ledger import setup, DAY
    from tests.plugins.test_operations import action

    legacy = root / "v030"
    legacy.mkdir()
    package = subprocess.check_output(["git", "archive", BASE, "plugins/operations"], cwd=ROOT, timeout=30)
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:") as bundle:
        bundle.extractall(legacy, filter="data")
    env = {key: os.environ[key] for key in ("PATH", "HOME", "HERMES_HOME", "HERMES_RUNTIME_DIR")}
    env.update(PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    store = setup(Workspaces(root / "source"))
    business = store.scope["business_id"]
    store.workspace.create("第二主题", business=business)
    store.reserve_action(action(), 1, DAY)
    assert store.claim("web")
    result = portable.export_business(store.workspace, business, root / "migration.zip")
    assert result["pending"] == 1
    Workspaces(root / "unchanged")
    before = Workspaces(root / "destination").catalog()
    process = subprocess.run([sys.executable, "-c", INTERRUPT, str(root)], cwd=root, env=env, check=False, timeout=60)
    assert process.returncode == 73
    destination = Workspaces(root / "destination")
    assert destination.catalog() == before
    report = portable.restore(destination, root / "migration.zip")
    assert report["paused"] and report["topics"] == 2 and report["pending"] == 1
    subprocess.run([sys.executable, "-c", OLD_READER, str(root)], cwd=legacy, env=env, check=True, timeout=60)
    reopened = Workspaces(root / "destination")
    with reopened.connection() as db:
        assert portable_effects.summary(db, business) == {"pending": 1}
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    restored = reopened.store(business, store.scope["id"])
    assert restored.scope["paused"] and not restored.claim("web")
    print("Abrupt exit after first link: no partial business, retry installed two paused topics.")
    print("v0.3.0 opened an ordinary directory, refused the protected directory and archive.")
    print("Current plugin reopened with one pending record, no executable command, integrity ok.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="operations-rollback-") as temp:
        exercise(Path(temp))
