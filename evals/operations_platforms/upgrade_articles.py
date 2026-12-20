"""Offline package fixture with actual scope, permissions and observation stores."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

ORIGIN = "https://library.example"
PATH = "/post/first"
TITLE = "公开资料"
TEXT = "这些资料只用于临时业务的旧版回读和新版恢复测试，不会投递到外部平台。"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def learn(store, prefix, *, region=False):
    from plugins.operations import manual_platforms
    version, policy = store.policy()
    policy.update(enabled=True, goal="保留资料", topic="公开演练")
    policy["modules"]["research"] = True
    store.configure(policy, version)
    scope = store.scope
    page, = manual_platforms.change(store.workspace, {"action": "add_platform", "name": "公开演练站",
        "url": ORIGIN + "/", "account_id": scope["account"], "business_id": scope["business_id"]})["manual_platforms"]
    return demonstrate(store, page["id"], prefix, region=region)


def rejected_trials(call, first):
    for keyword, ids, reason in (("empty", [], "没有找到结果"), ("again", first, "与第一次相同")):
        key = call("begin", mode="trial", keyword=keyword, guard_version=1)["attempt"]
        for phase in ("navigate", "observe"):
            call("gate", attempt=key, phase=phase)
        try:
            call("finish", attempt=key, ids=ids)
        except ValueError as exc:
            if reason not in str(exc):
                raise
        else:
            raise RuntimeError("无效的试跑通过了验证")
        if call("cancel", attempt=key)["passes"] != 1:
            raise RuntimeError("旧窗口清理改变了验证进度")
        # Cancellation is valid even without a live window. Get a fresh
        # foreground binding before attempting the next independent trial.
        call("status")


def demonstrate(store, site, prefix, *, region, feedback=False):
    from plugins.operations import search_lessons, workspace_broker

    scope = store.scope
    context = {"site": site, "worker": "local-fixture", "epoch": scope["run_epoch"], "account": scope["account"]}
    workspace_broker.poll(store.workspace, scope["account"], context["worker"], True, read_protocol=2)
    status = search_lessons.request(store, {**context, "action": "status"})

    def call(action, **fields):
        nonlocal status
        body = {**context, "action": action, **fields}
        if action != "status":
            body["revision"] = status["revision"]
        if action in ("save", "begin") or action.startswith("article_"):
            body["session"] = status["session"]
        status = search_lessons.request(store, body)
        return status

    layout = "article-body" if region else "article"
    call("save", rule={"path": prefix + "/find", "parameter": "q", "layout": "region-list" if region else "article"})
    for word, items in [("first", ["post_first"]), ("last", ["post_last"]),
                        ("all", ["post_first", "post_middle", "post_last"])]:
        key = call("begin", mode="search" if word == "all" else "trial", keyword=word, guard_version=1)["attempt"]
        for phase in ("navigate", "observe"):
            call("gate", attempt=key, phase=phase)
        tag = prefix[1:] + "-" if prefix else ""
        call("finish", attempt=key, ids=[tag + item for item in items])
        if feedback and word == "first":
            rejected_trials(call, [tag + item for item in items])
    for mode, path in (("teach", PATH), ("trial", "/post/middle"), ("trial", "/post/last")):
        path = prefix + path
        token = call("article_begin", mode=mode, search=key, path=path)["attempt"]
        result = call("article_finish", search=key, attempt=token, layout=layout, digest="")
        if mode == "teach":
            call("article_adopt", search=key, candidate=result["candidate"], path=path, layout=layout)
    return call, key, {k: context[k] for k in ("site", "account", "epoch")}


def create(store, prefix, *, region=False):
    from plugins.operations import phone_articles
    call, key, scope = learn(store, prefix, region=region)
    path = prefix + PATH
    ready = phone_articles.handle(store, {**scope, "action": "prepare"})
    share = {**scope, "action": "receive", "binding": ready["binding"], "device": digest("test-device"),
             "event": str(uuid4()), "origin": digest(ORIGIN), "address": digest(ORIGIN + path),
             "route": (prefix + "/post").lstrip("/")}
    if "review" in ready:
        share["review"] = ready["review"]
    if phone_articles.handle(store, share)["state"] != "waiting":
        raise RuntimeError("未保存正文前线索状态异常")
    token = call("article_begin", mode="read", path=path, search=key)["attempt"]
    checksum = digest(json.dumps([path, TITLE, TEXT], ensure_ascii=False, separators=(",", ":")))
    result = call("article_finish", search=key, attempt=token, layout="article-body" if region else "article", digest=checksum)
    call("article_save", search=key, path=path, title=TITLE, text=TEXT, preview=result["preview"])
    if phone_articles.handle(store, share)["state"] != "linked":
        raise RuntimeError("重放线索未关联原文")
    return share


def exercise(stage, workspace, prefix="", *, capacity=False, region=False):
    if stage == "seed":
        return
    folder = "localized-articles" if prefix else "articles"
    store = workspace(Path.cwd() / ("region-articles" if region else folder)).store()
    original = create(store, prefix, region=region) if stage == "upgrade" else None
    if capacity:
        from article_capacity import check_rollback
        check_rollback(stage, store, original)
    source, = store.objects("source")
    if source["text"] != TEXT or source["title"] != TITLE or source["url"] != ORIGIN + prefix + PATH:
        raise RuntimeError("资料正文或归属地址发生变化")
    with store.connection() as db:
        if db.execute("SELECT 1 FROM commands").fetchone() or db.execute("SELECT 1 FROM actions").fetchone():
            raise RuntimeError("资料核对意外创建动作")
        if db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] != 1:
            raise RuntimeError("原文重复扣费")
    if stage == "return":
        from plugins.operations import search_lessons, source_library
        item, = search_lessons.catalog(store)["items"]
        expected = {"path": prefix + "/find", "parameter": "q", "layout": "region-list" if region else "article"}
        if item["template"]["rule"] != expected:
            raise RuntimeError("搜索路径或结果范围改变")
        if region:
            verify_region(store, item)
        detail = source_library.detail(store, source["id"])
        if item["article"]["passes"] != 2 or detail["phone_links"]["shares"] != 1:
            raise RuntimeError("回读后的规则或手机线索丢失")
        if detail["web_observations"]["reads"] != 1 or detail["web_observations"]["searches"] != 1:
            raise RuntimeError("网页观察链发生变化")
        print(prefix or "/", "article rule, phone link, web observations, single charge and no queued operation verified")


def verify_region(store, item):
    from plugins.operations import search_lessons, workspace_broker

    scope = store.scope
    worker = "returned-window"
    workspace_broker.poll(store.workspace, scope["account"], worker, True, read_protocol=2)
    status = search_lessons.request(store, {"action": "status", "site": item["site"],
                                            "worker": worker, "account": scope["account"], "epoch": scope["run_epoch"]})
    article = status["article"]
    if (article["protocol"] != 2 or article["rule"] != {"route": "ja/post", "layout": "article-body"}
            or status["rule"] != item["template"]["rule"] or status["passes"] != 2):
        raise RuntimeError("重新升级后文章或结果区规则不符")
