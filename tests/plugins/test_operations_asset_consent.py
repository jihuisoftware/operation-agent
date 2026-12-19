"""A renewed right to use an image does not renew a previous publication approval."""
from datetime import datetime

import pytest
from starlette.testclient import TestClient

from plugins.operations import automatic_review, content_release, service, workspace_broker
from plugins.operations.business_run import permit_submit
from plugins.operations.publication_snapshot import asset_bytes
from tests.plugins.test_operations_content_review import manuscript as prepare, approve
from tests.plugins.test_operations_automatic_review import configure, good
from tests.plugins.test_operations_write_attempts import topic as queued, grant, poll, REFERENCE


@pytest.fixture
def topic(tmp_path, monkeypatch):
    return queued.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def manuscript(tmp_path, monkeypatch):
    return prepare.__wrapped__(tmp_path, monkeypatch)


def refresh(store):
    return store.workspace.store(store.scope["business_id"], store.scope["id"])


def peer(store):
    directory = store.workspace
    new = directory.create("同业务其他主题", business=store.scope["business_id"])
    return directory.store(new["business_id"], new["topic_id"])


def renew(store, *, revoke=True):
    other = peer(store)
    row = other.objects("asset")[0]
    raw = asset_bytes(row, other)
    if revoke:
        service.revoke_asset(other, row["id"])
    assert other.add_asset(row["name"], raw, True) == row["id"]
    assert not refresh(store).objects("asset")[0].get("revoked")


@pytest.mark.parametrize("protocol", ["legacy", "negotiated"])
def test_inflight_permit_stays_with_original_asset_consent(topic, protocol):
    if protocol == "negotiated":
        command = poll(topic)["command"]
    else:
        command = workspace_broker.poll(topic.workspace, topic.scope["account"], "web", False)["command"]
    renew(topic)
    current = refresh(topic)
    with current.connection() as db, pytest.raises(ValueError):
        db.execute("BEGIN IMMEDIATE")
        permit_submit(current, db, command["id"], "web", current.scope["run_epoch"],
                      write_attempt=command.get("write_attempt"))
    with current.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()


def test_old_queue_is_blocked_even_after_the_original_image_returns(topic):
    renew(topic)
    assert not poll(refresh(topic)).get("command")


def test_repeated_upload_without_revocation_does_not_cancel_work(topic):
    command = poll(topic)["command"]
    renew(topic, revoke=False)
    assert grant(refresh(topic), command)["operation"] == "publish.post"


def test_new_human_approval_after_renewal_is_valid_but_prior_schedule_is_not(manuscript):
    store, _, _, draft = manuscript
    due, body, release = approve(store, draft)
    renew(store)
    store = refresh(store)
    store.execution_now = due
    action = {"kind": "publish", "account_id": "me", "content": draft, "release_revision": release["revision"]}
    with store.connection() as db:
        assert not content_release.authorization(store, db, action, *store.policy())
        assert content_release.load(db, draft["id"])["state"] == "needs_attention"
    cancelled = content_release.cancel(store, draft["id"], release["revision"])
    next_release = content_release.review(store, draft["id"], {**body, "expected_revision": cancelled["revision"]})
    action["release_revision"] = next_release["revision"]
    store.execution_now = datetime.fromisoformat(next_release["publish_at"])
    with store.connection() as db:
        assert content_release.authorization(store, db, action, *store.policy())


def test_automatic_decision_is_not_carried_over_to_new_consent(manuscript, monkeypatch):
    from plugins.operations import content_library
    store, _, _, draft = manuscript
    settings = configure(store)
    monkeypatch.setattr("plugins.operations.content.check_content", lambda *a: good("text"))
    monkeypatch.setattr("plugins.operations.visual_review.for_content", lambda *a: good("visual"))
    decision = automatic_review.evaluate(store, draft, settings, recheck=True)
    assert decision["approved"]
    renew(store)
    store = refresh(store)
    fresh = content_release.manuscript(store, draft["id"])
    with store.connection() as db:
        assert not automatic_review.decision_current(db, fresh, decision)
    for compact in (True, False):
        row = content_library.listing(store, record=draft["id"], compact=compact)["content"][0]
        assert not row["automatic_review"]["approved"] and "重新审核" in row["automatic_review"]["reason"]
    assert content_release.manuscript(store, draft["id"])["automatic_review"] == decision
    reviewed = automatic_review.evaluate(store, fresh, settings, recheck=True)
    with store.connection() as db:
        assert automatic_review.decision_current(db, content_release.manuscript(store, draft["id"]), reviewed)


