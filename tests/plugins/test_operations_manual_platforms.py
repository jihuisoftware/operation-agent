"""Manual web pages stay with their account and never become automation targets."""
import json

import pytest
from starlette.testclient import TestClient

from tests.plugins import test_operations_article_lessons as articles

lesson = articles.lesson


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


@pytest.fixture
def directory_api(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    from plugins.operations.workspaces import Workspaces
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        directory = Workspaces()
        scope = directory.store().scope
        path = "/api/plugins/operations/workspaces"
        yield client, path, directory, {"business_id": scope["business_id"], "account_id": scope["account"]}


def test_temporary_links_never_become_saved_platforms_or_echo_in_an_error(directory_api):
    client, path, directory, owner = directory_api
    request = {**owner, "action": "add_platform", "name": "读书站"}
    canary = "SampleLinkCanary"
    for suffix in ("?access_token=", "#/login?code=", "?%74oken=", "?X-Amz-Signature=",
                   "/reset-password/", "?redirect=https%3A%2F%2Fid.example%2F%3Fsession_id%3D",
                   "#id_token=", "?next=%253Fapi_key%253D", "?xsec_token=", "?密码=", "?AuthCode=",
                   "?secret=", "?verification-code=", "#one_time_code=", "?oauth_verifier=", ":"):
        result = client.post(path, json={**request, "url": "https://library.example" + suffix + canary})
        assert result.status_code == 400, suffix
        assert canary not in result.text
    name = "books.example?token=" + canary
    assert client.post(path, json={**request, "url": "https://library.example/", "name": name}).status_code == 400
    with directory.connection() as db:
        assert canary not in "\n".join(db.iterdump())
    public = "https://library.example/forum?lang=zh&view=personal#private"
    result = client.post(path, json={**request, "url": public})
    assert result.status_code == 200
    assert result.json()["manual_platforms"][0]["url"] == public


def test_legacy_link_requires_an_explicit_same_origin_repair_and_keeps_the_saved_site_id(directory_api):
    from plugins.operations.manual_platforms import learning_origin

    client, path, directory, owner = directory_api
    key = "manual-platforms:" + owner["account_id"]
    entry = {"id": "manual-" + "b" * 32, "name": "旧书站",
             "url": "https://library.example:8443/path#access_token=LegacyAddressCanary"}
    with directory.connection() as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (key, json.dumps([entry])))
    view = client.get(path)
    assert "LegacyAddressCanary" not in view.text
    row, = view.json()["accounts"][0]["manual_platforms"]
    assert row == {**entry, "url": "https://library.example:8443/", "needs_home_confirmation": True}
    with directory.store().connection() as db, pytest.raises(ValueError):
        learning_origin(db, entry["id"], owner["account_id"])
    public = client.post(path, json={**owner, "action": "add_platform", "name": "音乐", "url": "https://music.example/"})
    assert public.status_code == 200 and "LegacyAddressCanary" not in public.text
    request = {**owner, "action": "use_platform_home", "id": row["id"], "url": row["url"]}
    for change in ({"account_id": "foreign"}, {"url": "https://library.example/"}, {"url": "https://other.example/"}):
        assert client.post(path, json={**request, **change}).status_code == 400
    with directory.connection() as db:
        assert json.loads(db.execute("SELECT data FROM preferences WHERE id=?", (key,)).fetchone()[0])[0] == entry
    repaired = client.post(path, json=request)
    assert repaired.status_code == 200
    assert repaired.json()["manual_platforms"][0] == {**entry, "url": row["url"]}
    with directory.store().connection() as db:
        assert learning_origin(db, entry["id"], owner["account_id"]) == "https://library.example:8443"
    assert client.post(path, json=request).status_code == 400
    with directory.connection() as db:
        assert "LegacyAddressCanary" not in "\n".join(db.iterdump())


@pytest.mark.parametrize("pending", ["search", "preview"])
def test_confirming_the_home_keeps_learned_steps_but_cannot_resume_an_old_request(lesson, pending):
    call, store, link = articles.verified(lesson)
    _, directory, context, client, base, scope = lesson
    if pending == "search":
        attempt = call("begin", revision=link["revision"], mode="search", keyword="茶", advance=False)
    else:
        preview = articles.inspect_page(call, link, mode="read")["preview"]
    home = "https://public.example.org/"
    with directory.connection() as db:
        db.execute("UPDATE preferences SET data=json_set(data,'$[0].url',?) WHERE id=?",
                   (home + "?session=ExpiredShortcutCanary", "manual-platforms:" + context["account"]))
    call("status", code=400)
    result = client.post(base, params=scope, json={
        "action": "use_platform_home", "id": context["site"], "url": home,
        "business_id": scope["business_id"], "account_id": context["account"]})
    assert result.status_code == 200
    status = call("status")
    assert status["passes"] == status["article"]["passes"] == 2
    if pending == "search":
        call("gate", attempt=attempt["attempt"], phase="navigate", revision=link["revision"], code=400)
    else:
        call("article_save", **link, path=articles.PATH, preview=preview, title=articles.TITLE, text=articles.TEXT, code=400)
    assert not store.objects("source")
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert articles.search(call)["search"]


def test_manual_web_assistant_learns_only_on_current_site(directory_api, monkeypatch):
    from plugins.operations import model
    client, path, directory, owner = directory_api
    store = directory.store()
    version, policy = store.policy()
    version = store.configure(dict(policy, publish_method="hybrid"), version)
    scope = {"business_id": owner["business_id"], "topic_id": store.scope["id"]}
    page = client.post(path, params=scope, json={
        **owner, "action": "add_platform", "name": "比赛站", "url": "https://events.example/",
    }).json()["manual_platforms"][0]
    base = "/api/plugins/operations/worker/"
    binding = {"site": page["id"], "worker": "desktop", "version": version}
    assert client.post(base + "web-check", params=scope, json=binding).status_code == 400
    assert client.post(base + "takeover-if-idle", params=scope,
                       json={"worker": "desktop", "active": True}).json()["held"]
    lease = client.post(base + "web-check", params=scope, json=binding).json()
    assert "generation" in lease
    body = {**binding, **lease, "request": "first", "key": "c"*64, "task": "activity",
            "ask": True, "choices": [{"role": "link", "name": "赛程", "key": "d"*64}]}
    calls = []

    def suggest(*args, **kwargs):
        calls.append(args[-1])
        return {"index": 0}

    monkeypatch.setattr(model, "generate", suggest)
    first = client.post(base + "web-resolve", params=scope, json=body).json()
    assert first["method"] == "model"
    proof = {**binding, **lease, "task": "activity", "ticket": first["ticket"], "ok": True}
    assert client.post(base + "web-observe", params=scope, json=proof).json()["saved"]
    warm = client.post(base + "web-resolve", params=scope, json={**body, "request": "next"}).json()
    assert warm["method"] == "memory" and len(calls) == 1
    assert client.post(path, params=scope, json={
        **owner, "action": "remove_platform", "id": page["id"],
    }).status_code == 200
    assert client.post(base + "web-check", params=scope, json=binding).status_code == 400
    assert client.post(base + "web-observe", params=scope, json={
        **proof, "ticket": warm["ticket"],
    }).status_code == 400
