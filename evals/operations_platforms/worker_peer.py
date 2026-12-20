"""Private in-process HTTP peer for worker-versions.mjs. No system or external profiles."""
import json
import os
from pathlib import Path
import sys
import time
import uuid


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("执行端兼容演练禁止联网或外部进程")


def seed(store, scenario):
    from plugins.operations import login_status

    version, policy = store.policy()
    policy.update(enabled=True, topic="离线兼容演练", goal="只读采集", account_id="fixture")
    policy["modules"]["research"] = True
    store.configure(policy, version)
    store.claim("bootstrap", busy=True)
    login_status.observe(store, dict(worker="bootstrap", state="logged_in", platform="xiaohongshu",
                                    account_id="fixture"))
    # A restored queue may contain records written by a different version.
    extra = None
    if scenario == "legacy-worker":
        extra = uuid.uuid4().hex
        with store.connection() as db:
            db.execute("INSERT INTO commands VALUES (?,NULL,'account',?,'queued',NULL,?,'{}')",
                       (extra, json.dumps({"readonly_inventory": "xiaohongshu_metrics"}), time.time() + 120))
    if scenario == "legacy-server":
        extra = store.enqueue("account", {"readonly_inventory": "unsupported_inventory"})
    probe = store.enqueue("account", {"account_id": "fixture"})
    read = store.enqueue("account", {"readonly_inventory": "xiaohongshu_collection", "operation": "search",
                                     "keyword": "coffee", "limit": 1, "account_id": "fixture"})
    return {"probe": probe, "read": read, "extra": extra}


def summary(store, keys):
    result = {}
    for label, key in keys.items():
        if key:
            command = store.command(key)
            result[label] = {"state": command["state"], "worker": command["worker"], "result": command["result"]}
    with store.connection() as db:
        result["actions"] = db.execute("SELECT count(*) FROM actions").fetchone()[0]
        result["charges"] = db.execute("SELECT count(*) FROM directory.charges").fetchone()[0]
    return result


def run(source, scenario):
    import plugins
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient

    plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import workspaces
    from plugins.operations.dashboard import browser_api, plan_api, worker_api, workspace_api

    app = FastAPI()
    for module in (workspace_api, worker_api, plan_api, browser_api):
        if not Path(module.__file__).resolve().is_relative_to(source):
            raise RuntimeError("插件版本来源错误")
        app.include_router(module.router, dependencies=[Depends(workspace_api.scope_dependency)])
    store = workspaces.Workspaces().store()
    keys = seed(store, scenario)
    print(json.dumps(keys), flush=True)
    with TestClient(app) as client:
        for line in sys.stdin:
            request = json.loads(line)
            if request.get("summary"):
                print(json.dumps(summary(store, keys)), flush=True)
                continue
            response = client.request(request["method"], request["path"], json=request.get("body"))
            print(json.dumps([response.status_code, response.json()]), flush=True)


if __name__ == "__main__":
    if Path.cwd() != Path(os.environ["HOME"]).resolve() or not Path.cwd().parent.name.startswith("operations-versions-"):
        raise RuntimeError("只允许在隔离目录中运行")
    sys.addaudithook(offline)
    run(Path(sys.argv[1]).resolve(), sys.argv[2])
