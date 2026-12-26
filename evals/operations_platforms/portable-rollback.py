"""Offline transfer, interrupted install, legacy readers and return to the working tree."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
BASE = "1992246c0c7014377bc097153f0225288217bcbb"
V2 = "a410f5708ecce3ffee01637bacd789fe32764c42"
V5 = "061d005e671a09265da04e121cdeec7e687ab126"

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


def reader(root, revision):
    legacy = root / revision
    legacy.mkdir()
    package = subprocess.check_output(["git", "archive", revision, "plugins/operations"], cwd=ROOT, timeout=30)
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:") as bundle:
        bundle.extractall(legacy, filter="data")
    return legacy


def interrupted_restore(root, env, revisions):
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces

    Workspaces(root / "unchanged")
    before = Workspaces(root / "destination").catalog()
    result = subprocess.run([sys.executable, "-c", INTERRUPT, str(root)], cwd=root, env=env, check=False, timeout=60)
    assert result.returncode == 73
    destination = Workspaces(root / "destination")
    assert destination.catalog() == before
    restored = portable.restore(destination, root / "migration.zip")
    for revision in revisions:
        subprocess.run([sys.executable, "-c", OLD_READER, str(root)], cwd=reader(root, revision),
                       env=env, check=True, timeout=60)
    return restored


def phone_history(root, env):
    from uuid import uuid4
    from plugins.operations import messages, portable, shared_inbox
    from plugins.operations.execution.quality import report
    from plugins.operations.policy import local_day
    from plugins.operations.report import daily_report
    from plugins.operations.report_reader import reader as daily_reader
    from plugins.operations.workspaces import Workspaces
    from tests.plugins import test_operations_shared_inbox as shared
    from tests.plugins.test_operations_principal_ledger import setup

    store = setup(Workspaces(root / "source"), shared.ACCOUNT)
    version, policy = store.policy()
    policy["receive"] = {"reply": True, "dm": False, "follow": False}
    store.configure(policy, version)
    day = local_day(policy)
    scope = store.scope
    context = dict(epoch=scope["run_epoch"], account=scope["account"])
    for native in ("comment1", "comment2"):
        shared.web(store, comment=native)
        prep = shared_inbox.handle(store, dict(context, action="prepare"))
        source = shared_inbox.handle(store, dict(context, action="receive", device=shared.DEVICE,
            event=str(uuid4()), post=shared.POST, comment=native, principal=prep["principal"],
            version=prep["version"], review=prep["review"]))
        message = source["message"]
        choice, = messages.detail(store, message)["phone_reply"]["choices"]
        shared_inbox.handle(store, dict(action="assign_reply", message=message, review=choice["review"]))
    snapshot = daily_report(store, day)
    token = messages.detail(store, message)["phone_reply"]["review"]
    shared_inbox.handle(store, dict(action="record_reply", message=message, review=token))
    original = daily_reader(store, record=snapshot["id"])["report"]["markdown"]
    assert "新增人工登记 1 条" in original
    path = root / "migration.zip"
    portable.export_business(store.workspace, scope["business_id"], path)
    assert portable.verify(path)["schema"] == 6
    assert interrupted_restore(root, env, (BASE, V5))["pending"] == 1
    restored = Workspaces(root / "destination").store(scope["business_id"], scope["id"])
    assert daily_reader(restored, record=snapshot["id"])["report"]["markdown"] == original
    stats = report(restored, day)["phone_replies"]
    assert stats["transferred"] == stats["activity"]["reported"] == stats["activity"]["held"] == 1
    assert stats["activity"]["assigned"] == 2 and stats["pending"]["total"] == 0
    assert restored.scope["paused"] and not restored.claim("web") and not messages.listing(restored)["items"]
    print("v6 recovery: interrupted restore retried, v1 and v5 readers refused, 2 assignments, 1 late result, 1 pending")


def exercise(root, *, drift=None):
    sys.path.insert(0, str(ROOT))
    os.environ.update(HOME=str(root), HERMES_HOME=str(root / "isolated"), HERMES_RUNTIME_DIR=str(root / "runtime"))
    from plugins.operations import portable, portable_effects
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_principal_ledger import setup, DAY
    from tests.plugins.test_operations import action
    from tests.plugins.test_operations_publication_independence import manuscript

    from plugins.operations.execution import layout_holds
    from tests.plugins.test_operations_write_attempts import grant, poll

    layout = drift in ("publish", "legacy_comment")
    kind = "publish" if drift == "publish" else "comment"
    expected = 2 if layout else 1
    env = {key: os.environ[key] for key in ("PATH", "HOME", "HERMES_HOME", "HERMES_RUNTIME_DIR")}
    env.update(PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    store = setup(Workspaces(root / "source"))
    business = store.scope["business_id"]
    store.workspace.create("第二主题", business=business)
    proposal = manuscript("original") if kind == "publish" else action()
    action_id = store.reserve_action(proposal, 1, DAY)
    if drift:
        command = poll(store)["command"]
        fields = {} if kind == "publish" else {"comment_baseline": {"target": proposal["target"], "ids": []}}
        grant(store, command, **fields)
        store.acknowledge(command["id"], "web", {"state": "unknown", "error_code": layout_holds.DRIFT[kind],
                          "submitted": True, "dispatch_state": "submission_started"}, write_attempt=command["write_attempt"])
        if drift == "legacy_comment":
            # A legacy hold without a command binding cannot be scoped to one note.
            store.put("block", {"kind": kind, "action_id": action_id, "version": 1, "error_code": layout_holds.DRIFT[kind]})
    else:
        assert store.claim("web")
    result = portable.export_business(store.workspace, business, root / "migration.zip")
    assert result["pending"] == expected
    report = interrupted_restore(root, env, (BASE, V2) if layout else (BASE,))
    assert report["paused"] and report["topics"] == 2 and report["pending"] == expected
    reopened = Workspaces(root / "destination")
    with reopened.connection() as db:
        assert portable_effects.summary(db, business) == {"pending": expected}
        assert db.execute("PRAGMA user_version").fetchone()[0] == (3 if layout else 2)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    restored = reopened.store(business, store.scope["id"])
    assert restored.scope["paused"] and not restored.claim("web")
    request = dict(business=business, epoch=reopened.catalog()["run_epoch"])
    entries = portable_effects.review(reopened, dict(request, action="list"))["items"]
    if drift == "comment":
        original, = entries
        assert original["operation"] == "comment" and original["state"] == "pending"
        assert not restored.blocked("comment", 1)
        with restored.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        print("Comment held for result review only, no global layout freeze, no command or permit.")
        return
    if layout:
        assert restored.blocked(kind, 1)
        original, = [r for r in entries if r["operation"] == kind]
        check, = [r for r in entries if r["operation"] == kind + "_layout"]
        assert check["awaiting_result"] and not check["review"]
        reviewed = portable_effects.review(reopened, dict(request, action="resolve", id=original["id"], outcome="applied"))
        assert restored.blocked(kind, 1)
        check, = [r for r in reviewed["items"] if r["operation"] == kind + "_layout"]
        result = portable_effects.review(reopened, dict(request, action="review_layout", id=check["id"], review=check["review"]))
        assert result["counts"] == {"reviewed": 1, "applied": 1}
        with restored.connection() as db:
            assert not layout_holds.summary(db, kind)
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        print("v3 recovery:", drift, "both legacy readers refused the archive and directory. Separate reviews, zero commands or grants.")
        return
    print("Abrupt exit after first link: no partial business, retry installed two paused topics.")
    print("v0.3.0 opened an ordinary directory, refused the protected directory and archive.")
    print("Current plugin reopened with one pending record, no executable command, integrity ok.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="operations-rollback-") as temp:
        exercise(Path(temp))
    for kind in ("comment", "publish", "legacy_comment"):
        with TemporaryDirectory(prefix="operations-rollback-") as temp:
            exercise(Path(temp), drift=kind)
    with TemporaryDirectory(prefix="operations-rollback-") as temp:
        root = Path(temp).resolve()
        os.environ.update(HOME=str(root), HERMES_HOME=str(root / "isolated"), HERMES_RUNTIME_DIR=str(root / "runtime"))
        phone_history(root, dict(PATH=os.environ["PATH"], HOME=str(root), HERMES_HOME=str(root / "isolated"),
                                 HERMES_RUNTIME_DIR=str(root / "runtime"), PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT)))
