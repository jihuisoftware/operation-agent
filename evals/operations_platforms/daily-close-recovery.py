"""Interrupt real SQLite commits on either side of a daily report, then reopen twice."""
from datetime import datetime, timedelta, UTC
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[2]
# Two different operating days, both before the next opening time.
RESUME = datetime(2026, 12, 16, 20, tzinfo=UTC)


def interrupt(store, mode, day):
    from plugins.operations import assistant_flow, daily_tasks, operator_notices, progress, report

    version, policy = store.policy()
    daily_tasks.remember_day(store, day, policy)
    assistant_flow.pin(store, day, "day:" + day)
    assert store.lease("writer", ttl=4)
    assert store.start_run(day, "report", "daily:close", version)
    enqueue, saved = operator_notices.enqueue, progress.saved

    def before_commit(owner, db, kind, *args, **kwargs):
        enqueue(owner, db, kind, *args, **kwargs)
        if kind == "report":
            assert db.in_transaction
            assert db.execute("SELECT count(*) FROM objects WHERE kind IN ('report','report_detail')").fetchone()[0] == 2
            os._exit(73)

    def after_commit(owner, kind, *args):
        if kind == "report":
            os._exit(74)
        saved(owner, kind, *args)

    if mode == "before":
        operator_notices.enqueue = before_commit
    else:
        progress.saved = after_commit
    report.daily_report(store, day)
    raise AssertionError("The selected interruption point was not reached")


def check(directory, records):
    from plugins.operations import report_reader, workspace_runtime

    result = json.loads(workspace_runtime.dispatch(RESUME))
    assert {r["topic_id"] for r in result} == {r["topic"] for r in records}
    for entry in records:
        store = directory.store(entry["business"], entry["topic"])
        snapshot = report_reader.reader(store)["report"]
        detail, = store.objects("report_detail")
        assert snapshot["day"] == entry["day"] and snapshot["id"] == "report:" + entry["day"]
        assert snapshot["details_id"] == detail["id"] and detail["run_id"] == snapshot["run_id"]
        assert snapshot["topic_id"] == entry["topic"] == detail["topic_id"]
        assert snapshot["delayed"] == (entry["mode"] == "before")
        assert snapshot["close_receipt"]["mode"] == ("automatic" if entry["mode"] == "before" else "verified")
        with store.connection() as db:
            runs = [tuple(r) for r in db.execute("SELECT stage,state FROM runs ORDER BY rowid")]
            expected = [("report", "interrupted")] if entry["mode"] == "before" else []
            assert runs == [*expected, ("report", "completed")]
            assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
            assert not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone()
            notices = db.execute("SELECT report_id FROM directory.operator_notices WHERE topic=? AND report_id IS NOT NULL",
                                 (entry["topic"],)).fetchall()
            assert [r[0] for r in notices] == [snapshot["id"]]


def child(root, mode, *arguments):
    env = {"PATH": os.environ["PATH"], "HOME": str(root), "HERMES_HOME": str(root / "profile"),
           "HERMES_RUNTIME_DIR": str(root / "runtime")}
    result = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), mode, *arguments],
                            env=env, cwd=ROOT, timeout=60, check=False)
    expected = {"before": 73, "after": 74, "resume": 0}
    assert result.returncode == expected[mode], (mode, result.returncode)


def exercise(root):
    from plugins.operations.policy import local_day
    from plugins.operations.workspaces import Workspaces

    directory = Workspaces()
    first = directory.store()
    business = first.scope["business_id"]
    second = directory.store(business, directory.create("夜间主题", business=business)["topic_id"])
    records = []
    for store, zone, mode in ((first, "UTC", "before"), (second, "Asia/Shanghai", "after")):
        version, policy = store.policy()
        policy.update(enabled=True, topic=store.scope["name"], goal="隔离日结恢复", timezone=zone,
                      work_start="21:00", work_end="22:00")
        policy["modules"] = {k: k == "report" for k in policy["modules"]}
        store.configure(policy, version)
        day = local_day(policy, RESUME - timedelta(days=1))
        records.append({"topic":store.scope["id"], "business":business, "day":day, "mode":mode})
        child(root, mode, business, store.scope["id"], day)
        assert len(store.objects("report")) == len(store.objects("report_detail")) == int(mode == "after")
    with second.connection() as db:
        expires, = db.execute("SELECT expires FROM leases WHERE id='account'").fetchone()
    time.sleep(max(0, expires - time.time()))
    for _ in range(2):
        child(root, "resume", json.dumps(records))
    print("Two real process exits and two restarts. Two operating days, one regeneration, one verification, "
          "two local notices and zero outbound actions.")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) == 1:
        with TemporaryDirectory(prefix="operations-close-") as temporary:
            os.environ.update(HOME=temporary, HERMES_HOME=str(Path(temporary) / "profile"),
                              HERMES_RUNTIME_DIR=str(Path(temporary) / "runtime"))
            exercise(Path(temporary))
    else:
        root = Path(os.environ["HOME"])
        if (not root.name.startswith("operations-close-") or Path(os.environ["HERMES_HOME"]) != root / "profile"
                or Path(os.environ["HERMES_RUNTIME_DIR"]) != root / "runtime"):
            raise SystemExit("Only disposable profiles are supported")
        from plugins.operations.workspaces import Workspaces
        if sys.argv[1] == "resume":
            check(Workspaces(), json.loads(sys.argv[2]))
        elif sys.argv[1] in ("before", "after"):
            interrupt(Workspaces().store(sys.argv[2], sys.argv[3]), sys.argv[1], sys.argv[4])
        else:
            raise SystemExit("Unexpected exercise mode")
