"""Restore layout holds independently from external outcomes, without reviving the command."""

import hashlib
import json
import sqlite3
from zipfile import ZipFile

import pytest
from starlette.testclient import TestClient

from plugins.operations import portable
from plugins.operations.execution import layout_holds
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_portable_effects as support
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.test_operations import action
from tests.plugins.test_operations_principal_ledger import setup
from tests.plugins.test_operations_publication_independence import manuscript


def freeze(tmp_path, kind, armed):
    store = setup(Workspaces(tmp_path / "source"))
    proposal = manuscript("original") if kind == "publish" else action(target="note:original")
    identity = store.reserve_action(proposal, 1)
    command = writes.poll(store)["command"]
    if armed:
        binding = {"comment_baseline": {"target": proposal["target"], "ids": []}} if kind == "comment" else {}
        writes.grant(store, command, **binding)
    store.acknowledge(command["id"], "web", {
        "state": "unknown" if armed else "blocked", "error_code": layout_holds.DRIFT[kind],
        "error": "页面控件变化", "dispatch_state": "submission_started" if armed else "read_only",
        "submitted": armed,
    }, write_attempt=command["write_attempt"])
    if kind == "comment":
        # Old exports may retain a review without the original command binding.
        store.put("block", {"action_id": identity, "kind": kind, "version": 1,
                            "error_code": layout_holds.DRIFT[kind]})
    assert store.blocked(kind, 1)
    return store, identity


def review(directory, scope, **change):
    return support.inspect_effects(directory, scope, **change)


@pytest.mark.parametrize("kind", ["publish", "comment"])
@pytest.mark.parametrize("armed", [False, True])
def test_restore_preserves_only_the_affected_operation_and_requires_independent_review(tmp_path, kind, armed):
    source, identity = freeze(tmp_path, kind, armed)
    scope = source.scope
    destination, path = support.transfer(tmp_path, source)
    verified = portable.verify(path)
    assert verified["schema"] == 3 and verified["pending"] == 1 + int(armed)
    directory = Workspaces(destination.root)
    other = "publish" if kind == "comment" else "comment"
    store = directory.store(scope["business_id"], scope["id"])
    assert store.scope["paused"] and store.blocked(kind, 1) and not store.blocked(other, 1)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert layout_holds.summary(db, kind)["transferred"] is True
    entries = review(directory, scope)["items"]
    notice, = [r for r in entries if r["operation"] == kind + "_layout"]
    assert notice["reference"] == identity[:16] and notice["state"] == "pending"
    with pytest.raises(ValueError):
        review(directory, scope, action="resolve", id=notice["id"], outcome="absent")
    if armed:
        pending, = [r for r in entries if r["operation"] == kind]
        assert not notice["review"] and notice["awaiting_result"]
        with pytest.raises(ValueError):
            review(directory, scope, action="review_layout", id=notice["id"], review=None)
        review(directory, scope, action="resolve", id=pending["id"], outcome="applied")
        assert store.blocked(kind, 1)
    restored = support.restart(directory, scope)
    proposal = manuscript("different") if kind == "publish" else action(target="note:different")
    with pytest.raises(ValueError, match="暂停"):
        restored.reserve_action(proposal, restored.policy()[0])
    current = next(r for r in review(directory, scope)["items"] if r["id"] == notice["id"])
    assert current["review"] and not current["awaiting_result"]
    body = {"action": "review_layout", "id": current["id"], "review": current["review"]}
    with pytest.raises(ValueError):
        review(directory, scope, **{**body, "review": "stale"})
    result = review(directory, scope, **body)
    assert result["counts"]["reviewed"] == 1
    with pytest.raises(ValueError):
        review(directory, scope, **body)
    assert not restored.blocked(kind, restored.policy()[0])
    assert not restored.claim("web")
    if armed:
        original = manuscript("original") if kind == "publish" else action(target="note:original")
        with pytest.raises(ValueError, match="迁移"):
            restored.reserve_action(original, restored.policy()[0])
    assert restored.reserve_action(proposal, restored.policy()[0])


def test_second_transfer_keeps_pause_and_a_completed_review_stays_closed(tmp_path):
    source, _ = freeze(tmp_path, "comment", False)
    first, _ = support.transfer(tmp_path, source)
    scope = source.scope
    pending = tmp_path / "pending.zip"
    portable.export_business(first, scope["business_id"], pending)
    second = Workspaces(tmp_path / "second")
    assert portable.restore(second, pending)["pending"] == 1
    row, = review(second, scope)["items"]
    assert second.store(scope["business_id"], scope["id"]).blocked("comment", 1)
    review(second, scope, action="review_layout", id=row["id"], review=row["review"])
    cleared = tmp_path / "cleared.zip"
    portable.export_business(second, scope["business_id"], cleared)
    third = Workspaces(tmp_path / "third")
    assert portable.restore(third, cleared)["pending"] == 0
    assert review(third, scope)["counts"] == {"reviewed": 1}
    assert not third.store(scope["business_id"], scope["id"]).blocked("comment", 1)


