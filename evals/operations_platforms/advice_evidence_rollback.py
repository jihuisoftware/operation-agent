"""Reapprove the same writing guidance across two plugin versions without reviving old recommendations."""
from unittest.mock import patch

from package_upgrade import enforce
from preference_adoption_rollback import PATH, checked, propose
from version_steps import replay

BASE = "3f676a3ff578c5c7b4e2e3ecd1bf5387264eade4"
STAGES = dict(legacy="legacy", upgrade="active", replace="legacy", resume="active", reindex="legacy", save="active")


def review(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations import writing_learning
    from plugins.operations.dashboard import workspace_api, writing_preferences_api
    from tests.plugins.test_operations_advice_evidence import SITE, STATEMENT

    app = FastAPI()
    app.include_router(writing_preferences_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    params = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    with TestClient(app) as client:
        page = checked(client.get(PATH, params=dict(params, platform=SITE)))
        result = dict(values=dict(page["values"], length="详细展开"), reason="本地流程测试")
        with patch.object(writing_learning.model, "generate", return_value=result) as model:
            if operation == "save":
                response = checked(client.put(PATH, params=params, json=data["pending"]))
                enforce(response["values"] == data["pending"]["values"], "重建索引改变了有效推荐")
                checked(client.put(PATH, params=params, json=data["pending"]), 409)
                model.assert_not_called()
                return
            if "pending" in data:
                stale = data["pending"]
                enforce(page["stamp"] == stale["stamp"], "无关设置改变，未测到业务依据变化")
                checked(client.post(PATH + "/generate", params=params, json=dict(stale, mode="preview")), 409)
                checked(client.put(PATH, params=params, json=stale), 409)
                model.assert_not_called()
            data["pending"] = propose(client, params, page, 0)
            model.assert_called_once()
            evidence = model.call_args.args[4]
            enforce(evidence["已采用经验"] == [STATEMENT], "引用经验有误")
            enforce(data["choice"]["id"] not in str(evidence), "模型收到内部编号")


def stage(store, operation, data):
    from plugins.operations import operator_memory
    from plugins.operations.policy import local_day
    from tests.plugins.test_operations_advice_evidence import SITE, author, decide

    if operation == "legacy":
        data["choice"] = author(store)
    if operation == "replace":
        decide(store, data["choice"], "observe")
        changed = author(store)
        enforce(changed["revision"] > data["choice"]["revision"], "未重新采用")
        data["choice"] = changed
    elif operation == "reindex":
        hits = operator_memory.retrieve(store, local_day(store.policy()[1]), "长期偏好", platform=SITE)
        enforce(len(hits) == 1, "索引重建后结果不一致")
    else:
        review(store, operation, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "出现执行任务、写入许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-guidance-", BASE, "writing_learning", STAGES, stage)
