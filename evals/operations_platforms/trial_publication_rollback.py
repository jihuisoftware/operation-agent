"""Preserve an explicitly dated desktop report and its readback proof across upgrades."""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from package_upgrade import enforce
from preference_adoption_rollback import checked
from version_steps import replay

BASE = "cce22fa12a6275e5d4278219b667bf15eda6289d"
STAGES = dict(prepare="active", reject="legacy", submit="active", measure="legacy", readback="active", reopen="active")


def exercise(store, client, operation, data):
    from plugins.operations import trial_byline
    from tests.plugins.test_operations_trial_publication import check

    key, body = data["key"], data["body"]
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = "/operator/trials/" + key

    def request(fields, code=200):
        return checked(client.post(path, params=scope, json=fields), code)

    if operation == "reject":
        request(body, 400)
        enforce(not store.objects("platform_receipt"), "旧版把补登日期误记为今天")
        return
    if operation == "submit":
        enforce(request(check(body)) == {"state": "unconfirmed"}, "查询意外写入")
        # Discard the response after the actual HTTP handler commits the receipt.
        request(body)
        return
    if operation == "measure":
        sample = dict(action="measure", revision=1, epoch=body["epoch"], target_topic=body["target_topic"],
                      day=body["published_day"], name="询问", definition="按人去重", value=2, unit="人", window_hours=24)
        enforce(request(sample)["revision"] == 2, "旧版未能登记作品当日指标")
        return
    enforce(request(check(body)) == {"state": "recorded"}, "跨版本回执核对失败")
    enforce(request(dict(check(body), report_id="b"*32)) == {"state": "conflict"}, "错认其他请求")
    request(body, 400)
    row, = checked(client.get("/operator", params=scope))["drafts"]
    enforce(row["publication_day"] == body["published_day"] and row["publication_timezone"] == data["zone"]
            and not row["after_handoff"] and row["revision"] == 2 and row["publication_url"] == body["url"],
            "登记与原稿不匹配")
    receipt, = store.objects("platform_receipt")
    date = datetime.fromisoformat(body["published_day"] + "T00:15").replace(tzinfo=ZoneInfo(data["zone"]))
    observation = dict(author="", published=date.astimezone(UTC).isoformat())
    enforce(trial_byline.verdicts(receipt, "offline", observation)["day"] == "same", "日期未按原时区核对")
    enforce(len(store.objects("metric")) == 1, "重复登记指标")


def stage(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api
    from tests.plugins.test_operations_trial_publication import prepare

    if operation == "prepare":
        key, body = prepare(store)
        return dict(key=key, body=body, zone=store.policy()[1]["timezone"])
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        exercise(store, client, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "登记触发了外部动作、许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-dated-publication-", BASE, "platform_trials", STAGES, stage)
