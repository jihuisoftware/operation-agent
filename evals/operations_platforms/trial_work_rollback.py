"""A publication decision survives a legacy preference change and remains separately revocable."""
from package_upgrade import enforce
from preference_adoption_rollback import checked
from version_steps import replay

BASE = "5821ec1fbcec4dc1738718e2c4acf05e87cbef56"
STAGES = dict(original="legacy", inspect="active", observe="legacy", withdraw="active",
              rollback="legacy", reopen="active")


def verify(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api

    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        page = checked(client.get("/operator", params=scope))
        row, = page["experiences"]
        link = "/operator/experiences/" + row["id"] + "/trial"
        if operation == "withdraw":
            checked(client.get(link, params=dict(scope, **data["previous"])), 400)
        query = dict(revision=row["revision"], version=row["trial_work"]["version"])
        detail = checked(client.get(link, params=dict(scope, **query)))
        enforce(detail["id"] == data["key"] and detail["publication_url"] == data["url"], "未找到原作品")
        if operation == "inspect":
            enforce(row["status"] == "adopted" and row["trial_work"]["state"] == "applied", "旧版偏好遮住了采用记录")
            data["previous"] = query
        if operation == "withdraw":
            enforce(row["status"] == "observing" and detail["application"]["state"] == "applied", "偏好改变了作品判断")
            body = dict(action="application", epoch=page["epoch"], revision=detail["revision"],
                        target_topic=row["topic_id"], version=detail["application"]["version"], choice="withdrawn")
            path = "/operator/trials/" + detail["id"]
            checked(client.post(path, params=scope, json=body))
            checked(client.post(path, params=scope, json=body), 400)
        if operation == "reopen":
            enforce(row["status"] == "observing" and row["trial_work"]["state"] == "withdrawn", "回退改变了判断")
            enforce([e["state"] for e in detail["history"]] == ["withdrawn", "applied"], "采用记录重复或丢失")


def stage(store, operation, data):
    from pytest import MonkeyPatch
    from plugins.operations import platform_trials
    from tests.plugins.test_operations_trial_routing import change, decision, find, produce, report

    if operation == "original":
        with MonkeyPatch.context() as patch:
            key, _, _ = produce(store, patch)
        data.update(key=key, url=report(store)["url"])
        platform_trials.record(store, key, decision(store, "applied"))
        change(store, find(store, "test"), "adopt")
        draft, = platform_trials.drafts(store)
        enforce("application" not in draft, "旧版未复现采用入口消失")
    elif operation == "observe":
        change(store, find(store, "test"), "observe")
    elif operation == "rollback":
        enforce(find(store, "test")["status"] == "observing", "旧版无法读取原偏好")
    else:
        verify(store, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "发生外部操作、授权或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-work-", BASE, "trial_application", STAGES, stage)