def test_late_platform_success_is_kept_after_asset_revocation(topic):
    command = poll(topic)["command"]
    grant(topic, command)
    renew(topic)
    store = refresh(topic)
    proof = {**REFERENCE, "state": "published", "evidence": "original post id", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    store.acknowledge(command["id"], "web", proof, write_attempt=command["write_attempt"])
    with store.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "published"


def test_desktop_approval_is_bound_to_the_card_even_when_digest_is_identical(manuscript, monkeypatch):
    from hermes_cli import web_server

    store, _, _, draft = manuscript
    monkeypatch.setattr("plugins.operations.runtime.ensure_schedule", lambda *_: None)
    base = "/api/plugins/operations"
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = base + "/content/" + draft["id"]
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        params = dict(**scope, compact=True, record=draft["id"])
        previous = client.get(base + "/library/content", params=params).json()["content"][0]
        body = dict(expected_revision=0, content_revision=previous["content_revision"], version=previous["policy_version"])
        renew(store)
        for fields in (body, {**body, "confirmed_assets": previous["asset_consent"]}):
            assert client.post(path + "/approve", params=scope, json=fields).status_code == 400
        current = client.get(base + "/library/content", params=params).json()["content"][0]
        detail = client.get(path + "/details", params=scope).json()["content"]
        assert current["asset_consent"] and detail["asset_consent"] == current["asset_consent"]
        approved = client.post(path + "/approve", params=scope, json={**body, "confirmed_assets": current["asset_consent"]})
        assert approved.status_code == 200, approved.text
        assert approved.json()["asset_consent"] == current["asset_consent"]


def test_withdrawal_during_automatic_review_does_not_save_a_pass(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    settings = configure(store)
    monkeypatch.setattr("plugins.operations.content.check_content", lambda *a: good("text"))

    def replace_during_review(*args):
        renew(store)
        return good("visual")

    monkeypatch.setattr("plugins.operations.visual_review.for_content", replace_during_review)
    with pytest.raises(ValueError, match="配图授权"):
        automatic_review.evaluate(store, draft, settings, recheck=True)
    assert not content_release.manuscript(refresh(store), draft["id"]).get("automatic_review")


def test_restoring_a_recycled_image_does_not_restore_the_automatic_pass(manuscript, monkeypatch):
    from plugins.operations.recycle import change
    from tests.plugins.test_operations_recycle_materials import remove

    store, _, _, draft = manuscript
    settings = configure(store)
    monkeypatch.setattr("plugins.operations.content.check_content", lambda *a: good("text"))
    monkeypatch.setattr("plugins.operations.visual_review.for_content", lambda *a: good("visual"))
    decision = automatic_review.evaluate(store, draft, settings, recheck=True)
    receipt = remove(store, "asset", draft["asset_ids"])
    change(store.workspace, {"action": "restore", "id": receipt})
    store = refresh(store)
    fresh = content_release.manuscript(store, draft["id"])
    assert not store.objects("asset")[0]["revoked"]
    with store.connection() as db:
        assert not automatic_review.decision_current(db, fresh, decision)


def test_old_topic_mirror_cannot_restore_a_stale_authorization(topic):
    topic2 = peer(topic)
    row = topic2.objects("asset")[0]
    raw = asset_bytes(row, topic2)
    picked = poll(topic)["command"]
    renew(topic)
    assert topic2.add_asset(row["name"], raw, True) == row["id"]
    with pytest.raises(ValueError):
        grant(refresh(topic), picked)
