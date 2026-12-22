"""Exercise in-flight article permissions against the previous local Mac preview."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import UTC, datetime
from zoneinfo import ZoneInfo
from tempfile import TemporaryDirectory

from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile
from upgrade_articles import ORIGIN, PATH, learn
from upgrade_probe import offline

PREVIEW = "c434aef98d4133d78c41224ec47c1657a7671686"
BEFORE_POSITIONS = "13b077351c94604c590e6269f52b393208c4fe1c"


def seed(store):
    from plugins.operations import article_sources
    from trial_web import seed as register

    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="公开演练", goal="保留资料")
    policy["modules"].update(content=True, research=True)
    store.configure(policy, version)
    register(store, ORIGIN, PATH)
    call, search, scope = learn(store, "")
    status = call("status")
    draft, = store.objects("platform_draft")
    sample = dict(path=PATH, title=draft["title"], text=draft["body"])
    return dict(context=dict(scope, search=search, worker="local-fixture", revision=status["revision"],
                             session=status["session"]), sample=sample, digest=article_sources.fingerprint(sample))


def audit(store):
    from plugins.operations import search_lesson_quality

    receipt, = store.objects("platform_receipt")
    with store.connection() as db:
        enforce(not search_lesson_quality.live_lease(store, db), "核对后仍占用账号")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "演练产生了外发动作")
        charges = db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0]
    return dict(sources=len(store.objects("source")), charges=charges, checked=bool(receipt.get("web_check")))


def shift(store):
    version, policy = store.policy()
    zone = "UTC" if datetime.now(UTC).hour < 22 else "Asia/Shanghai"
    policy.update(work_start="00:00", work_end="23:59", timezone=zone)
    store.configure(policy, version)
    return zone


def heartbeat(store):
    from plugins.operations.workspace_broker import poll
    return poll(store.workspace, store.scope["account"], "local-fixture", True, read_protocol=2)["read_endpoint"]


def reader(source):
    root = Path.cwd()
    enforce(root.name.startswith("operations-article-rollback-") and Path(os.environ["HOME"]) == root / "home"
            and Path(os.environ["HERMES_HOME"]) == root / "home/profile", "仅接受隔离演练目录")
    sys.addaudithook(offline)
    import plugins
    if source == Path.cwd() / "legacy":
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import article_lessons, search_lessons, workspaces
    for module in (article_lessons, search_lessons, workspaces):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "读取器来源错误")
    workspace = workspaces.Workspaces()
    enforce(workspace.root.is_relative_to(Path.cwd().resolve()), "演练数据必须隔离")
    store = workspace.store()
    commands = {"seed": seed, "shift": shift, "heartbeat": heartbeat, "audit": audit}
    print("ready", flush=True)
    for line in sys.stdin:
        body = json.loads(line)
        if command := commands.get(body["action"]):
            result = command(store)
        else:
            try:
                result = search_lessons.request(store, body)
            except ValueError as exc:
                result = {"rejected": str(exc)}
        print(json.dumps(result), flush=True)


@contextmanager
def client(root, runtime):
    python, source, env = runtime
    command = [*python, "-B", str(Path(__file__).resolve()), "--reader", str(source)]
    with subprocess.Popen(command, cwd=root, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        def call(action, **fields):
            child.stdin.write(json.dumps(dict(action=action, **fields)) + "\n")
            child.stdin.flush()
            return json.loads(child.stdout.readline())

        enforce(child.stdout.readline().strip() == "ready", "读取器未就绪")
        try:
            yield call
        finally:
            child.stdin.close()
            enforce(child.wait(timeout=10) == 0, "读取器未正常退出")


def exercise(current, legacy):
    fixture = current("seed")
    ctx, sample, digest = fixture["context"], fixture["sample"], fixture["digest"]
    ready = current("article_begin", **ctx, mode="read", guard_version=1, path=PATH)
    body = dict(ctx, attempt=ready["attempt"], layout="article", digest=digest)
    early = legacy("article_finish", **body)
    if "preview" in early:
        saved = legacy("article_save", **ctx, **sample, preview=early["preview"])
        raise RuntimeError(f"旧程序将准备许可当作读取许可，已生成预览，保存资料数 {int('source_id' in saved)}")
    enforce("rejected" in early, "旧程序未拒绝未复核的正文")
    grant = current("article_observe", **ctx, attempt=ready["attempt"], path=PATH)
    enforce(grant.get("phase") == "observe", "旧版回读后不能在原窗口继续核对")
    enforce("rejected" in legacy("article_finish", **body), "旧程序接收了新版读取结果")
    preview = current("article_finish", **body)["preview"]
    ready = current("article_byline_begin", **ctx, preview=preview, path=PATH, guard_version=1)
    byline = dict(body, attempt=ready["attempt"], path=PATH, author="", published="")
    enforce("rejected" in legacy("article_byline_finish", **byline), "旧程序提前写入了署名判断")
    enforce("challenge" in current("article_observe", **ctx, attempt=ready["attempt"], path=PATH),
            "复核后缺少署名许可")
    checked = current("article_byline_finish", **byline)
    enforce(checked["web_check"]["state"] == "same", "正文核对失败")
    enforce(current("audit") == dict(sources=0, charges=0, checked=True), "核对占用额度、生成了资料或丢失了原结论")
    # Older clients can still request a separate, ordinary preview.
    old = legacy("article_begin", **ctx, mode="read", path=PATH)
    preview = legacy("article_finish", **dict(body, attempt=old["attempt"]))["preview"]
    enforce("source_id" in legacy("article_save", **ctx, **sample, preview=preview), "旧版独立预览未能确认")
    enforce(current("audit") == dict(sources=1, charges=1, checked=True), "独立确认没有恰好保存一条并扣一次额度")
    return navigation(current, legacy, ctx)


def navigation(current, legacy, ctx):
    search = {k: v for k, v in ctx.items() if k not in ("search", "session")}
    permit = current("begin", **search, session=ctx["session"], mode="search", guard_version=1, keyword="公开演练")
    key = permit["attempt"]
    for phase in ("navigate", "observe"):
        enforce(current("gate", **search, phase=phase, attempt=key)["phase"] == phase, "新搜索许可失效")
    result = current("finish", **search, attempt=key, ids=["post_first"], links=["plain"])
    enforce(result["article_choices"][0]["saved"], "已有资料未标出")
    fresh = dict(ctx, search=key)
    selected = dict(fresh, path=PATH)
    link = current("article_open", **selected)["attempt"]
    enforce("rejected" in legacy("article_go", **selected, attempt=link), "旧版误发打开许可")
    for phase in ("check_link", "open_link"):
        wrong = legacy("article_finish", **fresh, attempt=link, layout="article", digest="")
        enforce("rejected" in wrong, "旧版把打开许可当成正文读取")
        if phase == "check_link":
            enforce(current("article_go", **selected, attempt=link)["opening"] == "open_link", "打开许可失效")
    enforce(current("article_landed", **selected, attempt=link)["opening"] == "landed", "原任务无法结束")
    enforce("rejected" in current("article_open", **selected), "同一搜索再次打开")
    enforce(current("audit") == dict(sources=1, charges=1, checked=True), "打开改变了资料或费用")
    print("legacy dispatch and both read attempts rejected, no second navigation")
    return fresh


def version_changes(current, legacy, ctx):
    # A rule taught in the older interpreter must archive the validated layout
    # it replaced, even though the older code has no history API.
    permit = legacy("article_begin", **ctx, mode="teach", path=PATH)
    proposal = legacy("article_finish", **ctx, attempt=permit["attempt"], layout="main", digest="")
    revised = legacy("article_adopt", **ctx, path=PATH, layout="main", candidate=proposal["candidate"])
    manage = {**ctx, "revision": revised["revision"]}
    del manage["search"]
    archived, = current("article_history", **manage)["article_history"]
    enforce(archived["version"] == 1 and archived["passes"] == 2 and archived["rule"]["layout"] == "article",
            "旧版重新示范时丢失了已验证步骤")
    enforce("rejected" in legacy("article_revert", **manage, version=1), "旧版误接受了编号回退")
    restored = current("article_revert", **manage, version=1)
    manage["revision"] = restored["revision"]
    enforce(restored["article"]["passes"] == 0 and restored["article"]["restored_from"] == 1,
            "回退错误恢复了试跑进度")
    enforce("rejected" in legacy("article_begin", **manage, search=ctx["search"], path=PATH, mode="read"),
            "旧版保留了旧结果读取权")
    cleared = legacy("article_forget", **manage)
    manage["revision"] = cleared["revision"]
    enforce(current("article_history", **manage)["article_history"] == [], "旧版删除后仍有历史版本")
    enforce(current("audit") == dict(sources=1, charges=1, checked=True), "回退改变了已有资料、费用或核对结果")
    print("legacy revision archived, new restore unverified, legacy read rejected, history erased")


def approved_materials(current, legacy, ctx, result):
    review = dict(ctx, id=result["timing"]["booking"]["id"])
    enforce("rejected" in legacy("schedule_sources", **review), "旧版误返回预约资料")
    row, = current("schedule_sources", **review)["materials"]
    request = dict(review, source=row["id"], enabled=True, review=row["review"])
    enforce(not row["selected"] and "rejected" in legacy("schedule_pin", **request), "旧版误确认复用")
    saved, = current("schedule_pin", **request)["materials"]
    enforce(saved["selected"] and "rejected" in current("schedule_pin", **request), "复用确认可以重放")
    released, = current("schedule_pin", **dict(request, enabled=False, review=saved["review"]))["materials"]
    enforce(not released["selected"], "无法取消复用")
    enforce(current("audit") == dict(sources=1, charges=1, checked=True), "历史复用改变了原有资料或扣次")
    print("scheduled source from previous desktop selected and removed once, old confirmation rejected")


def scheduled(current, legacy, fresh):
    scope = {key: fresh[key] for key in ("site", "account", "epoch", "worker")}
    zone = ZoneInfo(current("shift"))
    current("heartbeat")
    status = current("status", **scope)
    revision = status["revision"]
    ctx = dict(scope, session=status["session"], revision=revision)
    target = (int(time.time() + 8) // 60 + 1) * 60
    at = datetime.fromtimestamp(target, zone).strftime("%H:%M")
    reservation = current("schedule_create", **ctx, at=at, keyword="茶",
                          review=status["timing"]["review"])
    enforce(reservation["timing"]["booking"]["due"] == target, "时区或预约时间不符")
    while time.time() < target:
        current("heartbeat")
        time.sleep(max(0, min(4, target - time.time())))
    permit = current("schedule_begin", **ctx, ticket=reservation["ticket"], mode="search", keyword="茶", guard_version=1)
    binding = dict(scope, revision=revision, attempt=permit["attempt"])
    for phase in ("navigate", "ready", "observe"):
        enforce("rejected" in legacy("gate", **binding, phase=phase), "旧版放行了预约步骤")
        enforce(current("gate", **binding, phase=phase)["phase"] == phase, "新版没有核对预约步骤")
    enforce("rejected" in legacy("finish", **binding, ids=["post_first"]), "旧版接收了预约回执")
    result = current("finish", **binding, ids=["post_first"], links=["plain"])
    enforce(result["timing"]["booking"]["state"] == "success", "预约回执未确认")
    approved_materials(current, legacy, ctx, result)
    print("scheduled search: previous runtime denied all three gates and receipt, current reader completed once")
    return dict(ctx, search=permit["attempt"])


def position_changes(current, legacy):
    fixture = current("seed")
    ctx = fixture["context"]
    layout = "main-header-body"
    for mode, path in (("teach", PATH), ("trial", "/post/middle"), ("trial", "/post/last")):
        ready = current("article_begin", **ctx, mode=mode, path=path, guard_version=1)
        ticket = ready["attempt"]
        grant = current("article_observe", **ctx, attempt=ticket, path=path)
        enforce(grant["phase"] == "observe", "未复核原页面")
        result = current("article_finish", **ctx, attempt=ticket, layout=layout, digest="")
        ctx["revision"] = result["revision"]
        if mode == "teach":
            adopted = current("article_adopt", **ctx, candidate=result["candidate"], path=path, layout=layout)
            ctx["revision"] = adopted["revision"]
    enforce(result["article"]["protocol"] == 3 and result["article"]["passes"] == 2, "新版式未完成验证")
    scope = {key: ctx[key] for key in ("site", "account", "epoch", "worker")}
    old = legacy("status", **scope)["article"]
    enforce(old["rule"]["layout"] == layout and layout not in old["layouts"] and old["protocol"] != 3,
            "旧后台错误声明支持新版式")
    manage = dict(scope, session=ctx["session"], revision=ctx["revision"])
    rollback = legacy("article_revert", **manage, version=1)
    enforce(rollback["article"]["passes"] == 0 and rollback["article"]["rule"]["layout"] == "article",
            "旧版回退未清空进度")
    manage["revision"] = rollback["revision"]
    enforce("rejected" in legacy("article_revert", **manage, version=2), "旧版错误恢复不支持的步骤")
    restored = current("article_revert", **manage, version=2)
    rule = restored["article"]
    enforce(rule["protocol"] == 3 and rule["rule"]["layout"] == layout and rule["passes"] == 0,
            "新版未恢复原步骤或错误恢复了授权")
    ctx["revision"] = restored["revision"]
    enforce("rejected" in current("article_begin", **ctx, mode="read", path=PATH), "错误复用旧页面")
    enforce(current("audit") == dict(sources=0, charges=0, checked=False), "回退期间产生了保存或核对")
    print("protocol 3 preserved across rollback, unsupported restore rejected, zero passes, no stale read")


def run(root, app, check_schedule, positions):
    env = isolated_profile(root)
    active = interpreter(None, None, env)
    commit = BEFORE_POSITIONS if positions else PREVIEW
    prior = interpreter(app, commit, env) if app else archived_plugin(root, active, commit)
    # Start both interpreters before the five-second lease. Never extend the deadline or fake the clock.
    with client(root, active) as current, client(root, prior) as legacy:
        if positions:
            return position_changes(current, legacy)
        fresh = exercise(current, legacy)
        if check_schedule:
            fresh = scheduled(current, legacy, fresh)
        version_changes(current, legacy, fresh)
    print("packaged" if app else "archived", PREVIEW, "three receipts denied, one check, one separate save and charge")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy-app", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scheduled", action="store_true")
    mode.add_argument("--positions", action="store_true", help="Round-trip the new article layouts via 13b077351c")
    parser.add_argument("--reader", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.reader:
        reader(args.reader)
    else:
        with TemporaryDirectory(prefix="operations-article-rollback-") as folder:
            run(Path(folder).resolve(), args.legacy_app, args.scheduled, args.positions)
