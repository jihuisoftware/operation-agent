"""Reopen a lost draft receipt and its public evidence under both plugin versions."""

from datetime import UTC, datetime

from draft_fields_rollback import OLD, compare, deny
from package_upgrade import enforce
from upgrade_articles import TEXT, TITLE, digest, learn
from version_steps import replay

BASE = "a9e9236af898833ee0306ede17db3efed996fe8c"
WORKER = "local-fixture"
AUTHOR = "local-person"
PUBLIC = dict(path="/post/newest", layout="article")


def client(store, data, *, current=False):
    from plugins.operations import web_automation, web_draft_lessons

    store.claim(WORKER, busy=True)
    binding = dict(worker=WORKER, site=data["site"], version=store.policy()[0], local=True)
    access = web_automation.manual_context(store, binding, local=True)
    enforce((access.get("draft_public") == 1) == current, "当前版本声明的核对能力不符")

    def call(action, rule=None, sample=1, prior=None, **extra):
        body = dict(
            binding,
            action=action,
            principal=web_automation.digest(AUTHOR),
            generation=access["generation"],
            sample=web_automation.digest(sample),
            **extra,
        )
        if rule:
            body.update(rule=rule)
        if prior:
            body.update(review=prior["review"], issued=prior["issued"])
        return web_draft_lessons.handle(store, body)

    return call


def seed(store, data, *, current=False):
    from plugins.operations import login_status, readiness

    _, _, scope = learn(store, "")
    data["site"] = scope["site"]
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    store.put(
        "content",
        dict(title=TITLE, body=TEXT, source_ids=[], authorship={"kind": "human_original", "declared": True}),
    )
    login_status.observe(
        store, dict(worker=WORKER, platform=data["site"], state="logged_in", account_id=AUTHOR)
    )
    readiness.takeover(store, WORKER, True)
    call = client(store, data, current=current)
    call("adopt", OLD, prior=call("inspect", OLD))
    chosen = compare(call, OLD, 2)
    args = dict(option=chosen["drafts"][0]["option"], limits={"title": -1, "body": -1})
    approved = call("preview", OLD, prior=chosen, **args)
    call("fill", OLD, prior=chosen, ticket=approved["ticket"], accept_autosave=True, **args)


def check(store, data):
    from plugins.operations.article_sources import fingerprint

    call = client(store, data, current=True)
    review = call("public_inspect", **PUBLIC)
    grant = call("public_read", review=review["review"], **PUBLIC)
    proof = dict(
        PUBLIC,
        ticket=grant["ticket"],
        published=datetime.now(UTC).isoformat(),
        author=digest(grant["challenge"] + ":" + AUTHOR),
        words=fingerprint(dict(path="", title=TITLE, text=TEXT)),
    )
    enforce(call("public_finish", **proof)["state"] == "matched", "未找到同账号的旧版填写记录")
    data["pending"] = call("public_inspect", **PUBLIC)["review"]


def verify_history(call):
    page = call("history", page=1, uncertain_only=True)
    enforce(
        page["uncertain"] == 1 and page["items"][0]["public_check"]["state"] == "matched",
        "公开证据没有保留或改写了原结果",
    )
    before = call("inspect", OLD, sample=6)
    (item,) = call("compare", OLD, sample=6, prior=before)["drafts"]
    enforce(item["transfer"] == "uncertain" and "option" not in item, "公开核对解除了填写防重")


def rollback(store, data):
    from plugins.operations import readiness

    call = client(store, data)
    deny(call, "public_read", None, review=data["pending"], **PUBLIC)
    verify_history(call)
    readiness.takeover(store, WORKER, False)
    readiness.takeover(store, WORKER, True)


def audit(store, data):
    call = client(store, data, current=True)
    deny(call, "public_read", None, review=data["pending"], **PUBLIC)
    verify_history(call)
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM commands"
            ).fetchone(),
            "出现了外发动作、许可或命令",
        )
        enforce(not db.execute("SELECT 1 FROM objects WHERE kind='source'").fetchone(), "公开核对误入资料库")


def stage(store, step, data):
    steps[step](store, data)
    return data


steps = {step.__name__: step for step in (seed, check, rollback, audit)}

if __name__ == "__main__":
    replay(
        __file__,
        "operations-public-rollback-",
        BASE,
        "web_draft_lessons",
        {"seed": "legacy", "check": "active", "rollback": "legacy", "audit": "active"},
        stage,
    )
