"""Run from this repository with the test interpreter. No Gateway or external account required."""
from __future__ import annotations

import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, time


def inspect_runtime(root: Path) -> dict:
    os.environ.update(HERMES_HOME=str(root / "profile"), HERMES_RUNTIME_DIR=str(root / "runtime"),
                      HERMES_DISABLE_LAZY_INSTALLS="1", UV_OFFLINE="1")
    Path(os.environ["HERMES_HOME"]).mkdir()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fastapi import FastAPI
    from hermes_constants import get_hermes_home
    from plugins.operations.dashboard.plugin_api import router
    from plugins.operations.worker_heartbeat import connected, heartbeat
    from plugins.operations.workspace_broker import poll
    from plugins.operations.workspace_execution import claim_account, release_account
    from plugins.operations.workspaces import Workspaces

    if get_hermes_home().resolve() != root / "profile":
        raise RuntimeError("需要全新的临时 Profile")
    app = FastAPI()
    app.include_router(router)
    paths = {p: methods for p, methods in app.openapi()["paths"].items() if not p.startswith("/debug")}
    result = {"paths": len(paths), "methods": {
        m: sum(m in methods for methods in paths.values()) for m in ("get", "post", "put", "patch", "delete")}}
    directory = Workspaces()
    store = directory.store()
    with store.connection() as db:
        for schema in ("main", "directory", "operator"):
            count = db.execute(f"SELECT count(*) FROM {schema}.sqlite_master "
                               "WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
            result[schema] = {"tables": count, "journal": db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]}
        db.execute("BEGIN IMMEDIATE")
        a = dict(id="a", kind="account", expires=time() + 60, payload="{}", action_id=None)
        b = dict(a, id="b", kind="verify")
        lease = [claim_account(store, db, a, "worker-a"), claim_account(store, db, b, "worker-b")]
        release_account(store, db, "a", "worker-a")
        lease.append(claim_account(store, db, b, "worker-b"))
        result["lease_first_second_after_release"] = lease
        heartbeat(db, "w", True)
        result["wake_connected"] = connected(db, "w")
        result["ordinary_rows"] = db.execute("SELECT count(*) FROM workers WHERE id='w'").fetchone()[0]
        db.rollback()

    calls = 0

    def count_open(event, _args):
        nonlocal calls
        if event == "sqlite3.connect":
            calls += 1

    sys.addaudithook(count_open)
    result["poll"] = []
    for topics in (1, 4, 8):
        while len(directory.catalog()["topics"]) < topics:
            directory.create(f"topic-{len(directory.catalog()['topics'])}", business=store.scope["business_id"])
        durations, opens = [], []
        for attempt in range(8):
            calls = 0
            start = perf_counter()
            reply = poll(directory, store.scope["account"], "example", False, notify=True)
            elapsed = (perf_counter() - start) * 1000
            if reply["command"] or len(reply["heartbeat_topics"]) != topics:
                raise RuntimeError("探针要求空队列和预期数量的主题")
            if attempt:
                durations.append(round(elapsed, 2))
                opens.append(calls)
        result["poll"].append({"topics": topics, "opens": opens, "ms": durations, "median_ms": median(durations)})
    return result


if __name__ == "__main__":
    with TemporaryDirectory(prefix="operations-audit-") as name:
        print(json.dumps(inspect_runtime(Path(name).resolve()), ensure_ascii=False, indent=2))
