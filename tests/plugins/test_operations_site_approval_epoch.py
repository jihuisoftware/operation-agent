"""An old page must not grant a new external action after manual control changed hands."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from plugins.operations import readiness, site_publications as sites
from plugins.operations.store import Store
from tests.plugins import test_operations_site_delivery as reply
from tests.plugins import test_operations_site_publications as distribution
from tests.plugins.test_operations_inbox_drafts import detail
from tests.plugins.test_operations_scheduled_inboxes import observe

topic = distribution.topic
POST = distribution.POST


def offer(store, *destinations):
    view = sites.catalog(store, POST)
    options = {row["site"]: row["binding"] for row in view["options"] if row["site"] in destinations}
    assert set(options) == set(destinations)
    return dict(action="approve", review=view["review"], confirmed=True, targets=options)


def handover(store):
    assert readiness.takeover(store, "desk", True)["held"]
    assert not readiness.takeover(store, "desk", False)["held"]


def no_effects(store):
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands WHERE kind IN ('message_review','site_publish')").fetchone()
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind IN ('publish','reply')").fetchone()


def test_confirming_a_pre_takeover_reply_after_handback_needs_a_fresh_review(tmp_path, monkeypatch):
    store, original = reply.prepare(tmp_path, monkeypatch)
    handover(store)
    with pytest.raises(HTTPException) as blocked:
        reply.send(original)
    assert blocked.value.status_code == 409
    no_effects(store)
    current = detail("douyin")
    assert current["site_reply"]["text"] == original["site_reply"]["text"]
    assert current["site_reply"]["review"] != original["site_reply"]["review"]
    assert current["site_reply"]["can_send"]
    reply.send(current)
    cmd = reply.claim(store)
    assert reply.permit(store, cmd)["permit"]["operation"] == "reply"
    with pytest.raises(ValueError):
        reply.permit(store, cmd)


def test_released_browser_rejects_the_old_multi_destination_confirmation_atomically(topic):
    before = offer(topic, "weibo", "douyin")
    handover(topic)
    with pytest.raises(ValueError):
        sites.change(topic, POST, before)
    assert not topic.objects("site_release")
    no_effects(topic)
    current = offer(topic, "weibo", "douyin")
    assert current["targets"] != before["targets"]
    assert len(sites.change(topic, POST, current)["releases"]) == 2


def test_editor_ready_proof_and_probe_selection_both_expire_on_takeover(topic):
    from tests.plugins.test_operations_site_lifecycle import editor_claim, inspect_request

    request = inspect_request(topic)
    sites.change(topic, POST, request)
    for _ in range(2):
        cmd = editor_claim(topic)
        topic.acknowledge(cmd["id"], "web", {"state": "confirmed", "editor": "ready"})
    assert [entry["state"] for entry in sites.catalog(topic, POST)["inspections"]] == ["ready", "ready"]
    handover(topic)
    assert not sites.catalog(topic, POST)["inspections"]
    with pytest.raises(ValueError, match="接管"):
        sites.change(topic, POST, request)
    assert not editor_claim(topic)
    sites.change(topic, POST, inspect_request(topic))
    assert editor_claim(topic)["intent"] == "site.editor.inspect"
    no_effects(topic)


def test_scheduled_distribution_is_not_reapproved_or_cancelled_when_browser_returns(topic):
    later = datetime.now(UTC) + timedelta(minutes=10)
    saved, = distribution.schedule(topic, "douyin", at=later.isoformat())["releases"]
    handover(topic)
    current = Store()
    assert sites.due(current, later + timedelta(seconds=2))
    command = distribution.claim(current)
    assert command["payload"]["site_release"] == saved["id"]
    assert len(current.objects("site_release")) == 1


def test_switch_back_on_one_site_does_not_grant_a_sibling_from_a_stale_batch(topic):
    previous = offer(topic, "weibo", "douyin")
    observe(topic, "douyin", "other")
    observe(topic, "douyin")
    with pytest.raises(ValueError):
        sites.change(topic, POST, previous)
    no_effects(topic)
    fresh = offer(topic, "weibo", "douyin")
    assert fresh["targets"]["weibo"] == previous["targets"]["weibo"]
    assert fresh["targets"]["douyin"] != previous["targets"]["douyin"]


@pytest.mark.parametrize("timeout", [True, False])
def test_takeover_keeps_the_local_draft_but_no_send_offer_survives_release(tmp_path, monkeypatch, timeout):
    store, original = reply.prepare(tmp_path, monkeypatch)
    readiness.takeover(store, "desk", True)
    during = detail("douyin")
    assert during["site_reply"]["text"] == original["site_reply"]["text"]
    assert not during["site_reply"].get("can_send") and "接管" in during["site_reply"]["send_blocked"]
    if timeout:
        with store.connection() as db:
            db.execute("UPDATE directory.account_holds SET seen=0 WHERE worker='desk'")
    else:
        readiness.takeover(store, "desk", False)
    for stale in (original, during):
        with pytest.raises(HTTPException):
            reply.send(stale)
    no_effects(store)
    assert detail("douyin")["site_reply"]["can_send"]


def test_takeover_expires_editor_readiness_and_prevents_even_deferred_new_approval(topic):
    before = offer(topic, "douyin")
    readiness.takeover(topic, "desk", True)
    blocked = sites.catalog(topic, POST)
    assert not blocked["options"] and "接管" in blocked["problem"]
    with pytest.raises(ValueError, match="接管"):
        sites.change(topic, POST, dict(before, at=(datetime.now(UTC) + timedelta(minutes=20)).isoformat()))
    readiness.takeover(topic, "desk", False)
    no_effects(topic)
    assert not topic.objects("site_release")
    assert offer(topic, "douyin")["targets"] != before["targets"]


def test_same_native_id_in_two_inboxes_never_shares_approval_or_readback(tmp_path, monkeypatch):
    from plugins.operations import runtime, workflow
    from plugins.operations.dashboard import message_api
    from tests.plugins.operations_support import record_agent_requests
    from tests.plugins.test_operations_inbox_drafts import setup_drafting
    from tests.plugins.test_operations_scheduled_inboxes import worker

    store, now, _ = setup_drafting(tmp_path, monkeypatch, {"douyin", "wechat"})
    drafts = record_agent_requests(monkeypatch, lambda _: {"reply": "周末开放。"})
    execute = worker([])

    def receive(owner, kind, payload):
        result = execute(owner, kind, payload)
        if payload["platform"] in {"douyin", "wechat"}:
            result["groups"]["reply"][0].update(native="same", comment="读者留言", tab="")
        return result

    monkeypatch.setattr(workflow, "browser", receive)
    runtime.tick(store, now, scheduled=True)
    assert len(drafts) == 2
    approved = []
    for site in ("douyin", "wechat"):
        row = detail(site)
        message_api.update(row["id"], dict(operation="site_review", revision=row["revision"],
                                           review=row["site_reply"]["review"], text="周六开放。"))
        approved.append(detail(site))
    left, right = approved
    assert left["id"] != right["id"]
    with pytest.raises(HTTPException):
        reply.send(dict(left, id=right["id"], revision=right["revision"]))
    no_effects(store)
    reply.send(left)
    command = reply.claim(store)
    assert command["payload"]["platform"] == "douyin"
    reply.permit(store, command)
    store.acknowledge(command["id"], "web", dict(state="unknown", submitted=True),
                      write_attempt=command["write_attempt"])
    handover(store)
    with pytest.raises(HTTPException):
        reply.send(right)
    assert detail("wechat")["state"] == "manual"
    original = detail("douyin")
    assert original["site_delivery"]["state"] == "unknown"
    message_api.update(left["id"], dict(operation="site_verify", revision=original["revision"]))
    current = Store()
    verify = reply.claim(current)
    assert verify["intent"] == "site.verify" and verify["payload"]["platform"] == "douyin"
    assert not verify.get("write_attempt")
    current.acknowledge(verify["id"], "web", reply.proof())
    assert detail("douyin")["state"] == "handled" and detail("wechat")["state"] == "manual"
    with current.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1
