"""T17: real SQLite polling, simultaneous desktop clients, and a persistent hot topic."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
import io
import json
from math import ceil
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import threading
import time

import psutil

ROOT = Path(__file__).resolve().parents[2]
BASE = "22d6c749fa"
metrics = ContextVar("operations_poll", default=None)


@dataclass
class Counters:
    opens: int = 0
    lock: float = 0.0


class MeasuredConnection(sqlite3.Connection):
    def execute(self, sql, *args, **kwargs):
        current = metrics.get()
        if current is None or not sql.lstrip().upper().startswith("BEGIN IMMEDIATE"):
            return super().execute(sql, *args, **kwargs)
        started = time.perf_counter()
        try:
            return super().execute(sql, *args, **kwargs)
        finally:
            current.lock += time.perf_counter() - started


def instrument():
    connect = sqlite3.connect

    def measured(*args, **kwargs):
        if current := metrics.get():
            current.opens += 1
            kwargs.setdefault("factory", MeasuredConnection)
        return connect(*args, **kwargs)

    sqlite3.connect = measured


def quantiles(samples):
    ordered = sorted(samples)
    return {name: round(ordered[ceil(len(ordered) * p) - 1], 3)
            for name, p in (("p50", .5), ("p95", .95), ("max", 1))}


def open_groups(samples):
    # A periodic topic sweep affects only a subset of the paced requests.
    # Group after timing so the comparison does not add work to the hot path.
    groups = {}
    for duration, opens, lock in samples:
        groups.setdefault(opens, []).append((duration, lock))
    return [{"opens": opens, "requests": len(rows),
             "poll_p50_ms": quantiles([row[0] for row in rows])["p50"],
             "poll_max_ms": round(max(row[0] for row in rows), 3),
             "transaction_p50_ms": quantiles([row[1] for row in rows])["p50"]}
            for opens, rows in sorted(groups.items())]


def prepare(root, topics):
    from plugins.operations.workspaces import Workspaces

    directory = Workspaces(root)
    first = directory.store()
    scopes = [directory.create("topic-" + str(i), business=first.scope["business_id"]) for i in range(1, topics)]
    stores = [first, *(directory.store(item["business_id"], item["topic_id"]) for item in scopes)]
    for store in stores:
        version, policy = store.policy()
        policy.update(enabled=True, paused=False, goal="调度演练", topic="公开演示")
        policy["modules"]["research"] = True
        store.configure(policy, version)
    return directory, stores


def measure(workspace, clients, rounds, *, loaded=False, interval=0, http=None):
    from plugins.operations.workspace_broker import poll
    directory, stores = workspace
    topics = len(stores)
    account = stores[0].scope["account"]
    acknowledgments, ack_opens, ack_locks = [], [], []
    by_topic = {store.scope["id"]: store for store in stores}
    barrier = threading.Barrier(clients, timeout=60)
    samples, queued, waits, turns = [], {}, [], []
    served = dict.fromkeys(by_topic, 0)
    process = psutil.Process()

    def issue(store, turn):
        queued[store.enqueue("account", {})] = (turn, time.perf_counter())

    def tick(i):
        worker = "desktop-" + str(i)
        counts = Counters()
        barrier.wait()
        start = time.perf_counter()
        if http:
            reply = http.poll(i, worker, account, counts)
        else:
            token = metrics.set(counts)
            try:
                reply = poll(directory, account, worker, False, notify=True, read_protocol=2, write_protocol=1)
            finally:
                metrics.reset(token)
        returned = time.perf_counter()
        elapsed = returned - start
        assert len(reply["heartbeat_topics"]) == topics
        return worker, reply["command"], elapsed * 1000, counts.opens, counts.lock * 1000, returned

    with ThreadPoolExecutor(max_workers=clients) as pool:
        for i in range(2):
            assert not any(row[1] for row in pool.map(tick, range(clients)))
        if loaded:
            for store in stores:
                issue(store, 0)
        rss_start = peak = process.memory_info().rss
        wall, cpu = time.perf_counter(), time.process_time()
        for turn in range(rounds):
            if interval:
                delay = wall + interval * turn - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            responses = list(pool.map(tick, range(clients)))
            # Do not retain command bodies while measuring memory growth.
            samples.extend(row[2:5] for row in responses)
            commands = [(row[0], row[1], row[5]) for row in responses if row[1]]
            assert len(commands) == int(loaded), (turn, len(commands))
            if commands:
                worker, command, returned = commands[0]
                topic = command["scope"]["topic_id"]
                entered, started = queued.pop(command["id"])
                waits.append((returned - started) * 1000)
                served[topic] += 1
                if topic != stores[0].scope["id"]:
                    turns.append(turn - entered + 1)
                if http:
                    ack = Counters()
                    acknowledged = time.perf_counter()
                    http.ack(worker, command, ack)
                    acknowledgments.append((time.perf_counter() - acknowledged) * 1000)
                    ack_opens.append(ack.opens)
                    ack_locks.append(ack.lock * 1000)
                else:
                    by_topic[topic].acknowledge(command["id"], worker, {"state": "logged_out"})
                if topic == stores[0].scope["id"] and (not http or turn + 1 < rounds):
                    issue(stores[0], turn + 1)
                if (turn + 1) % (2 * topics) == 0 and (not http or turn + 1 < rounds):
                    for store in stores[1:]:
                        issue(store, turn + 1)
            peak = max(peak, process.memory_info().rss)
        wall, cpu = time.perf_counter() - wall, time.process_time() - cpu
    opens = sum(row[1] for row in samples)
    result = dict(topics=topics, clients=clients, polls=len(samples), rounds=rounds,
                  opens=opens, opens_per_poll=round(opens / len(samples), 2),
                  poll_ms=quantiles([row[0] for row in samples]), begin_immediate_ms=quantiles([row[2] for row in samples]),
                  cpu_ms=round(cpu * 1000, 1), wall_ms=round(wall * 1000, 1),
                  rss_start_mib=round(rss_start / 2**20, 2), rss_peak_mib=round(peak / 2**20, 2))
    if loaded:
        result.update(queue_ms=quantiles(waits), serviced=list(served.values()),
                      cold_max_turns=max(turns, default=None), cold_unserved=sum(not n for n in list(served.values())[1:]))
    if http:
        result.update(http.evidence())
        if loaded:
            if max(turns, default=0) > topics or queued:
                raise RuntimeError("存在超过完整轮转仍未得到服务的主题")
            result["ack_ms"] = quantiles(acknowledgments)
            result["acknowledged"] = len(acknowledgments)
            result["opens_per_ack"] = round(sum(ack_opens) / len(ack_opens), 2)
            result["ack_begin_immediate_ms"] = quantiles(ack_locks)
        http.verify(stores, served, rounds if loaded else 0)
    if interval:
        result["interval"] = interval
        if http:
            result["open_groups"] = open_groups(samples)
    print(json.dumps(result), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--http-app", type=Path, help="Use the local compact app runtime and loopback clients")
    parser.add_argument("--http-case", help="Topics x clients, e.g. 4x2, or all nine combinations (default 8x3)")
    parser.add_argument("--built-from", help="Full commit of the retained Mac application")
    parser.add_argument("--http-child", type=Path, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--paced", action="store_true")
    mode.add_argument("--load", action="store_true")
    mode.add_argument("--legacy-app", type=Path, help="Verify a v0.3.0 enqueue during the packaged HTTP sweep")
    parser.add_argument("--rounds", type=int, default=112)
    args = parser.parse_args()
    if args.rounds < 100:
        parser.error("At least 100 rounds are needed for this probe")
    if args.http_app:
        from poll_http import CASES, launch, serve
        args.http_case = args.http_case or "8x3"
        if args.http_case not in CASES and (args.http_case != "all" or args.http_child):
            parser.error("HTTP case must be 1, 4 or 8 topics x 1, 2 or 3 clients, or all")
        if args.legacy_app and args.http_case != "8x3":
            parser.error("Legacy discovery uses eight topics and three clients")
        if not args.built_from or args.baseline or args.rounds % 16:
            parser.error("HTTP requires --built-from and complete 16-round load cycles, without --baseline")
        if args.http_child:
            instrument()
            with serve(args, metrics, Counters) as http:
                topics, clients = CASES[args.http_case]
                workspace = prepare(None, topics)
                if args.legacy_app:
                    from poll_legacy import exercise
                    exercise(http, workspace, args.legacy_app, Counters)
                    return
                if args.load:
                    measure(workspace, clients, min(args.rounds, 112), http=http)
                measure(workspace, clients, args.rounds, loaded=args.load, interval=2 if args.paced else 0, http=http)
        else:
            launch(args)
        return
    if args.http_child or args.built_from or args.http_case or args.legacy_app:
        parser.error("Provide --http-app for package measurements")
    with TemporaryDirectory(prefix="ops-polls-") as temp:
        root = Path(temp)
        os.environ.update(HOME=temp, HERMES_HOME=str(root / "home"), HERMES_RUNTIME_DIR=str(root / "runtime"),
                          HERMES_DISABLE_LAZY_INSTALLS="1", UV_OFFLINE="1")
        sys.path.insert(0, str(ROOT))
        if args.baseline:
            import plugins
            data = subprocess.check_output(["git", "archive", BASE, "plugins/operations"], cwd=ROOT, timeout=30)
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as bundle:
                bundle.extractall(root, filter="data")
            plugins.__path__.insert(0, str(root / "plugins"))
        instrument()
        if args.paced:
            measure(prepare(root / "paced", 8), 3, args.rounds, interval=2)
            return
        for topics in (1, 4, 8):
            for clients in (1, 2, 3):
                measure(prepare(root / f"case-{topics}-{clients}", topics), clients, args.rounds, loaded=args.load)


if __name__ == "__main__":
    main()
