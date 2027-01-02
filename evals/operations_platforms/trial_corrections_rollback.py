"""A corrected value stays unique when an older client adds a later reading."""
from package_upgrade import enforce
from preference_adoption_rollback import checked
from version_steps import replay

BASE = "ef4d6e8b8ddd0b87c29240e01548cc69fa281b6d"
STAGES = dict(seed="legacy", prepare="active", reject="legacy", submit="active", append="legacy", reopen="active")


def exercise(store, client, operation, data):
    from plugins.operations import feedback
    from tests.plugins.test_operations_trial_corrections import check, correction, samples

    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    key = data["key"]
    body = data["correction"]

    def send(fields, code=200):
        return checked(client.post("/operator/trials/" + key, params=scope, json=fields), code)

    def reading():
        with store.connection() as db:
            group, = feedback.readings(db, data["day"]).values()
            enforce(not group.conflicts, "旧值与更正值重复参与比较")
            return group.valid[key]["value"]

    if operation == "reject":
        send(body, 400)
        enforce(reading() == 9 and not store.objects("retired_trial_metric"), "旧版误改原读数")
        return
    if operation == "submit":
        send(body)
        enforce(reading() == 0, "零值更正未生效")
        return
    if operation == "append":
        enforce(reading() == 0, "回退后原读数重新参与比较")
        send(samples.sample(store, token="d", value="9"), 400)
        send(samples.sample(store, token="e", clock="00:45", value="13"))
        return
    enforce(send(check(body)) == {"state": "recorded"}, "补录后无法找回原回执")
    send(body, 400)
    enforce(reading() == 13, "更早的读数压过后续采样")
    send(correction(store, value="9", token="f"))
    row, = checked(client.get("/operator", params=scope))["drafts"]
    earlier, later = row["measurements"]
    enforce([s["after"] for s in earlier["corrections"]] == [0, 9], "更正历史未保留")
    enforce(earlier["observed_at"] == data["stamp"] and later["value"] == reading() == 13,
            "更正改变采样时刻或影响了较晚读数")
    enforce(len(store.objects("metric")) == len(store.objects("retired_trial_metric")) == 2, "账本数量不符")


def stage(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api
    from tests.plugins.test_operations_trial_corrections import correction, setup

    if operation == "seed":
        key, command = setup(store)
        metric, = store.objects("metric")
        return dict(key=key, day=command["day"], stamp=metric["observed_at"])
    if operation == "prepare":
        return dict(data, correction=correction(store))
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        exercise(store, client, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "更正触发执行任务、许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-correction-", BASE, "platform_trials", STAGES, stage)