def test_queued_sibling_refused_due_to_a_hold_does_not_invent_a_second_page_review(tmp_path):
    source = setup(Workspaces(tmp_path / "source"))
    version, policy = source.policy()
    policy["limits"]["publish"] = 3
    version = source.configure(policy, version)
    first = source.reserve_action(manuscript("original"), version)
    command = writes.poll(source)["command"]
    assert source.reserve_action(manuscript("queued"), version)
    source.acknowledge(command["id"], "web", {
        "state": "blocked", "error_code": "PUBLISH_LAYOUT_CHANGED",
        "submitted": False, "dispatch_state": "read_only",
    }, write_attempt=command["write_attempt"])
    assert not writes.poll(source)["command"]
    with source.connection() as db:
        assert db.execute("SELECT count(*) FROM actions WHERE state='blocked'").fetchone()[0] == 2
    directory, path = support.transfer(tmp_path, source)
    assert portable.verify(path)["pending"] == 1
    entry, = review(directory, source.scope)["items"]
    assert entry["reference"] == first[:16] and entry["operation"] == "publish_layout"


def test_invalid_layout_records_fail_before_installation(tmp_path):
    source, _ = freeze(tmp_path, "publish", True)
    path = tmp_path / "original.zip"
    portable.export_business(source.workspace, source.scope["business_id"], path)
    with ZipFile(path) as archive:
        data = json.loads(archive.read("manifest.json"))
    assert data["schema"] == 3
    topic, = data["topics"]
    topic["effects"] = [e for e in topic["effects"] if e["operation"] == "publish"]
    raw = json.dumps(data).encode()
    broken = tmp_path / "broken.zip"
    with ZipFile(broken, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    directory = Workspaces(tmp_path / "clean")
    with pytest.raises(ValueError, match="页面"):
        portable.restore(directory, broken)
    with sqlite3.connect(directory.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM transfer_effects").fetchone()


def test_layout_check_rejects_a_changed_login_and_rolls_back_a_failed_ledger_write(tmp_path):
    source, _ = freeze(tmp_path, "publish", False)
    directory, _ = support.transfer(tmp_path, source)
    scope = source.scope
    store = directory.store(scope["business_id"], scope["id"])
    first, = review(directory, scope)["items"]
    body = {"action": "review_layout", "id": first["id"], "review": first["review"]}
    with directory.connection() as db:
        db.execute("UPDATE accounts SET held=1 WHERE id=?", (store.scope["account"],))
        db.execute("UPDATE accounts SET held=0 WHERE id=?", (store.scope["account"],))
    with pytest.raises(ValueError):
        review(directory, scope, **body)
    current, = review(directory, scope)["items"]
    assert current["review"] != first["review"]
    with directory.connection() as db:
        db.execute("""CREATE TRIGGER interrupt_review BEFORE UPDATE OF state ON transfer_effects
                      BEGIN SELECT RAISE(ABORT,'模拟记录失败'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="模拟记录失败"):
        review(directory, scope, **{**body, "review": current["review"]})
    assert store.blocked("publish", 1)
    assert review(directory, scope)["counts"] == {"pending": 1}


def test_legacy_drift_receipt_is_conservatively_frozen_and_mixed_import_never_downgrades_directory(tmp_path):
    source, _ = freeze(tmp_path, "comment", False)
    original = tmp_path / "original.zip"
    portable.export_business(source.workspace, source.scope["business_id"], original)
    with ZipFile(original) as archive:
        data = json.loads(archive.read("manifest.json"))
    data["schema"] = 2
    data["topics"][0]["effects"] = []
    data["topics"][0]["receipts"][0]["result"].pop("dispatch_state")
    raw = json.dumps(data).encode()
    legacy = tmp_path / "legacy.zip"
    with ZipFile(legacy, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    directory = Workspaces(tmp_path / "restored")
    assert portable.restore(directory, legacy)["pending"] == 1
    unrelated = support.pending_source(tmp_path / "second")
    mixed = tmp_path / "second.zip"
    portable.export_business(unrelated.workspace, unrelated.scope["business_id"], mixed)
    assert portable.verify(mixed)["schema"] == 2
    portable.restore(directory, mixed)
    reopened = Workspaces(directory.root)
    with reopened.connection() as db:
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 3
    assert reopened.store(source.scope["business_id"], source.scope["id"]).blocked("comment", 1)
    assert not reopened.store(unrelated.scope["business_id"], unrelated.scope["id"]).blocked("comment", 1)


def test_private_layout_review_cannot_resume_business_or_issue_authority(tmp_path, monkeypatch):
    from hermes_cli import web_server

    source, _ = freeze(tmp_path, "publish", False)
    archive = tmp_path / "migration.zip"
    business = source.scope["business_id"]
    portable.export_business(source.workspace, business, archive)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "local"))
    directory = Workspaces()
    portable.restore(directory, archive)
    api = "/api/plugins/operations/workspaces"
    with TestClient(web_server.app) as client:
        endpoint = api + "/transfer-checks"
        assert client.post(endpoint, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        catalog = client.get(api).json()
        query = {"action": "list", "business": business, "epoch": catalog["run_epoch"]}
        entry, = client.post(endpoint, json=query).json()["items"]
        change = {**query, "action": "review_layout", "id": entry["id"], "review": entry["review"]}
        assert client.post(endpoint, json={**change, "business": catalog["current_business_id"]}).status_code == 400
        assert client.post(endpoint, json=change).json()["counts"] == {"reviewed": 1}
        assert client.post(endpoint, json=change).status_code == 400
        assert client.get(api).json()["current_business_id"] == catalog["current_business_id"]
    restored = directory.store(business, source.scope["id"])
    assert restored.scope["paused"] and not restored.policy()[1]["enabled"]
    with restored.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
