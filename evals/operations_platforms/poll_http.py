"""T17 loopback-only measurement of the packaged, authenticated desktop worker routes."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.parse import urlencode

from package_upgrade import ROOT, enforce, interpreter, runtime

POLL = "/api/plugins/operations/workspaces/worker/poll"
ACK = "/api/plugins/operations/worker/ack"
HOST = "127.0.0.1"
CASES = {f"{topics}x{clients}": (topics, clients) for topics in (1, 4, 8) for clients in (1, 2, 3)}


def launch(args):
    ref = args.built_from
    enforce(re.fullmatch("[a-f0-9]{40}", ref), "请指定 40 位构建提交")
    actual = subprocess.check_output(["git", "rev-parse", "--verify", ref + "^{commit}"],
                                     cwd=ROOT, text=True, timeout=10).strip()
    enforce(actual == ref, "本地仓库缺少此提交")
    app = args.http_app.resolve(strict=True)
    payload = app / "Contents/Resources/agent-payload"
    manifest = json.loads((payload / "manifest.json").read_bytes())
    for case in CASES if args.http_case == "all" else [args.http_case]:
        run_case(args, app, payload / manifest["runtime"]["commands"]["hermes"], case)


def run_case(args, app, launcher, case):
    # One profile per size prevents an earlier layout from warming or
    # invalidating other groups. Idle and loaded polls share the same sockets.
    ref = args.built_from
    with TemporaryDirectory(prefix="ops-http-") as temp:
        root = Path(temp).resolve()
        profile = root / "profile"
        profile.mkdir()
        (profile / "config.yaml").write_text("{}")
        env = dict(PATH=os.defpath, HOME=str(root), HERMES_HOME=str(profile), TMPDIR=str(root),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", HERMES_DISABLE_LAZY_INSTALLS="1",
                   UV_OFFLINE="1", npm_config_offline="true")
        python, _, worker_env = interpreter(app, ref, env)
        # Use this application's own launcher and only the disposable profile.
        subprocess.run([launcher, "gateway", "stop"], cwd=root, check=True, timeout=60,
                       env={**env, "HERMES_RUNTIME_DIR": worker_env["HERMES_RUNTIME_DIR"]},
                       stdout=subprocess.DEVNULL)
        cmd = [*python, "-B", str(Path(__file__).with_name("poll-matrix.py").resolve()),
               "--http-app", str(app), "--http-child", str(root), "--built-from", ref, "--rounds", str(args.rounds),
               "--http-case", case]
        if args.load:
            cmd.append("--load")
        if args.paced:
            cmd.append("--paced")
        if args.legacy_app:
            cmd.extend(["--legacy-app", str(args.legacy_app.resolve(strict=True))])
        subprocess.run(cmd, cwd=root, env=worker_env, check=True, timeout=180 + args.rounds * 5)


def measured_app(app, metrics, counter):
    async def serve_request(scope, receive, send):
        if scope["method"] != "POST" or scope["path"] not in (POLL, ACK):
            await send({"type": "http.response.start", "status": 404, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        # ContextVars follow the request through the FastAPI thread pool.
        counts = counter()
        token = metrics.set(counts)

        async def measured_send(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).extend([
                    (b"x-lab-opens", str(counts.opens).encode()),
                    (b"x-lab-lock", str(counts.lock).encode())])
            await send(message)

        try:
            await app(scope, receive, measured_send)
        finally:
            metrics.reset(token)
    return serve_request


class DesktopClients:
    def __init__(self, port, module, ref, clients):
        self.ref = ref
        self.headers = {module._SESSION_HEADER_NAME: module._SESSION_TOKEN, "Content-Type": "application/json"}
        self.clients = [HTTPConnection(HOST, port, timeout=30) for _ in range(clients)]
        self.expected = {}
        self.connections = set()

    def close(self):
        for client in self.clients:
            client.close()

    def check_auth(self):
        client = self.clients[0]
        for path in (POLL, ACK):
            client.request("POST", path, b"{}", {"Content-Type": "application/json"})
            response = client.getresponse()
            response.read()
            enforce(response.status in (401, 403), f"无令牌请求被意外接受或未到达鉴权层 ({response.status})")

    def request(self, index, path, body, counts=None):
        client = self.clients[index]
        client.request("POST", path, json.dumps(body), self.headers)
        response = client.getresponse()
        payload = response.read()
        enforce(response.status == 200, f"私有接口失败 ({response.status})")
        if counts is not None:
            counts.opens = int(response.getheader("x-lab-opens"))
            counts.lock = float(response.getheader("x-lab-lock"))
            enforce(counts.opens > 0, "轮询没有采集到数据库连接")
            self.connections.add(client.sock.getsockname())
        return json.loads(payload)

    def poll(self, index, worker, account, counts):
        return self.request(index, POLL, dict(worker=worker, account_id=account, busy=False,
                            operator_notices=True, read_protocol=2, write_protocol=1), counts)

    def ack(self, worker, command, counts):
        enforce(command["kind"] == "account" and command["id"] not in self.expected, "出现重复或非演练命令")
        scope = command["scope"]
        query = urlencode({key: scope[key] for key in ("business_id", "topic_id")})
        body = {key: command[key] for key in ("id", "read_attempt", "write_attempt") if key in command}
        body.update(worker=worker, result={"state": "logged_out"})
        reply = self.request(int(worker.split("-")[-1]), ACK + "?" + query, body, counts)
        enforce(reply == {"ok": True}, "未收到确认")
        self.expected[command["id"]] = (scope["topic_id"], worker)

    def evidence(self):
        enforce(len(self.connections) >= len(self.clients), "未观测到所有客户端的独立连接")
        return {"transport": "loopback_http", "build": self.ref, "authenticated": True,
                "tcp_connections": len(self.connections)}

    def verify_ledger(self, stores, rounds):
        received = len(self.expected)
        for store in stores:
            with store.connection() as db:
                for row in db.execute("SELECT id,worker,state,kind FROM commands"):
                    enforce(row["kind"] == "account" and row["state"] == "done", "命令未完成")
                    enforce(self.expected.pop(row["id"]) == (store.scope["id"], row["worker"]), "回执归属不符")
                enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                        "只读负载产生外部动作或写入许可")
        enforce(received == rounds and not self.expected, "命令或回执丢失")

    def verify(self, stores, served, rounds):
        self.verify_ledger(stores, rounds)
        batches = rounds // (2 * len(stores))
        enforce(all(count == batches for count in list(served.values())[1:]), "冷门主题未完成每批命令")


def local_only(port):
    def audit(event, args):
        if event == "socket.connect" and args[1] != (HOST, port):
            raise PermissionError("轮询演练只允许连接本机的临时服务")
        if event == "socket.getaddrinfo" and args[0] != HOST:
            raise PermissionError("轮询演练禁止外部地址解析")
    sys.addaudithook(audit)


@contextmanager
def serve(args, metrics, counter):
    root = Path.cwd().resolve()
    enforce(root == args.http_child and root.name.startswith("ops-http-") and
            os.environ.get("HERMES_HOME") == str(root / "profile") and os.environ.get("HOME") == str(root),
            "仅可在临时演练配置中启动")
    repo = runtime(args.http_app, args.built_from)["repoDir"]
    import uvicorn
    from hermes_cli import web_server
    from plugins.operations import workspaces

    for module in (web_server, workspaces):
        enforce(Path(module.__file__).resolve().is_relative_to(repo), "未加载应用包内模块")
    enforce(workspaces.Workspaces().root.is_relative_to(root), "演练业务库不在临时目录中")
    config = uvicorn.Config(measured_app(web_server.app, metrics, counter), host=HOST, port=0,
                            lifespan="off", ws="none", proxy_headers=False, access_log=False, log_config=None,
                            timeout_keep_alive=60, timeout_graceful_shutdown=10)
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        local_only(sock.getsockname()[1])
        clients = DesktopClients(sock.getsockname()[1], web_server, args.built_from, CASES[args.http_case][1])
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 30
            while not server.started:
                enforce(thread.is_alive() and time.monotonic() < deadline, "本机轮询接口启动失败")
                time.sleep(0.02)
            clients.check_auth()
            yield clients
        finally:
            clients.close()
            server.should_exit = True
            thread.join(timeout=20)
            enforce(not thread.is_alive(), "本机接口未退出")
