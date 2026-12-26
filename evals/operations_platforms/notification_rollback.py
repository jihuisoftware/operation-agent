"""Exercise the actual pre-section and current plugin in separate offline interpreters."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile
from upgrade_probe import offline

BEFORE_SECTIONS = "49ee0e444b5a57a31e62b93c6dff18bb8b43e8bb"
RULE = dict(list="ul", marker="comment", path_digest="c" * 64, body="p")
ARTICLE = dict(RULE, channel="articles:comments")
VIDEO = dict(RULE, channel="videos:comments")
ROWS = [["new-1", "独立的演练评论"]]
WORKER = "lesson-window"


def seed(store):
    from plugins.operations import login_status, manual_platforms, readiness
    from plugins.operations.dashboard.workspace_api import save_pull_platforms

    version, policy = store.policy()
    policy["modules"]["dm"] = True
    store.configure(dict(policy, enabled=True, topic="本地演练", goal="评论办理"), version)
    site = manual_platforms.change(store.workspace, dict(action="add_platform", business_id=store.scope["business_id"],
        account_id=store.scope["account"], name="演练站", url="https://sections.invalid/"))["manual_platforms"][0]["id"]
    store.claim(WORKER, busy=True)
    login_status.observe(store, dict(worker=WORKER, platform=site, state="logged_in", account_id="local-person"))
    readiness.takeover(store, WORKER, True)
    save_pull_platforms({"platforms": [site]})
    return site


def client(store, site):
    from plugins.operations import web_automation, web_notification_lessons

    store.claim(WORKER, busy=True)
    data = dict(worker=WORKER, site=site, version=store.policy()[0], local=True)
    data["generation"] = web_automation.manual_context(store, data, local=True)["generation"]
    data["principal"] = web_automation.digest("local-person")

    def call(action, rule=RULE, sample=1, prior=None, **fields):
        request = dict(data, rule=rule, action=action, sample=web_automation.digest(sample), **fields)
        if prior:
            request.update(issued=prior["issued"], review=prior["review"])
        return web_notification_lessons.handle(store, request)

    return call


def teach(call, rule):
    call("adopt", rule, prior=call("inspect", rule))
    for i in (2, 3):
        call("verify", rule, i, call("inspect", rule, i))
    ready = call("prepare", rule, prior=call("inspect", rule))
    fingerprint = hashlib.sha256(json.dumps(ROWS, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return call("seal", rule, prior=ready, fingerprint=fingerprint)


def deny_stale(call, ticket):
    enforce(call("inspect")["state"]["blocked"], "回退使未区分栏目的规则重新生效")
    try:
        call("receive", prior=ticket, rows=ROWS)
    except ValueError:
        return
    raise RuntimeError("旧版确认被重复使用")


def check_inbox(store, count):
    from plugins.operations import messages

    inbox = messages.listing(store, account_view=True)
    enforce(inbox["total"] == count and all(i["state"] == "manual" for i in inbox["items"]), "人工收件数量不符")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "出现外发动作")
        enforce(not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','usage','image_call')").fetchone(),
                "出现模型调用")


def upgrade(store, data):
    call = client(store, data["site"])
    choices = call("choices", [ARTICLE, VIDEO])["choices"]
    enforce(all(p["legacy"] and p["state"] is None for p in choices), "旧版授权被继承")
    data["current"] = teach(call, ARTICLE)
    call("adopt", VIDEO, prior=call("inspect", VIDEO))
    check_inbox(store, 0)


def rollback(store, data):
    call = client(store, data["site"])
    deny_stale(call, data["old"])
    check_inbox(store, 0)


def resume(store, data):
    call = client(store, data["site"])
    article, video = call("choices", [ARTICLE, VIDEO])["choices"]
    enforce([p["state"]["passes"] for p in (article, video)] == [2, 0], "回退丢失了栏目进度")
    result = call("receive", ARTICLE, prior=data["current"], rows=ROWS)
    enforce(result == {"added": 1, "skipped": 0}, "确认没有准确入库")
    check_inbox(store, 1)


def retrain(store, data):
    call = client(store, data["site"])
    current = call("inspect")
    enforce(current["state"]["blocked"], "旧版误用尚未重新示范的栏目")
    taught = call("adopt", prior=current)
    enforce(taught["state"]["passes"] == 0, "旧版新示范继承了旧权限")


def check_switch(store, data):
    call = client(store, data["site"])
    a, b = call("choices", [ARTICLE, VIDEO])["choices"]
    enforce(all(s["legacy"] and s["state"].get("blocked") for s in (a, b)),
            "旧版重新示范后仍可沿用原分栏规则")
    current = call("adopt", ARTICLE, prior=a)
    enforce(current["state"]["passes"] == 0, "重新选择分栏后继承了旧权限")
    check_inbox(store, 1)


def remove(store, data):
    from plugins.operations import manual_platforms
    check_inbox(store, 1)
    manual_platforms.change(store.workspace, dict(action="remove_platform", id=data["site"],
        business_id=store.scope["business_id"], account_id=store.scope["account"]))


STEPS = {step.__name__: step for step in (upgrade, rollback, resume, retrain, check_switch, remove)}


def stage(store, operation, data):
    if operation == "seed":
        site = seed(store)
        with store.connection() as db:
            enforce(not db.execute("SELECT 1 FROM directory.sqlite_master WHERE name='web_notification_sections'").fetchone(),
                    "旧库混入新版结构")
        return {"site": site, "old": teach(client(store, site), RULE)}
    if operation == "audit":
        with store.connection() as db:
            enforce(not db.execute("SELECT 1 FROM directory.web_notification_sections").fetchone(),
                    "从旧版移除网站后仍留有分栏教学记录")
        check_inbox(store, 1)
        return data

    STEPS[operation](store, data)
    return data


def execute(operation, source):
    root = Path.cwd()
    enforce(root.name.startswith("operations-notification-rollback-") and Path(os.environ["HOME"]) == root / "home"
            and Path(os.environ["HERMES_HOME"]) == root / "home/profile", "仅使用独立演练目录")
    sys.addaudithook(offline)
    import plugins
    if source == root / "legacy":
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import web_notification_lessons, workspaces
    for module in (web_notification_lessons, workspaces):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "演练插件版本不正确")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(root), "演练数据越界")
    print(json.dumps(stage(directory.store(), operation, json.load(sys.stdin))))


def run(root):
    active = interpreter(None, None, isolated_profile(root))
    legacy = archived_plugin(root, active, BEFORE_SECTIONS)
    data = {}
    for operation, runtime in [("seed", legacy), ("upgrade", active), ("rollback", legacy),
                               ("resume", active), ("retrain", legacy), ("check_switch", active),
                               ("remove", legacy), ("audit", active)]:
        python, source, env = runtime
        cmd = [*python, "-B", str(Path(__file__).resolve()), operation, str(source)]
        result = subprocess.run(cmd, cwd=root, env=env, input=json.dumps(data), text=True,
                                stdout=subprocess.PIPE, check=True, timeout=30)
        data = json.loads(result.stdout)
        print(operation, "ok")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        execute(sys.argv[1], Path(sys.argv[2]))
    else:
        with TemporaryDirectory(prefix="operations-notification-rollback-") as folder:
            run(Path(folder).resolve())
