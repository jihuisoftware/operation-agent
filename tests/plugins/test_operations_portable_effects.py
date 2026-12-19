"""T15: A restored archive contains reconciliation facts, never an executable job."""
import hashlib
import json
from zipfile import ZipFile

import pytest
from starlette.testclient import TestClient

from plugins.operations import portable, portable_effects
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action
from tests.plugins.test_operations_message_review import prepare, decide
from tests.plugins.test_operations_principal_ledger import DAY, count, login, setup
from tests.plugins.test_operations_publication_independence import manuscript


def transfer(tmp_path, store):
    path = tmp_path / "business.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, path)
    target = Workspaces(tmp_path / "target")
    portable.restore(target, path)
    return target, path


def restart(directory, scope):
    directory.update_state("businesses", scope["business_id"], "resume")
    store = directory.store(scope["business_id"], scope["id"])
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, account_id="me")
    policy["receive"]["reply"] = True
    policy["allowed"].update(publish=True, comment=True, reply=True)
    store.configure(policy, version)
    login(store)
    return store


@pytest.mark.parametrize("state", ["running", "unknown", "submitted", "published"])
def test_restored_post_cannot_be_sent_again_by_another_slot(tmp_path, state):
    store = setup(Workspaces(tmp_path / "source"))
    identity = store.reserve_action(manuscript("same"), 1, DAY)
    command = store.claim("web")
    if state != "running":
        store.acknowledge(command["id"], "web", {"state": state, "evidence": "reference"})
    target, _ = transfer(tmp_path, store)
    restored = restart(target, store.scope)
    assert not restored.claim("web")
    with pytest.raises(ValueError, match="迁移"):
        restored.reserve_action(manuscript("same"), restored.policy()[0], DAY)
    assert count(target, "publish") == 0
    assert restored.reserve_action(manuscript("other"), restored.policy()[0], DAY)
    assert identity


def test_repeating_a_restored_comment_is_blocked_even_with_different_text(tmp_path):
    source = setup(Workspaces(tmp_path / "source"))
    source.reserve_action(action(), 1, DAY)
    assert source.claim("web")
    target, _ = transfer(tmp_path, source)
    restored = restart(target, source.scope)
    with pytest.raises(ValueError, match="迁移"):
        restored.reserve_action({**action(), "text": "换一句话"}, restored.policy()[0], DAY)
    assert count(target, "comment") == 0


def test_pending_notification_has_no_portable_message_body_or_replay_permission(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"],
                           store=Workspaces(tmp_path / "source").store())
    login(store)
    for operation in ("generate", "approve", "execute"):
        decide(store, ident, operation)
    assert store.claim("web")
    target, path = transfer(tmp_path, store)
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert "答复" not in json.dumps(manifest["topics"][0]["receipts"], ensure_ascii=False)
    restored = restart(target, store.scope)
    restored, other = prepare(tmp_path, monkeypatch, "reply", ["reply"], store=restored)
    for operation in ("generate", "approve"):
        decide(restored, other, operation)
    with pytest.raises(ValueError, match="迁移"):
        decide(restored, other, "execute")
    assert not restored.claim("web")


def pending_source(tmp_path):
    source = setup(Workspaces(tmp_path / "source"))
    source.reserve_action(action(), 1, DAY)
    assert source.claim("web")
    return source


def test_separate_notification_effects_incorporate_later_read_only_evidence(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"],
                           store=Workspaces(tmp_path / "source").store())
    login(store)
    for operation in ("generate", "approve", "execute"):
        decide(store, ident, operation)
    command = store.claim("web")
    store.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True, "verified": {"like": "liked"}})
    original = tmp_path / "partial.zip"
    assert portable.export_business(store.workspace, store.scope["business_id"], original)["pending"] == 1
    decide(store, ident, "verify_review")
    check = store.claim("web")
    assert check["payload"]["verify_only"]
    store.acknowledge(check["id"], "web", {"state": "confirmed", "verified": {"reply": "matched"}})
    destination, _ = transfer(tmp_path, store)
    items = inspect_effects(destination, store.scope)["items"]
    assert sorted((item["operation"], item["state"]) for item in items) == [("like", "applied"), ("reply", "applied")]


def test_queued_only_and_verified_unsent_do_not_resurrect_or_lock_the_target(tmp_path):
    source = setup(Workspaces(tmp_path / "source"))
    source.reserve_action(manuscript("never sent"), 1, DAY)
    command = source.claim("web")
    source.acknowledge(command["id"], "web", {"state": "failed", "submitted": False, "dispatch_state": "not_started"})
    source.reserve_action(action(), 1, DAY)
    directory, path = transfer(tmp_path, source)
    assert portable.verify(path)["pending"] == 0
    with directory.connection() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    restored = restart(directory, source.scope)
    assert not restored.claim("web")
    assert restored.reserve_action(manuscript("never sent"), restored.policy()[0], DAY)


