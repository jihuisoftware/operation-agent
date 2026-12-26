"""Verify source-edition backups in separate processes with the pre-change plugin."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
LEGACY = "01ae8f3316d5719e769d8cf3247441c91d4ca035"

SETUP = """
from plugins.operations import organization, portable, source_documents
from plugins.operations.workspaces import Workspaces

directory = Workspaces()
store = directory.store()
business = store.scope["business_id"]
topic = store.scope["id"]
key = store.put("source", {"title":"路线", "text":"九点开放", "truncated":True, "url":"https://example.invalid/walk"})
source, = store.objects("source")
policy = store.policy()[1]
edition = organization.material_id(policy, source)
store.put("content", {"source_ids":[key], "organization_ids":[edition], "title":"行程", "body":"待核对", "asset_ids":[]}, "manuscript")
portable.export_business(directory, business, root / "ordinary.zip")
source_documents._finish_repair(store, policy, "2026-12-26", source, source_documents.prepared("九点开放，节日十点开放"), None)
portable.export_business(directory, business, root / "updated.zip")
"""

OLD = """
from plugins.operations import portable
from plugins.operations.workspaces import Workspaces

assert Path(portable.__file__).resolve().is_relative_to(Path.cwd())
target = Workspaces()
assert portable.restore(target, root / "ordinary.zip")["paused"]
try:
    portable.verify(root / "updated.zip")
except ValueError as exc:
    assert "备份版本" in str(exc)
else:
    raise AssertionError("Old reader would silently discard the original cited text")
"""

CHECK = """
from plugins.operations import content_library, portable
from plugins.operations.workspaces import Workspaces

target = Workspaces()
restored = portable.restore(target, root / "updated.zip")
topic, = [item for item in target.catalog()["topics"] if item["business_id"] == restored["business"]]
store = target.store(restored["business"], topic["id"])
assert restored["paused"] and not store.policy()[1]["enabled"]
assert content_library.detail(store,"manuscript")["content"]["source_refresh"]
assert store.objects("source_revision")[0]["text"]=="九点开放"
assert not store.objects("content_release")
"""


def run(root, home, cwd, script):
    home.mkdir()
    (home / "config.yaml").write_text("{}")
    env = dict(PATH=os.environ["PATH"], HOME=str(home), HERMES_HOME=str(home), HERMES_RUNTIME_DIR=str(home),
               PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT))
    bootstrap = """import sys, plugins
from pathlib import Path
root=Path(sys.argv[1])
plugins.__path__.insert(0, str(Path.cwd() / 'plugins'))
"""
    subprocess.run([sys.executable, "-c", bootstrap + script, str(root)], cwd=cwd, env=env, check=True, timeout=60)


if __name__ == "__main__":
    reader = runpy.run_path(str(Path(__file__).with_name("portable-rollback.py")))["reader"]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        legacy = reader(root, LEGACY)
        run(root, root / "source", ROOT, SETUP)
        run(root, root / "legacy", legacy, OLD)
        run(root, root / "current", ROOT, CHECK)
    print("Old client restored the ordinary backup and refused the extended one. Current client preserved the citation.")
