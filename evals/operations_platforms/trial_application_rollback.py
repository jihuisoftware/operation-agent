"""An earlier version can register a work, never confirm a one-day trial by accident."""
from package_upgrade import enforce
from preference_adoption_rollback import checked
from version_steps import replay

BASE = "ef7d9073027c3dd673f5720c3d188703c991b845"
STAGES = dict(original="legacy", prepare="active", reject="legacy", confirm="active",
              measurement="legacy", withdraw="active", reopen="active")


def exercise(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api
    from tests.plugins.test_operations_trial_routing import decision

    params = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    path = "/operator/trials/" + data["key"]
    with TestClient(app) as client:
        def overview(**fields):
            return checked(client.get("/operator", params=dict(params, **fields)))

        def send(body, code=200):
            return checked(client.post(path, params=params, json=body), code)

        page = overview()
        draft, = page["drafts"]
        enforce(draft["publication_url"] == data["url"], "作品登记已变化")

        def prepare():
            enforce(draft["application"]["state"] == "pending", "旧版登记被当成已采用")
            data["command"] = decision(store, "applied")

        def reject():
            send(data["command"], 400)

        def confirm():
            send(data["command"])
            send(data["command"], 400)
            refreshed = overview(since=page["snapshot_version"])
            enforce(refreshed["drafts"][0]["application"]["state"] == "applied", "未刷新采用记录")
            data["withdraw"] = decision(store, "withdrawn")

        def measurement():
            send(dict(action="measure", target_topic=params["topic_id"], revision=draft["revision"],
                      epoch=page["epoch"], account_id="author", name="有效咨询", unit="人", value=5,
                      day=draft["day"], definition="按人去重", window_hours=24))

        def withdraw():
            enforce(draft["application"]["state"] == "applied", "回退补录丢失采用记录")
            send(data["withdraw"], 400)
            send(decision(store, "withdrawn"))

        def reopen():
            enforce(draft["application"]["state"] == "withdrawn", "撤回的确认重新生效")
            enforce(len(draft["measurements"]) == 1 and draft["measurements"][0]["value"] == 5,
                    "原作品指标丢失或重复")
        steps = dict(prepare=prepare, reject=reject, confirm=confirm,
                     measurement=measurement, withdraw=withdraw, reopen=reopen)
        steps[operation]()


def stage(store, operation, data):
    from pytest import MonkeyPatch
    from tests.plugins.test_operations_trial_routing import produce, report

    if operation == "original":
        with MonkeyPatch.context() as patch:
            key, _, _ = produce(store, patch)
        data.update(key=key, url=report(store)["url"])
    else:
        exercise(store, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "产生外部操作、许可或扣额")
        if operation == "reopen":
            enforce(db.execute("SELECT count(*) FROM events WHERE kind='trial_application'").fetchone()[0] == 2,
                    "判断重复写入或审计记录丢失")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-application-", BASE, "platform_trials", STAGES, stage)
