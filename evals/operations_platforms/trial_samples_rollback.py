"""Keep an exact sample receipt through a downlevel write, without repeating the measurement."""
from datetime import date, timedelta

from package_upgrade import enforce
from preference_adoption_rollback import checked
from version_steps import replay

BASE = "b897b0e3b620dce63787fb5ab899ddd519f10cd0"
STAGES = dict(prepare="active", reject="legacy", submit="active", append="legacy", query="active", restart="active")


def exercise(store, client, operation, data):
    from tests.plugins.test_operations_trial_samples import check

    key, sample = data["key"], data["sample"]
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])

    def send(fields, code=200):
        return checked(client.post("/operator/trials/" + key, params=scope, json=fields), code)

    if operation == "reject":
        send(sample, 400)
        enforce(not store.objects("metric"), "旧版把时区采样误写成日期读数")
        return
    if operation == "submit":
        enforce(send(check(sample)) == {"state": "unconfirmed"}, "查询写入了指标")
        send(sample)
        return
    if operation == "append":
        next_reading = dict(action="measure", revision=2, target_topic=sample["target_topic"], epoch=sample["epoch"],
                            day=sample["day"], name="询问", definition="按人去重", unit="人", value=5, window_hours=12)
        enforce(send(next_reading)["revision"] == 3, "回退后无法登记另一个口径")
        return
    enforce(send(check(sample)) == {"state": "recorded"}, "未找回丢失的回执")
    enforce(send(dict(check(sample), report_version="0"*64)) == {"state": "conflict"}, "错误确认了其他版本")
    row, = checked(client.get("/operator", params=scope))["drafts"]
    first, second = row["measurements"]
    enforce(first["value"] == 0 and first["day"] == sample["day"] and first["observed_at"] == sample["clock_day"] + "T16:30:00Z"
            and first["observation_timezone"] == "Asia/Shanghai", "采样日期、时区或零值丢失")
    enforce("observed_at" not in second and second["value"] == 5, "旧版读数被补造时刻")
    send(dict(sample, revision=row["revision"], report_id="d"*32, report_version=row["sampling"]["version"],
              clock_zone="Asia/Shanghai", clock_day=sample["day"], clock="00:30"), 400)
    enforce(len(store.objects("metric")) == 2 and len(store.objects("trial_sample_receipt")) == 1, "同刻重复计入")


def stage(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api
    from tests.plugins.test_operations_trial_samples import sample, setup

    if operation == "prepare":
        key, report = setup(store)
        previous = str(date.fromisoformat(report["published_day"]) - timedelta(days=1))
        return dict(key=key, sample=sample(store, clock_zone="UTC", clock_day=previous, clock="16:30"))
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        exercise(store, client, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "登记读数触发了执行、许可或费用")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-samples-", BASE, "platform_trials", STAGES, stage)
