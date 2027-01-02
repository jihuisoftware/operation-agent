"""Switch plugin versions between recommendation, withdrawal and selective adoption."""
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "dbc822707f9ef34dcda7e517da0fb6f1207dbf56"
STAGES = dict(original="legacy", recommend="active", withdraw="legacy", adopt="active", restore="legacy", reopen="active")
PATH = "/writing-preferences"


def checked(response, code=200):
    enforce(response.status_code == code, response.text[:250])
    return response.json()


def propose(client, params, page, expected):
    from tests.plugins.test_operations_preference_adoption import NEXT, request

    form = request(page, scene=NEXT)
    result = checked(client.post(PATH + "/generate", params=params, json=dict(form, mode="suggest")))
    enforce(result["basis"]["改稿统计"] == expected, "没有按本次选择的场景筛选改稿")
    form["values"].update(length=result["values"]["length"], notes="手动保留采访细节")
    return dict(form, action="save", recommended=True, recommended_fields=["length"],
                recommendation_stamp=result["recommendation_stamp"])


def adopt(client, params, page, data, model):
    stale = data["pending"]
    enforce(page["stamp"] == stale["stamp"] and page["outcomes"]["stamp"] == stale["outcome_stamp"],
            "未隔离已保存场景与本次选择的场景")
    checked(client.post(PATH + "/generate", params=params, json=dict(stale, mode="preview")), 409)
    checked(client.put(PATH, params=params, json=stale), 409)
    model.assert_not_called()
    request = propose(client, params, page, 0)
    saved = checked(client.put(PATH, params=params, json=request))
    enforce(saved["values"] == request["values"], "手动填写与采纳的项目没有共同保留")
    checked(client.put(PATH, params=params, json=request), 409)
    model.assert_called_once()


def exercise(store, operation, data):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations import writing_learning
    from plugins.operations.dashboard import workspace_api, writing_preferences_api
    from tests.plugins.test_operations_preference_adoption import SITE, request

    params = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(writing_preferences_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        page = checked(client.get(PATH, params=dict(params, platform=SITE)))
        result = dict(values=dict(page["values"], length="详细展开", visual="图解步骤"), reason="离线演练")
        with patch.object(writing_learning.model, "generate", return_value=result) as model:
            if operation == "recommend":
                data["pending"] = propose(client, params, page, 1)
                model.assert_called_once()
            elif operation == "adopt":
                adopt(client, params, page, data, model)
            elif operation == "restore":
                enforce(page["values"]["notes"] == "手动保留采访细节", "回退丢失手动笔记")
                restore = dict(request(page), action="restore", revision=data["revision"])
                checked(client.put(PATH, params=params, json=restore))
            else:
                enforce(page["values"] == data["initial"], "恢复版本失败")
                enforce(page["history"][0]["reason"] == "采纳 AI 推荐 · 篇幅", "误记未采纳项目")


def stage(store, operation, data):
    from plugins.operations import content_release
    from tests.plugins.test_operations_preference_adoption import drafts, ordinary

    if operation == "original":
        key = drafts(store)
        page = ordinary.catalog(store)
        data.update(key=key, revision=page["revision"], initial=page["values"])
    elif operation == "withdraw":
        ordinary.edit(store, data["key"], ordinary.ORIGINAL)
    else:
        exercise(store, operation, data)
    edition = content_release.fingerprint(content_release.manuscript(store, data["key"]))
    if operation in ("original", "withdraw"):
        data["edition"] = edition
    enforce(data["edition"] == edition, "保存偏好改动了原稿")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "出现任务、授权或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-prefs-adoption-", BASE, "writing_learning", STAGES, stage)
