"""Count local model requests for the same manually reviewed comments. No pricing assumptions."""

from hashlib import sha256
import json

from notification_rollback import ARTICLE, client, seed as register, teach
from package_upgrade import enforce
from site_reply_rollback import request
from version_steps import paired

BASE = "076fbe038aa9c1732d078106886d9e7671aae705"
HOURS = "茶馆几点关门？"
TOUR = "可以看采茶吗？"
FAMILY = "亲子活动哪天开始？"
QUESTIONS = [HOURS, TOUR, HOURS, HOURS[:-1], TOUR, FAMILY]
REPLIES = {
    HOURS: "茶馆每晚六点关门。",
    HOURS[:-1]: "茶馆营业到下午六点。",
    TOUR: "采茶季可以提前预约参观。",
    FAMILY: "周末会有亲子活动。",
}


def seed(store):
    from plugins.operations import messages, site_notifications

    site = register(store)
    call = client(store, site)
    teach(call, ARTICLE)
    rows = [["sample-" + str(i), q] for i, q in enumerate(QUESTIONS)]
    proof = sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    view = call("prepare", ARTICLE, prior=call("inspect", ARTICLE))
    review = call("seal", ARTICLE, prior=view, fingerprint=proof)
    result = call("receive", ARTICLE, prior=review, rows=rows)
    enforce(result["added"] == len(rows), "未完整接收演练评论")
    normalized = site_notifications.normalize(
        dict(
            notification_platform=site,
            platform_identity="local-person",
            groups={"reply": [dict(id=key, text=q) for key, q in rows]},
        ),
        site,
        ["reply"],
        "演练站",
    )[1]
    inbox = messages.listing(store, account_view=True)["items"]
    by_target = {item["target"]: item["id"] for item in inbox}
    return dict(site=site, ids=[by_target[r["id"]] for r in normalized["reply"]])


def remember(row):
    return request(
        row,
        "site_remember",
        answer_review=row["site_reply"]["answer"]["review"],
        valid_until="",
        confirmed=True,
    )


def reuse(row):
    reference = row["site_reply"]["answer"]
    return request(
        row, "site_reuse", answer_review=reference["review"], text=reference["text"], confirmed=True
    )


def propose(api, row):
    ident = row["id"]
    answer = REPLIES[row["text"]]
    api.update(ident, request(row, "site_suggest", confirmed=True, fact=answer))
    suggested = api.detail(ident)
    enforce(suggested["site_reply"]["text"] == answer, "离线响应未到达人工复核")
    api.update(ident, request(suggested, "site_review", text=answer))


def measure(store, sample):
    from pytest import MonkeyPatch
    from plugins.operations.dashboard import message_api as api
    from tests.plugins.operations_support import record_agent_requests

    reviewed = []

    def respond(data):
        enforce(data == {"comment": data["comment"], "fact": REPLIES[data["comment"]]}, "输入包含无关信息")
        return {"reply": data["fact"]}

    with MonkeyPatch.context() as patch:
        wire = record_agent_requests(patch, respond)
        for ident in sample["ids"]:
            row = api.detail(ident)
            offered = row["site_reply"].get("answer")
            if offered and offered.get("text"):
                api.update(ident, reuse(row))
            else:
                propose(api, row)
                if offered:
                    api.update(ident, remember(api.detail(ident)))
            approved = api.detail(ident)
            text = api.update(ident, request(approved, "site_copy"))["text"]
            reviewed.append(text)
            api.update(ident, dict(operation="handle", revision=approved["revision"]))
    audit(store, len(wire))
    return dict(requests=len(wire), reviewed=reviewed)


def audit(store, expected):
    with store.connection() as db:
        calls = db.execute("SELECT count(*) FROM events WHERE kind='model_call'").fetchone()[0]
        enforce(calls == expected, "请求与额度记录不一致")
        enforce(
            not db.execute(
                "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "出现了对外提交或执行许可",
        )


def stage(store, operation, sample):
    return seed(store) if operation == "seed" else measure(store, sample)


def compare(before, after):
    enforce(before["reviewed"] == after["reviewed"] == [REPLIES[q] for q in QUESTIONS], "复核结果不一致")
    enforce(
        before["requests"] == len(QUESTIONS) and after["requests"] == len(set(QUESTIONS)),
        "未按完全相同的评论逐条复用",
    )
    print(
        "offline only: comments",
        len(QUESTIONS),
        "requests",
        before["requests"],
        "->",
        after["requests"],
        "same reviewed replies, no outbound actions",
    )


if __name__ == "__main__":
    paired(__file__, "operations-site-answers-pair-", BASE, "messages", stage, compare)
