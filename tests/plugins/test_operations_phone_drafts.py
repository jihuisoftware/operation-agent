"""Phone previews are operator-confirmed views of existing drafts, never instructions or grants."""

from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from plugins.operations import content_edits, content_library, content_release
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_principal_ledger import setup


@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = setup(Workspaces())
    data = {"title": "海边书店", "body": "周日见。\n带一本书 📚", "source_ids": ["hidden"],
            "analysis_context": {"note": "不展示内部资料"}, "asset_ids": []}
    key = store.put("content", data)
    card, = content_library.listing(store, filter="drafts", compact=True)["content"]
    return store, {"action": "prepare", "account": store.scope["account"], "epoch": store.scope["run_epoch"],
                   "id": key, "revision": card["content_revision"], "device": "d" * 64, "event": str(uuid4())}


def test_private_draft_reply_only_includes_authorized_text_and_no_executable_state(draft):
    from hermes_cli import web_server

    store, body = draft
    path = "/api/plugins/operations/workspaces/phone-draft"
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    with TestClient(web_server.app) as client:
        assert client.post(path, params=params, json=body).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.post(path, json=body).status_code == 400
        reply = client.post(path, params=params, json=body)
        assert reply.status_code == 200
        preview = reply.json()
        assert set(preview) == {"topic", "title", "bytes", "review"}
        assert preview["title"] == "海边书店"
        read = {**body, "action": "read", "review": preview["review"]}
        for mismatch in ({"device": "e" * 64}, {"event": str(uuid4())}, {"revision": "0" * 64},
                         {"body": "替换正文"}, {"account": "other"}, {"epoch": 0}, {"review": None}):
            assert client.post(path, params=params, json={**read, **mismatch}).status_code == 400
        response = client.post(path, params=params, json=read)
        assert response.json() == {"title": "海边书店", "body": "周日见。\n带一本书 📚"}
        assert preview["bytes"] == len("海边书店\n周日见。\n带一本书 📚".encode())
    assert not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()


def edit(store, key, feedback_version=None):
    current = content_release.manuscript(store, key)
    with store.connection() as db:
        content_edits.write(db, key, current, {**current, "body": "新内容"}, feedback_version=feedback_version)


def schedule(store, key):
    store.put("content_release", {"state": "scheduled"}, "content-release:" + key)


def takeover(store, _key):
    with store.workspace.connection() as db:
        db.execute("UPDATE accounts SET held=1 WHERE id=?", (store.scope["account"],))
        db.execute("UPDATE accounts SET held=0 WHERE id=?", (store.scope["account"],))


def pause(store, _key):
    version, policy = store.policy()
    store.configure({**policy, "paused": True}, version)


def switch_topic(store, _key):
    from plugins.operations.dashboard.workspace_api import selection

    business = store.scope["business_id"]
    selection(store.workspace.create("另一主题", business=business))
    selection({"business_id": business, "topic_id": store.scope["id"]})


def remove_draft(store, key):
    with store.connection() as db:
        db.execute("UPDATE objects SET kind='removed' WHERE id=?", (key,))


@pytest.mark.parametrize("change", [edit, schedule, takeover, pause, switch_topic, remove_draft])
def test_draft_read_rechecks_the_exact_selection_after_desktop_confirmation(draft, change):
    from plugins.operations.phone_drafts import handle

    store, body = draft
    read = {**body, "action": "read", "review": handle(store, body)["review"]}
    change(store, body["id"])
    with pytest.raises(ValueError):
        handle(store, read)


@pytest.mark.parametrize("patch", [{"title": "私信验证码"}, {"body": "a" * 24576}, {"body": "   "},
                                   {"title": "第一行\n第二行"}, {"visibility": "private"}, {"debug_id": "test"}])
def test_no_private_debug_oversize_or_ambiguous_fields_reach_native_confirmation(draft, patch):
    from plugins.operations.phone_drafts import handle

    store, body = draft
    data = {"title": "标题", "body": "正文", **patch}
    key = store.put("content", data)
    with pytest.raises(ValueError):
        handle(store, {**body, "id": key, "revision": content_release.fingerprint(data)})
