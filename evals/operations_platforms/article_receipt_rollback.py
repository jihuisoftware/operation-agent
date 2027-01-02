"""A lost local save response must never require a second save or another web read."""
from package_upgrade import enforce
from upgrade_articles import PATH, TEXT, TITLE, learn
from version_steps import replay

BASE = "8630afc7efe196877fa5ee45672ca8d5b1aaa4aa"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active",
              replace="legacy", finish="active")


def preview(call, digest):
    step = call("article_begin", path=PATH, mode="read", guard_version=1)
    call("article_observe", attempt=step["attempt"], path=PATH)
    result = call("article_finish", attempt=step["attempt"], layout="article", digest=digest)
    return result["preview"]


def reject(call, action, **fields):
    try:
        call(action, **fields)
    except ValueError as exc:
        enforce("变化" in str(exc) or "参数" in str(exc), "未按规则拒绝旧请求")
    else:
        raise AssertionError("意外接受了重复写入或失效回执")


def stage(store, operation, data):
    from plugins.operations import article_sources, search_lessons, workspace_broker

    sample = {"path": PATH, "title": TITLE, "text": TEXT}
    digest = article_sources.fingerprint(sample)
    if operation == "original":
        api, search, scope = learn(store, "")
        status = api("status")
        data["context"] = dict(scope, search=search, worker="local-fixture",
                               revision=status["revision"], session=status["session"])
    ctx = data["context"]
    workspace_broker.poll(store.workspace, ctx["account"], ctx["worker"], True, read_protocol=2)

    def call(action, **fields):
        return search_lessons.request(store, dict(ctx, action=action, **fields))

    def original():
        data["old"] = preview(call, digest)
        data["source"] = call("article_save", preview=data["old"], **sample)["source_id"]

    def upgrade():
        reject(call, "article_receipt", preview=data["old"], digest=digest)
        data["token"] = preview(call, digest)
        call("article_save", preview=data["token"], **sample)

    def rollback():
        reject(call, "article_save", preview=data["token"], **sample)
        reject(call, "article_receipt", preview=data["token"], digest=digest)

    def resume():
        for _ in range(2):
            receipt = call("article_receipt", preview=data["token"], digest=digest)
            enforce(receipt["source_id"] == data["source"] and receipt["saved_digest"] == digest, "核对的版本不一致")

    def replace():
        preview(call, digest)

    def finish():
        reject(call, "article_receipt", preview=data["token"], digest=digest)

    handlers = dict(original=original, upgrade=upgrade, rollback=rollback, resume=resume,
                    replace=replace, finish=finish)
    handlers[operation]()
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM objects WHERE kind='source'").fetchone()[0] == 1, "来源出现重复")
        enforce(db.execute("SELECT sum(amount) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1,
                "回执核对重复扣额")
        counts = dict(db.execute("SELECT operation,count(*) FROM source_observations GROUP BY operation"))
        enforce(counts == {"read": 1 if operation == "original" else 2, "search": 1}, "核对改变了证据数量")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "核对产生外部动作")
        raw = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        enforce(all(token not in raw for token in [PATH, TITLE, TEXT, ctx["search"], data.get("token", data["old"])]),
                "规则目录泄露了原始正文或凭据")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-article-receipt-", BASE, "article_lessons", STAGES, stage)
