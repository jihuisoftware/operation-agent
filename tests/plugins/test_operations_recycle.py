"""Recycling must not submit, reactivate, or erase the platform history."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from plugins.operations import content_library, writing_drafts
from plugins.operations.workspaces import Workspaces
from plugins.operations.recycle import change, listing, expire


def target(store, **fields):
    return {
        "business_id": store.scope["business_id"],
        "topic_id": store.scope["id"],
        **fields,
    }


def move(directory, **body):
    impact = change(directory, {**body, "action": "preview"})
    return change(directory, {**body, "action": "delete", "ticket": impact["ticket"]})[
        "id"
    ]


def action(store, key, state):
    with store.connection() as db:
        db.execute(
            "INSERT INTO actions VALUES (?, 'today', 0,'publish',?,?,?,'{}','today')",
            (key, key, state, json.dumps({"content": {"id": key, "title": key}})),
        )


def test_batch_is_atomic_and_unverified_delivery_must_stay_visible(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    for key in ("a", "b"):
        store.put("content", {"title": key}, key)
    store.put(
        "content_release", {"state": "scheduled", "revision": 1}, "content-release:a"
    )
    body = target(
        store, kind="works", items=[{"kind": "content", "id": k} for k in ("a", "b")]
    )
    preview = change(directory, {**body, "action": "preview"})
    assert preview["counts"]["scheduled"] == 1
    action(store, "b", "unknown")
    with pytest.raises(ValueError, match="核对"):
        change(directory, {**body, "action": "delete", "ticket": preview["ticket"]})
    assert len(store.objects("content")) == 2
    with store.connection() as db:
        db.execute("UPDATE actions SET state='published'")
    with pytest.raises(ValueError, match="变化"):
        change(directory, {**body, "action": "delete", "ticket": preview["ticket"]})
    receipt = move(directory, **body)
    assert not content_library.listing(store)["content"]
    assert content_library.listing(store, filter="published")["actions"]
    assert store.objects("content_release")[0]["state"] == "cancelled"
    change(directory, {"action": "restore", "id": receipt})
    assert len(store.objects("content")) == 2
    assert store.objects("content_release")[0]["state"] == "cancelled"
    assert all(c["require_operator_release"] for c in store.objects("content"))


def test_drafts_expire_and_cannot_cross_profiles_or_resurrect(tmp_path):
    directory = Workspaces(tmp_path / "one")
    store = directory.store()
    draft = writing_drafts.create(store, {"request_id": uuid.uuid4().hex})
    body = target(
        store,
        kind="works",
        items=[{"kind": "draft", "id": draft["id"], "revision": draft["revision"]}],
    )
    receipt = move(directory, **body)
    assert len(listing(directory)["items"]) == 1
    with pytest.raises(ValueError):
        change(Workspaces(tmp_path / "two"), {"action": "restore", "id": receipt})
    expire(directory, datetime.now(UTC) + timedelta(days=31))
    assert listing(directory)["items"] == []
    with pytest.raises(KeyError):
        writing_drafts.detail(store, draft["id"])
    with pytest.raises(ValueError):
        change(directory, {"action": "restore", "id": receipt})


def test_last_topic_can_be_removed_then_business_restored_stopped(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    business = store.scope["business_id"]
    topic = store.scope["id"]
    store.put("content", {"title": "保留"}, "work")
    store.put(
        "content_release",
        {"state": "waiting_slot", "revision": 4},
        "content-release:work",
    )
    receipt = move(directory, **target(store, kind="topic"))
    assert not directory.catalog()["topics"]
    assert directory.blocked(store.scope)
    with pytest.raises(ValueError):
        directory.store(business, topic)
    parent = move(directory, business_id=business, kind="business")
    assert Workspaces(tmp_path).catalog()["current_business_id"] is None
    assert not directory.catalog()["businesses"]
    with pytest.raises(ValueError, match="业务"):
        change(directory, {"action": "restore", "id": receipt})
    change(directory, {"action": "restore", "id": parent})
    change(directory, {"action": "restore", "id": receipt})
    restored = directory.store(business, topic)
    assert restored.policy()[1]["paused"]
    assert directory.catalog()["current_business_id"] is None
    assert restored.objects("content_release")[0]["state"] == "cancelled"
    assert restored.objects("content")[0]["title"] == "保留"


def test_purge_does_not_touch_other_scopes_or_originals(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    from plugins.operations import business_folders

    directory = Workspaces(tmp_path / "data")
    old = directory.store()
    old.put("source", {"title": "旧资料"}, "source")
    folder = tmp_path / "coffee"
    created = business_folders.create(
        directory,
        {"name": "咖啡馆", "folder": str(folder), "request_id": str(uuid.uuid4())},
    )
    original = folder / "原件.txt"
    original.write_text("原件")
    active = directory.store(created["business_id"], created["topic_id"])
    action(active, "published", "published")
    active.put("content", {"title": "已发布"}, "published")
    active.put("content", {"title": "未发布"}, "other")
    child = move(
        directory,
        **target(active, kind="works", items=[{"id": "other", "kind": "content"}]),
    )
    receipt = move(directory, kind="business", business_id=created["business_id"])
    assert not directory.catalog()["current_business_id"]
    assert listing(directory)["records"][0]["title"] == "published"
    with pytest.raises(ValueError):
        change(directory, {"action": "purge", "id": receipt})
    change(directory, {"action": "purge", "id": receipt, "confirmed": True})
    with pytest.raises(ValueError):
        change(directory, {"action": "restore", "id": child})
    assert not listing(directory)["items"]
    assert listing(directory)["records"][0]["title"] == "published"
    assert original.read_text() == "原件"
    assert old.objects("source")[0]["title"] == "旧资料"
    assert directory.catalog()["accounts"]


def test_an_empty_new_workspace_and_nested_topic_recover_safely(tmp_path):
    directory = Workspaces(tmp_path)
    business = directory.catalog()["current_business_id"]
    receipt = move(directory, kind="business", business_id=business)
    change(directory, {"action": "restore", "id": receipt})
    assert directory.store().policy()[1]["paused"]
    directory.update_state("businesses", business, "resume")
    assert directory.catalog()["current_business_id"] == business
    store = directory.store()
    with directory.connection() as db:
        for name, only in [("shared", False), ("personal", True)]:
            db.execute(
                "INSERT INTO resources VALUES (?,'experience',?,?,'today')",
                (
                    business,
                    name,
                    json.dumps({"topic_id": store.scope["id"], "topic_only": only}),
                ),
            )
    ticket = move(directory, **target(store, kind="topic"))
    with directory.connection() as db:
        assert [
            r[0] for r in db.execute("SELECT id FROM resources WHERE kind='experience'")
        ] == ["shared"]
    change(directory, {"action": "restore", "id": ticket})
    with directory.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM resources WHERE kind='experience'"
            ).fetchone()[0]
            == 2
        )


def test_http_trash_survives_deleting_only_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    base = "/api/plugins/operations/workspaces"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        business = client.get(base).json()["current_business_id"]
        body = dict(kind="business", business_id=business, action="preview")
        trash = base + "/trash"
        preview = client.post(trash, json=body)
        assert preview.status_code == 200, preview.text
        body.update(action="delete", ticket=preview.json()["ticket"])
        result = client.post(trash, json=body)
        assert result.status_code == 200, result.text
        assert not client.get(base).json()["businesses"]
        assert client.get(trash).json()["items"][0]["id"] == result.json()["id"]
        assert (
            client.post(
                trash, json=dict(action="restore", id=result.json()["id"])
            ).status_code
            == 200
        )
        assert client.get(base).json()["businesses"][0]["paused"]


def test_recycle_cancels_only_target_queue_and_stale_publication_is_blocked(tmp_path):
    from plugins.operations.analysis_publication import check
    from plugins.operations.planning.revisions import stamp

    directory = Workspaces(tmp_path)
    store = directory.store()
    for key in ("a", "b"):
        store.put("content", {"title": key}, key)
        action(store, key, "queued")
        with store.connection() as db:
            db.execute(
                "INSERT INTO commands VALUES (?,?,'publish','{}','queued',NULL,0,'{}')",
                (key, key),
            )
    receipt = move(
        directory, **target(store, kind="works", items=[{"kind": "content", "id": "a"}])
    )
    with store.connection() as db:
        assert dict(db.execute("SELECT id,state FROM commands")) == {
            "a": "cancelled",
            "b": "queued",
        }
        assert dict(db.execute("SELECT id,state FROM actions")) == {
            "a": "cancelled",
            "b": "queued",
        }
        with pytest.raises(ValueError, match="已删除"):
            check(db, {"kind": "publish", "content": {"id": "a"}}, {})
    sibling = directory.create("第二个主题", business=store.scope["business_id"])
    with pytest.raises(ValueError):
        change(directory, {**sibling, "action": "restore", "id": receipt})
    topic = move(directory, **target(store, kind="topic"))
    change(directory, {"action": "purge", "id": topic, "confirmed": True})
    assert stamp(directory, store.scope["business_id"])
    assert directory.store(sibling["business_id"], sibling["topic_id"]).policy()


def test_unconfirmed_failure_blocks_removal_until_checked(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    store.put("content", {"title": "测试"}, "test")
    action(store, "test", "failed")
    args = target(store, kind="works", items=[{"kind": "content", "id": "test"}])
    with pytest.raises(ValueError, match="核对"):
        move(directory, **args)
    with store.connection() as db:
        db.execute("UPDATE actions SET state='confirmed_not_published'")
    assert move(directory, **args)