def test_restore_rejects_a_missing_pending_effect_even_with_a_matching_manifest_digest(tmp_path):
    source = pending_source(tmp_path)
    _, path = transfer(tmp_path, source)
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    manifest["topics"][0]["effects"] = []
    raw = json.dumps(manifest).encode()
    malformed = tmp_path / "missing.zip"
    with ZipFile(malformed, "x") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="缺少必要"):
        portable.verify(malformed)


def inspect_effects(directory, scope, **change):
    body = dict(action="list", business=scope["business_id"], epoch=directory.catalog()["run_epoch"])
    return portable_effects.review(directory, {**body, **change})


@pytest.mark.parametrize("outcome", ["absent", "applied"])
def test_operator_result_is_final_and_survives_another_backup(tmp_path, outcome):
    source = pending_source(tmp_path)
    directory, path = transfer(tmp_path, source)
    assert portable.verify(path)["pending"] == 1
    entry, = inspect_effects(directory, source.scope)["items"]
    assert entry["state"] == "pending" and entry["identified"]
    assert not {"effect", "target", "account_id", "worker"} & entry.keys()
    choice = dict(action="resolve", id=entry["id"], outcome=outcome)
    for mismatch in ({"epoch": 0}, {"epoch": True}, {"id": "wrong"}, {"outcome": "retry"}, {"step": "send"}):
        with pytest.raises(ValueError):
            inspect_effects(directory, source.scope, **{**choice, **mismatch})
    reviewed = inspect_effects(directory, source.scope, **choice)
    assert reviewed["counts"] == {outcome: 1}
    with pytest.raises(ValueError):
        inspect_effects(directory, source.scope, **choice)
    local = directory.store(source.scope["business_id"], source.scope["id"])
    assert local.scope["paused"] and not local.objects("content_release")
    with local.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
    path2 = tmp_path / "second.zip"
    portable.export_business(directory, source.scope["business_id"], path2)
    other = Workspaces(tmp_path / "third")
    assert portable.restore(other, path2)["pending"] == 0
    assert inspect_effects(other, source.scope)["items"] == reviewed["items"]
    restored = restart(other, source.scope)
    if outcome == "absent":
        assert restored.reserve_action(action(), restored.policy()[0], DAY)
    else:
        with pytest.raises(ValueError, match="已办理"):
            restored.reserve_action(action(), restored.policy()[0], DAY)


def test_no_authority_comes_back_with_a_permitted_attempt(tmp_path, monkeypatch):
    from tests.plugins.test_operations_write_attempts import topic, poll, grant

    source = topic.__wrapped__(tmp_path, monkeypatch)
    command = poll(source)["command"]
    permit = grant(source, command)
    source.put("content", {"title": "新稿", "automatic_review": {"approved": True}, "ready": True}, "new")
    target, path = transfer(tmp_path, source)
    with ZipFile(path) as archive:
        raw = archive.read("manifest.json")
        for value in (permit["id"], permit["attempt_id"], command["write_attempt"]["endpoint_id"]):
            assert value.encode() not in raw
    restored = target.store(source.scope["business_id"], source.scope["id"])
    assert all(not c.get("automatic_review") and not c["ready"] for c in restored.objects("content"))
    assert not restored.policy()[1]["enabled"] and restored.scope["paused"]
    with restored.connection() as db:
        for table in ("commands", "actions", "write_attempts", "write_permits", "directory.phone_lessons",
                      "directory.read_endpoints", "directory.search_lessons", "directory.account_leases"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
    assert inspect_effects(target, source.scope)["counts"] == {"pending": 1}


def test_interrupted_install_can_be_repeated_without_publishing_partial_work(tmp_path, monkeypatch):
    source = pending_source(tmp_path)
    business = source.scope["business_id"]
    source.workspace.create("主题二", business=business)
    archive = tmp_path / "source.zip"
    portable.export_business(source.workspace, business, archive)
    destination = Workspaces(tmp_path / "clean")
    before = destination.catalog()
    files = set((destination.root / "topics").glob("*.db"))
    publish = portable.publish_exclusive
    attempted = []

    def interrupt(source_file, target):
        attempted.append(target)
        if len(attempted) == 2:
            raise OSError("simulated interruption")
        publish(source_file, target)

    with monkeypatch.context() as patch:
        patch.setattr(portable, "publish_exclusive", interrupt)
        with pytest.raises(OSError, match="interruption"):
            portable.restore(destination, archive)
    assert destination.catalog() == before
    assert set((destination.root / "topics").glob("*.db")) == files
    with destination.connection() as db:
        assert not db.execute("SELECT 1 FROM transfer_effects").fetchone()
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 1
    assert portable.restore(destination, archive)["topics"] == 2
    assert inspect_effects(destination, source.scope)["counts"] == {"pending": 1}
    with pytest.raises(ValueError, match="已存在"):
        portable.restore(destination, archive)


def test_recovery_fence_survives_reopen_and_rejects_a_missing_ledger(tmp_path):
    source = pending_source(tmp_path)
    directory, _ = transfer(tmp_path, source)
    with directory.connection() as db:
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 2
        db.execute("DROP INDEX transfer_effect_key")
    reopened = Workspaces(directory.root)
    assert inspect_effects(reopened, source.scope)["counts"] == {"pending": 1}
    with reopened.connection() as db:
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 2
        db.execute("DROP TABLE transfer_effects")
    with pytest.raises(ValueError, match="迁移核对记录缺失"):
        Workspaces(directory.root)


def test_active_destination_cannot_claim_a_colliding_local_job_after_import(tmp_path):
    source = pending_source(tmp_path)
    destination = Workspaces(tmp_path / "other")
    existing = setup(destination)
    identity = existing.reserve_action(action(), 1, DAY)
    archive = tmp_path / "old.zip"
    portable.export_business(source.workspace, source.scope["business_id"], archive)
    portable.restore(destination, archive)
    assert not existing.claim("web")
    with existing.connection() as db:
        result = db.execute("SELECT result FROM actions WHERE id=?", (identity,)).fetchone()[0]
        assert json.loads(result)["error_code"] == "TRANSFER_PENDING"
    assert count(destination, "comment") == 1


def test_already_claimed_local_command_is_rechecked_before_its_permit(tmp_path):
    from plugins.operations.business_run import permit_submit

    source = pending_source(tmp_path)
    directory = Workspaces(tmp_path / "other")
    local = setup(directory)
    local.reserve_action(action(), 1, DAY)
    command = local.claim("web")
    archive = tmp_path / "old.zip"
    portable.export_business(source.workspace, source.scope["business_id"], archive)
    portable.restore(directory, archive)
    with local.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="迁移"):
            permit_submit(local, db, command["id"], "web", local.scope["run_epoch"])
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()


