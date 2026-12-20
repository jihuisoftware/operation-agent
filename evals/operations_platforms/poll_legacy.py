"""Exercise a pre-hint writer on the same isolated topic as current desktop workers."""
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
from select import select
import subprocess
import threading
import time

from package_upgrade import BASE, enforce, interpreter

INTERVAL = 2
WRITER = """
from pathlib import Path
import json, sys, time
from plugins.operations import workspaces

repo, business, topic = sys.argv[1:]
if not Path(workspaces.__file__).resolve().is_relative_to(Path(repo)):
    raise RuntimeError("旧版插件导入位置不符")
directory = workspaces.Workspaces()
if not directory.root.is_relative_to(Path.cwd()):
    raise RuntimeError("非演练业务目录")
store = directory.store(business, topic)
print("ready", flush=True)
if sys.stdin.readline() != "enqueue\\n":
    raise RuntimeError("未收到演练指令")
print(json.dumps([store.enqueue('account', {}), time.monotonic()]))
"""


def enqueue(app, scope, tick):
    python, repo, env = interpreter(app, BASE, dict(os.environ))
    cmd = [*python, "-B", "-c", WRITER, str(repo), scope["business_id"], scope["id"]]
    # First launch may take longer than a sweep. Warm the hints only once
    # the old runtime has opened the topic and is waiting to write.
    with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as writer:
        try:
            ready, _, _ = select([writer.stdout], [], [], 60)
            enforce(ready and writer.stdout.readline() == "ready\n", "旧版进程未就绪")
            enforce(tick() is None and tick() is None, "预热时收到意外命令")
            output, _ = writer.communicate("enqueue\n", timeout=30)
            enforce(writer.returncode == 0, "旧版写入失败")
            return json.loads(output)
        finally:
            if writer.poll() is None:
                writer.kill()


def round_trip(pool, http, account, topics, counter):
    start = threading.Barrier(3, timeout=30)

    def poll(index):
        worker = f"desktop-{index}"
        start.wait()
        reply = http.poll(index, worker, account, counter())
        enforce(set(reply["heartbeat_topics"]) == topics, "未覆盖全部主题")
        return worker, reply["command"], time.monotonic()

    rows = [row for row in pool.map(poll, range(3)) if row[1]]
    enforce(len(rows) <= 1, "同一轮多次领取")
    if rows:
        worker, command, received = rows[0]
        http.ack(worker, command, counter())
        return command["id"], received
    return None


def exercise(http, workspace, app, counter):
    from plugins.operations.worker_rotation import REFRESH_SECONDS

    directory, stores = workspace
    account = stores[0].scope["account"]
    topics = {store.scope["id"] for store in stores}
    cold = stores[-1].scope
    with ThreadPoolExecutor(max_workers=3) as pool:
        def tick():
            return round_trip(pool, http, account, topics, counter)

        old, committed = enqueue(app, cold, tick)
        with directory.connection() as db:
            hint = db.execute("SELECT checked,queued FROM broker_topics WHERE topic=?", (cold["id"],)).fetchone()
            enforce(hint, "旧版写入后缺少主题复查记录")
            enforce(not hint["queued"], "旧版写入已触发新版通知")
            age = time.time() - hint["checked"]
            enforce(0 <= age < REFRESH_SECONDS, f"复查记录已过期或时钟回退 ({age:.3f}s)")
        hot = stores[0].enqueue("account", {})
        started = time.monotonic()
        current = tick()
        enforce(current and current[0] == hot, "新版任务未在首轮领取")
        for turn in range(1, math.ceil(REFRESH_SECONDS / INTERVAL) + 1):
            time.sleep(max(0, started + turn * INTERVAL - time.monotonic()))
            result = tick()
            if result:
                enforce(result[0] == old, "复查领取了其他任务")
                break
        else:
            raise RuntimeError("下次周期复查未发现旧版命令")
        enforce(tick() is None, "确认后再次派发")
    http.verify_ledger(stores, 2)
    print(json.dumps({**http.evidence(), "legacy_build": BASE, "topics": len(stores), "clients": 3,
                      "interval": INTERVAL, "refresh_seconds": REFRESH_SECONDS, "legacy_turn": turn + 1,
                      "legacy_wait_ms": round(1000 * (result[1] - committed), 3),
                      "current_turn": 1, "acknowledged": 2, "duplicates": 0}), flush=True)
