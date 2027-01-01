"""Private in-process HTTP peer for worker-versions.mjs. No system or external profiles."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("执行端兼容演练禁止联网或外部进程")


def notification(store):
    from plugins.operations import messages, message_review, workflow
    from plugins.operations.notification_intake import _normalize
    from plugins.operations.policy import local_day

    workflow.generate = lambda *_a, **_k: dict(actions=["reply"], reply="离线答复", reason="合成通知")
    items = _normalize("reply", [dict(id="c1", comment_id="c1", note_id="post1", sender_id="user",
                                      text="可以介绍一下吗", content="可以介绍一下吗")])
    messages.read_items(store, "reply", "fixture", items, auto=False, day=local_day(store.policy()[1]))
    row, = messages.listing(store)["items"]
    for operation in ("generate", "approve", "execute"):
        revision = messages.detail(store, row["id"])["revision"]
        message_review.decide(store, row["id"], {"operation": operation, "revision": revision})
    return {"notification": messages.detail(store, row["id"])["history"][-1]["command"]}


def seed(store, scenario):
    from plugins.operations import login_status

    version, policy = store.policy()
    policy.update(enabled=True, topic="离线兼容演练", goal="只读采集", account_id="fixture")
    policy["modules"]["research"] = True
    if scenario.startswith("notice-"):
        policy["modules"]["dm"] = True
    store.configure(policy, version)
    store.claim("bootstrap", busy=True)
    login_status.observe(store, dict(worker="bootstrap", state="logged_in", platform="xiaohongshu",
                                    account_id="fixture"))
    if scenario.startswith("notice-"):
        return notification(store)
    # A restored queue may contain records written by a different version.
    extra = None
    if scenario == "legacy-worker":
        extra = uuid.uuid4().hex
        with store.connection() as db:
            db.execute("INSERT INTO commands VALUES (?,NULL,'account',?,'queued',NULL,?,'{}')",
                       (extra, json.dumps({"readonly_inventory": "xiaohongshu_metrics"}), time.time() + 120))
    if scenario == "legacy-server":
        from plugins.operations import manual_platforms
        manual_platforms.change(store.workspace, dict(
            action="add_platform", name="旧版站点", account_id=store.scope["account"],
            business_id=store.scope["business_id"], url="https://books.example/return#access_token=FixtureShortcutOnly"))
        extra = store.enqueue("account", {"readonly_inventory": "unsupported_inventory"})
    probe = store.enqueue("account", {"account_id": "fixture"})
    read = store.enqueue("account", {"readonly_inventory": "xiaohongshu_collection", "operation": "search",
                                     "keyword": "coffee", "limit": 1, "account_id": "fixture"})
    return {"probe": probe, "read": read, "extra": extra}


def summary(store, keys):
    result = {}
    if "notification" in keys:
        from plugins.operations import message_review, messages
        from plugins.operations.policy import local_day
        version, policy = store.policy()
        result["tick"] = message_review.execute_approved_notifications(store, policy, local_day(policy), version)
        result["flow"] = messages.listing(store)["items"][0]["flow_state"]
    for label, key in keys.items():
        if key:
            command = store.command(key)
            result[label] = {"state": command["state"], "worker": command["worker"], "result": command["result"]}
    with store.connection() as db:
        result["actions"] = db.execute("SELECT count(*) FROM actions").fetchone()[0]
        result["charges"] = db.execute("SELECT count(*) FROM directory.charges").fetchone()[0]
        if "notification" in keys:
            result["permits"] = db.execute("SELECT consumed FROM legacy_write_claims WHERE command_id=?",
                                           (keys["notification"],)).fetchone()[0]
    return result


def contention(store):
    directory = store.workspace
    scope = directory.create("占用中的主题", business=store.scope["business_id"])
    sibling = directory.store(scope["business_id"], scope["topic_id"])
    return iter([(directory.path, "IMMEDIATE"), (sibling.path, "EXCLUSIVE")])


def respond(client, request, locks):
    lock = next(locks, None) if request["path"] == "/workspaces/worker/poll" else None
    if not lock:
        return client.request(request["method"], request["path"], json=request.get("body"))
    path, mode = lock
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("BEGIN " + mode)
        return client.request(request["method"], request["path"], json=request["body"])


def lock_after_claim(client, request, store, captured):
    """Compete for the real directory immediately after the durable command becomes visible."""
    from unittest.mock import patch
    from plugins.operations.store import Store

    connection = Store.connection
    with closing(sqlite3.connect(store.workspace.path, timeout=0, check_same_thread=False)) as writer:
        @contextmanager
        def observe(topic):
            with connection(topic) as db:
                yield db
            if writer.in_transaction or topic.path != store.path:
                return
            row = writer.execute("SELECT command_id FROM account_leases WHERE worker=?",
                                 (request["body"]["worker"],)).fetchone()
            if row and row[0] not in captured:
                writer.execute("BEGIN EXCLUSIVE")
                captured.add(row[0])

        with patch.object(Store, "connection", observe):
            response = client.request(request["method"], request["path"], json=request["body"])
        if writer.in_transaction:
            assert response.status_code == 200 and response.json()["command"]["id"] in captured
        return response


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
    locks = contention(store) if scenario == "busy-recovery" else iter(())
    keys = seed(store, scenario)
    captured = set()
    print(json.dumps(keys), flush=True)
    with TestClient(app) as client:
        for line in sys.stdin:
            request = json.loads(line)
            if request.get("summary"):
                if scenario == "late-lock":
                    assert captured == {keys["probe"], keys["read"]}
                print(json.dumps(summary(store, keys)), flush=True)
                continue
            if (scenario == "notice-takeover" and request["path"].startswith("/worker/message-review-check?")
                    and request["body"].get("submitting")):
                from plugins.operations import readiness
                readiness.takeover(store, "operator", True)
                readiness.takeover(store, "operator", False)
            if scenario == "late-lock" and request["path"] == "/workspaces/worker/poll":
                response = lock_after_claim(client, request, store, captured)
            else:
                response = respond(client, request, locks)
            print(json.dumps([response.status_code, response.json()]), flush=True)


if __name__ == "__main__":
    if Path.cwd() != Path(os.environ["HOME"]).resolve() or not Path.cwd().parent.name.startswith("operations-versions-"):
        raise RuntimeError("只允许在隔离目录中运行")
    sys.addaudithook(offline)
    run(Path(sys.argv[1]).resolve(), sys.argv[2])