def test_device_or_business_changes_cannot_remove_a_pending_check(tmp_path):
    from plugins.operations.recycle import change

    source = pending_source(tmp_path)
    target, _ = transfer(tmp_path, source)
    business = source.scope["business_id"]
    with pytest.raises(ValueError, match="迁移"):
        target.update_state("businesses", business, "archive")
    with pytest.raises(ValueError, match="迁移"):
        change(target, dict(action="preview", kind="business", business_id=business))
    assert inspect_effects(target, source.scope)["counts"] == {"pending": 1}


def test_legacy_unidentified_pending_action_requires_review_before_activation(tmp_path):
    source = pending_source(tmp_path)
    business = source.scope["business_id"]
    base = tmp_path / "current.zip"
    portable.export_business(source.workspace, business, base)
    with ZipFile(base) as archive:
        data = json.loads(archive.read("manifest.json"))
    data["schema"] = 1
    del data["topics"][0]["effects"]
    raw = json.dumps(data).encode()
    path = tmp_path / "legacy.zip"
    with ZipFile(path, "x") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    destination = Workspaces(tmp_path / "clean")
    assert portable.restore(destination, path)["pending"] == 1
    entry, = inspect_effects(destination, source.scope)["items"]
    assert not entry["identified"]
    with pytest.raises(ValueError, match="旧备份"):
        destination.update_state("businesses", business, "resume")
    inspect_effects(destination, source.scope, action="resolve", id=entry["id"], outcome="applied")
    destination.update_state("businesses", business, "resume")


def test_http_review_uses_original_business_and_never_creates_a_new_action(tmp_path, monkeypatch):
    from hermes_cli import web_server

    source = pending_source(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "isolated-home"))
    directory = Workspaces()
    business = source.scope["business_id"]
    path = tmp_path / "archive.zip"
    portable.export_business(source.workspace, business, path)
    portable.restore(directory, path)
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = "/api/plugins/operations/workspaces"
        catalog = client.get(base).json()
        restored = next(item for item in catalog["businesses"] if item["id"] == business)
        assert restored["transfer_checks"] == {"pending": 1, "total": 1}
        api = base + "/transfer-checks"
        request = dict(action="list", business=business, epoch=catalog["run_epoch"])
        entry, = client.post(api, json=request).json()["items"]
        params = dict(business_id=catalog["current_business_id"], topic_id=catalog["topics"][0]["id"])
        assert client.post(api, params=params, json=request).status_code == 400
        response = client.post(api, json={**request, "action": "resolve", "id": entry["id"], "outcome": "absent"})
        assert response.json()["counts"] == {"absent": 1}
        assert client.get(base).json()["current_business_id"] == catalog["current_business_id"]
    with directory.store(business, source.scope["id"]).connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
