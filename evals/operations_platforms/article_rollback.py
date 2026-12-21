"""Exercise in-flight article permissions against the previous local Mac preview."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile
from upgrade_articles import ORIGIN, PATH, learn
from upgrade_probe import offline

PREVIEW = "c434aef98d4133d78c41224ec47c1657a7671686"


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
    print("ready", flush=True)
    for line in sys.stdin:
        body = json.loads(line)
        if body["action"] == "seed":
            result = seed(store)
        elif body["action"] == "audit":
            result = audit(store)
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


def run(root, app):
    env = isolated_profile(root)
    active = interpreter(None, None, env)
    prior = interpreter(app, PREVIEW, env) if app else archived_plugin(root, active, PREVIEW)
    # Start both interpreters before the five-second lease. Never extend the deadline or fake the clock.
    with client(root, active) as current, client(root, prior) as legacy:
        exercise(current, legacy)
    print("packaged" if app else "archived", PREVIEW, "three receipts denied, one check, one separate save and charge")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy-app", type=Path)
    parser.add_argument("--reader", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.reader:
        reader(args.reader)
    else:
        with TemporaryDirectory(prefix="operations-article-rollback-") as folder:
            run(Path(folder).resolve(), args.legacy_app)
