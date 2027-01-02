"""Check old and new recommendations against a login change in a downgraded plugin."""
from unittest.mock import patch

from package_upgrade import enforce
from preference_adoption_rollback import PATH, checked, propose
from version_steps import replay

BASE = "f870de40af245a4abbc3acb09192d1769036e723"
STAGES = dict(original="legacy", upgrade="active", switch="legacy", mismatch="active",
              restore="legacy", resume="active", save="active")


def exercise(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations import writing_learning
    from plugins.operations.dashboard import workspace_api, writing_preferences_api
    from tests.plugins.test_operations_platform_review_updates import STATEMENT, previous

    params = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(writing_preferences_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        page = checked(client.get(PATH, params=dict(params, platform=previous.advice.SITE)))
        result = dict(values=dict(page["values"], length="详细展开"), reason="本地核对")
        with patch.object(writing_learning.model, "generate", return_value=result) as model:
            if operation == "save":
                saved = checked(client.put(PATH, params=params, json=data["pending"]))
                enforce(saved["values"] == data["pending"]["values"], "原账号重新推荐后无法采用")
                model.assert_not_called()
                return
            if "pending" in data:
                stale = data["pending"]
                checked(client.post(PATH + "/generate", params=params, json=dict(stale, mode="preview")), 409)
                checked(client.put(PATH, params=params, json=stale), 409)
                model.assert_not_called()
            pending = propose(client, params, page, 0)
            model.assert_called_once()
            evidence = model.call_args.args[4]
            expected = [] if operation == "mismatch" else [STATEMENT]
            enforce(evidence["已采用经验"] == expected, "账号切换后引用了错误的复盘")
            if operation != "mismatch":
                data["pending"] = pending


def stage(store, operation, data):
    from tests.plugins.test_operations_platform_review_updates import previous, records, seed

    if operation == "original":
        seed(store)
        data["original"] = records(store, "experience")
    if operation in ("switch", "restore"):
        account = "other" if operation == "switch" else "author"
        previous.samples.publication.basis.generate.login(store, previous.advice.SITE, account=account)
    else:
        exercise(store, operation, data)
    enforce(records(store, "experience") == data["original"], "升级或切回账号改动了原来的决定")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "发生外部任务、写入许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-account-guidance-", BASE, "writing_guidance", STAGES, stage)
