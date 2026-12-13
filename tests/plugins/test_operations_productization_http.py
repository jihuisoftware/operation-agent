"""Exercise trial, permissions and previews across real FastAPI profile boundaries."""

from starlette.testclient import TestClient


def test_try_writing_profile_replay_and_scoped_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for folder in [tmp_path, tmp_path / "profiles" / "work"]:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    from plugins.operations import model

    calls = []

    def reply(*args, **kwargs):
        calls.append(kwargs.get("manual"))
        return {"title": "选豆", "body": "问问店员"}

    monkeypatch.setattr(model, "generate", reply)
    with TestClient(web_server.app) as client:
        base = "/api/plugins/operations"
        trial = base + "/operator/try-writing"
        assert client.post(trial, json={}).status_code in {401, 403}
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        params = {"profile": "work"}
        initial = client.get(base + "/blueprints", params=params).json()
        data = dict(topic="选豆", request_id="coffee", version=initial["version"])
        result = client.post(trial, params=params, json=data)
        assert result.status_code == 200, result.text
        assert result.json()["state"] == "completed"
        assert client.post(trial, params=params, json=data).json() == result.json()
        assert calls == [True]
        assert client.get(trial + "/coffee", params=params).json() == result.json()
        assert client.get(trial + "/coffee").json() == {}
        assert not client.get(base + "/policy", params=params).json()["policy"][
            "enabled"
        ]
        preview = client.get(base + "/evidence-storage/estimate", params=params).json()
        assert preview["steps"] == 0
        assert (
            client.post(
                base + "/evidence-storage/cleanup",
                params=params,
                json={"token": "outdated"},
            ).status_code
            == 400
        )
        snapshot = client.get(base + "/operator", params=params).json()
        goal = {"week": "选豆", "revision": 0, "epoch": snapshot["epoch"]}
        assert (
            client.post(base + "/operator/objectives", params=params, json=goal).json()[
                "revision"
            ]
            == 1
        )
        assert (
            client.post(
                base + "/operator/objectives", params=params, json=goal
            ).status_code
            == 400
        )
        refreshed = client.get(
            base + "/operator", params={**params, "since": snapshot["snapshot_version"]}
        ).json()
        assert refreshed["objectives"]["week"] == "选豆"
        assert client.get(base + "/operator").json()["objectives"] == {"revision": 0}
