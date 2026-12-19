"""Manual web pages stay with their account and never become automation targets."""
from starlette.testclient import TestClient


def test_manual_platform_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = "/api/plugins/operations"
        path = base + "/workspaces"
        catalog = client.get(path).json()
        business = catalog["businesses"][0]
        request = {
            "action": "add_platform", "business_id": business["id"], "account_id": business["account"],
            "name": "豆瓣", "url": "https://douban.com/",
        }
        scope = {"business_id": business["id"], "topic_id": catalog["topics"][0]["id"]}
        assert client.post(path, params=scope, json=request).status_code == 200
        pages = client.get(path).json()["accounts"][0]["manual_platforms"]
        assert [(p["name"], p["url"]) for p in pages] == [("豆瓣", "https://douban.com/")]
        for change in (
            {"account_id": "other"}, {"url": "javascript:alert(1)", "name": "非法"},
            {"url": "https://user:pass@example.org/", "name": "含密码"},
            {"url": "https://www.douban.com/feed", "name": "重复网址"},
            {"url": "https://weibo.com/", "name": "微博"},
            {"url": "https://www.zhihu.com/", "name": "内置平台"},
        ):
            assert client.post(path, json={**request, **change}).status_code == 400
        assert all(p["id"] != pages[0]["id"] for p in client.get(base + "/platforms").json()["platforms"])
        remove = {**request, "action": "remove_platform", "id": pages[0]["id"]}
        assert client.post(path, params=scope, json=remove).status_code == 200
        assert client.get(path).json()["accounts"][0]["manual_platforms"] == []
