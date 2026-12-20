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


def learn(store, prefix):
    from plugins.operations import manual_platforms, search_lessons, workspace_broker
    version, policy = store.policy()
    policy.update(enabled=True, goal="保留资料", topic="公开演练")
    policy["modules"]["research"] = True
    store.configure(policy, version)
    scope = store.scope
    page, = manual_platforms.change(store.workspace, {"action": "add_platform", "name": "公开演练站",
        "url": ORIGIN + "/", "account_id": scope["account"], "business_id": scope["business_id"]})["manual_platforms"]
    context = {"site": page["id"], "worker": "local-fixture", "epoch": scope["run_epoch"], "account": scope["account"]}
    workspace_broker.poll(store.workspace, scope["account"], context["worker"], True, read_protocol=2)
    status = search_lessons.request(store, {**context, "action": "status"})

    def call(action, **fields):
        nonlocal status
        body = {**context, "action": action, "revision": status["revision"], **fields}
        if action in ("save", "begin") or action.startswith("article_"):
            body["session"] = status["session"]
        status = search_lessons.request(store, body)
        return status

    call("save", rule={"path": prefix + "/find", "parameter": "q", "layout": "article"})
    for word, items in [("first", ["post_first"]), ("last", ["post_last"]),
                        ("all", ["post_first", "post_middle", "post_last"])]:
        key = call("begin", mode="search" if word == "all" else "trial", keyword=word, guard_version=1)["attempt"]
        for phase in ("navigate", "observe"):
            call("gate", attempt=key, phase=phase)
        tag = prefix[1:] + "-" if prefix else ""
        call("finish", attempt=key, ids=[tag + item for item in items])
    for mode, path in (("teach", PATH), ("trial", "/post/middle"), ("trial", "/post/last")):
        path = prefix + path
        token = call("article_begin", mode=mode, search=key, path=path)["attempt"]
        result = call("article_finish", search=key, attempt=token, layout="article", digest="")
        if mode == "teach":
            call("article_adopt", search=key, candidate=result["candidate"], path=path, layout="article")
    return call, key, {k: context[k] for k in ("site", "account", "epoch")}


def create(store, prefix):
    from plugins.operations import phone_articles
    call, key, scope = learn(store, prefix)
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
    result = call("article_finish", search=key, attempt=token, layout="article", digest=checksum)
    call("article_save", search=key, path=path, title=TITLE, text=TEXT, preview=result["preview"])
    if phone_articles.handle(store, share)["state"] != "linked":
        raise RuntimeError("重放线索未关联原文")
    return share


def exercise(stage, workspace, prefix="", *, capacity=False):
    if stage == "seed":
        return
    store = workspace(Path.cwd() / ("localized-articles" if prefix else "articles")).store()
    original = create(store, prefix) if stage == "upgrade" else None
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
        if item["template"]["rule"]["path"] != prefix + "/find":
            raise RuntimeError("搜索路径未保留原语言目录")
        detail = source_library.detail(store, source["id"])
        if item["article"]["passes"] != 2 or detail["phone_links"]["shares"] != 1:
            raise RuntimeError("回读后的规则或手机线索丢失")
        if detail["web_observations"]["reads"] != 1 or detail["web_observations"]["searches"] != 1:
            raise RuntimeError("网页观察链发生变化")
        print(prefix or "/", "article rule, phone link, web observations, single charge and no queued operation verified")
