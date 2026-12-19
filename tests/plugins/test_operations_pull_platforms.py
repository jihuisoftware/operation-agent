"""Manual platform choices belong to a Profile, independent of topic permissions."""

import json
import os
import subprocess
import sys

from fastapi import FastAPI
from starlette.testclient import TestClient

from plugins.operations.dashboard.workspace_api import router
from plugins.operations.store import Store


def read_after_restart(home):
    script = """
import json
from fastapi import FastAPI
from starlette.testclient import TestClient
from plugins.operations.dashboard.workspace_api import router
app = FastAPI()
app.include_router(router)
with TestClient(app) as client:
    print(json.dumps(client.get('/workspaces').json()['pull_platforms']))
"""
    result = subprocess.run(
        [sys.executable, "-c", script], env={**os.environ, "HERMES_HOME": str(home)},
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_selection_survives_process_restart_including_empty(tmp_path, monkeypatch):
    home = tmp_path / "home"
    other = home / "profiles" / "work"
    other.mkdir(parents=True)
    for directory in (home, other):
        (directory / "config.yaml").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    from hermes_cli import web_server

    path = "/api/plugins/operations/workspaces"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        catalog = client.get(path).json()
        assert catalog["pull_platforms"] is None
        topic = catalog["topics"][0]
        scope = {"business_id": topic["business_id"], "topic_id": topic["id"]}
        policy = Store().policy()
        for selected in (["weibo", "zhihu"], []):
            response = client.put(path + "/pull-platforms", params=scope, json={"platforms": selected})
            assert response.status_code == 200, response.text
            assert read_after_restart(home) == selected
            assert client.get(path, params={"profile": "work"}).json()["pull_platforms"] is None
        assert Store().policy() == policy


def test_invalid_selection_cannot_overwrite_last_choice(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        path = "/workspaces/pull-platforms"
        assert client.put(path, json={"platforms": ["weibo"]}).status_code == 200
        for invalid in (None, "weibo", ["weibo", "weibo"], ["unknown"], [{}]):
            assert client.put(path, json={"platforms": invalid}).status_code == 400
        assert client.get("/workspaces").json()["pull_platforms"] == ["weibo"]
