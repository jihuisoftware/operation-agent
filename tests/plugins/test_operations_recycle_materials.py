"""Material removal uses scoped ledgers, leaves originals intact and protects live publication."""

import uuid
import json
from datetime import UTC, datetime, timedelta
import pytest
from plugins.operations import (
    collection_ledger,
    folder_library,
    business_folders,
    source_library,
    analysis_publication,
    business_store,
)
from plugins.operations.workspaces import Workspaces
from plugins.operations.recycle import change, listing, expire
from tests.plugins.test_operations_recycle import target, move


def remove(store, kind, keys, block=False):
    return move(
        store.workspace,
        **target(store, kind="materials", material=kind, ids=keys, block=block),
    )


def test_blocked_urls_are_canonical_scoped_and_reversible(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    policy = store.policy()[1]
    policy.update(enabled=True, topic="咖啡", goal="选豆")
    policy["modules"]["research"] = True
    store.configure(policy, store.policy()[0])
    policy = store.policy()[1]
    url = "https://example.org/post"
    store.put(
        "source",
        {
            "title": "原文",
            "url": url + "?utm_source=feed#anchor",
            "text": "正文",
            "state": "read",
        },
        "a",
    )
    store.put("content", {"title": "草稿", "source_ids": ["a"]}, "draft")
    store.put("organized_source", {"source_id": "a", "category": "实践"}, "org")
    key = remove(store, "source", ["a"], True)
    assert not source_library.catalog(store)["items"]
    assert not store.objects("organized_source")
    assert collection_ledger.reserve(store, policy, "2026-12-13", url) is None
    assert not collection_ledger.budget(store, "2026-12-13")
    assert store.objects("content")[0]["source_ids"] == ["a"]
    with store.connection() as db, pytest.raises(ValueError):
        analysis_publication.check(
            db, {"kind": "publish", "content": {"source_ids": ["a"]}}, policy
        )
    change(directory, dict(action="restore", id=key))
    assert store.objects("organized_source")
    assert source_library.catalog(store)["items"][0]["id"] == "a"
    key = remove(store, "source", ["a"])
    assert not source_library.catalog(store)["blocked"]
    change(directory, dict(action="restore", id=key))
    remove(store, "source", ["a"], True)
    expire(directory, datetime.now(UTC) + timedelta(days=31))
    assert not listing(directory)["items"]
    assert collection_ledger.reserve(store, policy, "2026-12-13", url) is None
    from plugins.operations.recycle_materials import unblock

    unblock(store, url)
    assert source_library.catalog(store)["blocked"] == []


def test_files_are_hidden_not_unlinked(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    directory = Workspaces()
    folder = tmp_path / "files"
    created = business_folders.create(
        directory, dict(name="店铺", folder=str(folder), request_id=str(uuid.uuid4()))
    )
    store = directory.store(created["business_id"], created["topic_id"])
    doc = folder / "选题.txt"
    doc.write_text("内容原件")
    key = remove(store, "file", [doc.name])
    assert not any(r["name"] == doc.name for r in folder_library.browse(store))
    assert doc.read_text() == "内容原件"
    change(directory, dict(action="restore", id=key))
    assert any(r["name"] == doc.name for r in folder_library.browse(store))
    with pytest.raises(ValueError):
        remove(store, "file", ["../other.txt"])


def test_dataset_and_batch_restore_excludes_deleted_rows(tmp_path):
    d = Workspaces(tmp_path)
    s = d.store()
    with s.connection() as db:
        db.execute(
            "INSERT INTO business_datasets VALUES ('set',1,?)",
            (json.dumps(dict(name="表", active=True, batches=["one", "two"])),),
        )
        for batch in ("one", "two"):
            db.execute(
                "INSERT INTO business_batches VALUES (?,'set',?,?)",
                (batch, batch, json.dumps(dict(id=batch, dataset_id="set"))),
            )
            db.execute(
                "INSERT INTO business_rows VALUES (?,1,'set','2026-12-13',NULL,'{}')",
                (batch,),
            )
    key = remove(s, "batch", ["one"])
    assert business_store.datasets(s)[0]["batches"] == ["two"]
    change(d, dict(action="restore", id=key))
    assert business_store.datasets(s)[0]["batches"] == ["one", "two"]
    key = remove(s, "dataset", ["set"])
    assert not business_store.datasets(s)
    change(d, dict(action="restore", id=key))
    assert business_store.datasets(s)[0]["version"] > 1
    key = remove(s, "dataset", ["set"])
    change(d, dict(action="purge", id=key, confirmed=True))
    with s.connection() as db:
        assert db.execute("SELECT count(*) FROM business_rows").fetchone()[0] == 0


def test_asset_in_sibling_schedule_and_bulk_validation(tmp_path):
    d = Workspaces(tmp_path)
    s = d.store()
    s.put("asset", dict(name="示例", authorized=True, revoked=False), "a")
    other = d.create("其他", business=s.scope["business_id"])
    s = d.store(s.scope["business_id"], s.scope["id"])
    sibling = d.store(other["business_id"], other["topic_id"])
    sibling.put("content", {"title": "已排期", "asset_ids": ["a"]}, "p")
    sibling.put(
        "content_release",
        {"state": "scheduled", "content_id": "p"},
        "content-release:p",
    )
    with pytest.raises(ValueError, match="排期"):
        remove(s, "asset", ["a"])
    with sibling.connection() as db:
        db.execute("DELETE FROM objects WHERE kind='content_release'")
    with pytest.raises(ValueError):
        remove(s, "asset", ["a", "missing"])
    key = remove(s, "asset", ["a"])
    assert d.store(other["business_id"], other["topic_id"]).objects("asset")[0][
        "revoked"
    ]
    change(d, dict(action="restore", id=key))
    assert not d.store(other["business_id"], other["topic_id"]).objects("asset")[0][
        "revoked"
    ]


def test_removed_classification_does_not_repeat_or_hide_source(tmp_path):
    from plugins.operations.organization import materials, material_id

    d = Workspaces(tmp_path)
    store = d.store()
    policy = store.policy()[1]
    day = "2026-12-13"
    original = {
        "id": "s",
        "title": "收纳",
        "text": "资料",
        "day": day,
        "scope_topic": policy["topic"],
    }
    store.put("source", original, "s")
    identity = material_id(policy, original)
    store.put(
        "organized_source", {"scope_topic": policy["topic"], "source_id": "s"}, identity
    )
    assert materials(store, policy, day)[0][1]
    key = remove(store, "organized", [identity])
    assert not materials(store, policy, day)
    assert store.objects("source")
    change(d, {"action": "restore", "id": key})
    assert materials(store, policy, day)[0][1]


def test_scoped_material_http_removal_and_release_warning(tmp_path, monkeypatch):
    from hermes_cli import web_server
    from starlette.testclient import TestClient
    from plugins.operations import content_library

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    directory = Workspaces()
    store = directory.store()
    url = "https://example.org/lesson"
    store.put(
        "source", {"title": "选豆", "text": "原文", "url": url, "state": "read"}, "s"
    )
    store.put("content", {"title": "指南", "source_ids": ["s"]}, "c")
    path = "/api/plugins/operations/workspaces/trash"
    scope = target(store)
    body = dict(kind="materials", material="source", ids=["s"], block=True)
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        preview = client.post(path, params=scope, json=dict(body, action="preview"))
        assert preview.status_code == 200, preview.text
        assert preview.json()["counts"]["references"] == 1
        result = client.post(
            path,
            params=scope,
            json=dict(body, action="delete", ticket=preview.json()["ticket"]),
        )
        assert result.status_code == 200, result.text
        assert content_library.listing(store, compact=True)["content"][0][
            "material_problem"
        ]
        assert (
            client.post(
                "/api/plugins/operations/sources/unblock",
                params=scope,
                json={"url": url},
            ).status_code
            == 200
        )
        assert (
            client.post(
                path,
                params=scope,
                json={"action": "restore", "id": result.json()["id"]},
            ).status_code
            == 200
        )
        assert not content_library.listing(store, compact=True)["content"][0].get(
            "material_problem"
        )
