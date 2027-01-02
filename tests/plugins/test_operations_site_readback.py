"""A read-only site receipt cannot outlive its original comment or account scope."""
import pytest
from fastapi import HTTPException

from plugins.operations import message_review, messages, readiness, site_publications
from plugins.operations.dashboard import message_api
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins import test_operations_site_delivery as delivery
from tests.plugins import test_operations_site_publications as distribution
from tests.plugins.test_operations_inbox_drafts import detail
from tests.plugins.test_operations_scheduled_inboxes import observe

topic = distribution.topic
POST = distribution.POST


def readback(store, row):
    message_api.update(row["id"], dict(operation="site_verify", revision=row["revision"]))
    check = delivery.claim(store)
    assert check["intent"] == "site.verify" and not check.get("write_attempt")
    assert message_review.check_execution(store, check["id"], "web")["ok"]
    return check


@pytest.fixture
def checking(tmp_path, monkeypatch):
    store, original = delivery.prepare(tmp_path, monkeypatch)
    delivery.send(original)
    command = delivery.claim(store)
    delivery.permit(store, command)
    store.acknowledge(command["id"], "web", dict(state="unknown", submitted=True),
                      write_attempt=command["write_attempt"])
    pending = detail("douyin")
    assert pending["site_delivery"]["state"] == "unknown"
    return store, original, readback(store, pending)


def desktop_receipt():
    return dict(delivery.proof(), verified={"reply": "已核实本人回复编号与正文"})


@pytest.mark.parametrize("site", ["weibo", "douyin"])
def test_only_a_complete_visible_public_comment_is_a_delivery_target(site):
    from plugins.operations import site_notifications, weibo_notifications

    def normalize(prefix, comment):
        item = dict(id="same", native="same", comment=comment, text=prefix + comment)
        if site == "weibo":
            item.update(id='["评论","same"]', tab="评论")
        page = dict(notification_platform=site, platform_identity="123", groups={"reply": [item]})
        if site == "weibo":
            _, groups = weibo_notifications.normalize(page, ["reply"])
        else:
            _, groups = site_notifications.normalize(page, site, ["reply"], "公开站点")
        return groups["reply"][0]

    assert normalize("读者留言：", "周六开放吗")["reply_target"]["native"] == "same"
    assert "reply_target" not in normalize("标" * 1999, "看不到的完整评论")
    assert "reply_target" not in normalize("读者留言：", "123456")
    assert "reply_target" not in normalize("私信通知：", "周六开放吗")


def one_write(store):
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1
        assert db.execute("""SELECT count(*) FROM commands WHERE kind='message_review'
                           AND json_extract(payload,'$.verify_only')=0""").fetchone()[0] == 1


@pytest.mark.parametrize("change", ["account", "handover", "selection"])
def test_readback_losing_its_scope_needs_fresh_verification_even_after_restoration(checking, change):
    store, original, check = checking
    if change == "account":
        observe(store, "douyin", "other")
        observe(store, "douyin")
    elif change == "handover":
        readiness.takeover(store, "desk", True)
        readiness.takeover(store, "desk", False)
    else:
        save_pull_platforms({"platforms": []})
        save_pull_platforms({"platforms": ["douyin"]})
    receipt = desktop_receipt()
    store.acknowledge(check["id"], "web", receipt)
    pending = detail("douyin")
    assert not pending["reply"] and pending["site_delivery"]["state"] == "unknown"
    assert pending["site_delivery"]["check_expired"]
    rejected = store.command(check["id"])["result"]
    assert rejected["state"] == "unknown" and not rejected.get("submitted")
    assert "evidence" not in rejected and "verified" not in rejected
    with pytest.raises(HTTPException):
        delivery.send(original)
    fresh = readback(store, pending)
    store.acknowledge(check["id"], "web", receipt)
    assert detail("douyin")["site_delivery"]["state"] == "checking"
    store.acknowledge(fresh["id"], "web", desktop_receipt())
    assert detail("douyin")["site_delivery"]["state"] == "confirmed"
    one_write(store)


def test_comment_change_during_check_preserves_uncertainty_and_blocks_retargeting(checking):
    store, original, check = checking
    items = [dict(id=original["target"], text="另一条留言", comment="另一条留言")]
    messages.read_items(store, "reply", "123", items, auto=False, day="2027-01-02",
                        platform="douyin", site_version=store.policy()[0])
    store.acknowledge(check["id"], "web", desktop_receipt())
    row = detail("douyin")
    assert not row["reply"] and row["site_delivery"]["state"] == "unknown"
    assert row["site_delivery"]["target_changed"] and not row.get("site_reply")
    with pytest.raises(HTTPException):
        message_api.update(row["id"], dict(operation="site_verify", revision=row["revision"]))
    assert not delivery.claim(store)
    one_write(store)


def test_sensitive_legacy_notification_cannot_start_a_second_check(checking):
    store, original, check = checking
    store.acknowledge(check["id"], "web", {"state": "unknown"})
    # Older intake retained the public target even inside a sensitive notification.
    item = dict(id=original["target"], text="私信通知：读者留言",
                reply_target=dict(native="same", comment="读者留言", tab=""))
    messages.read_items(store, "reply", "123", [item], auto=False, day="2027-01-02",
                        platform="douyin", site_version=store.policy()[0])
    row = detail("douyin")
    with pytest.raises(HTTPException):
        message_api.update(row["id"], dict(operation="site_verify", revision=row["revision"]))
    assert row["site_delivery"]["target_changed"] and not delivery.claim(store)
    one_write(store)


def test_an_exact_replayed_desktop_receipt_does_not_reopen_or_overwrite_the_result(checking):
    store, _, check = checking
    store.acknowledge(check["id"], "web", desktop_receipt())
    completed = detail("douyin")
    assert completed["site_delivery"]["state"] == "confirmed"
    store.acknowledge(check["id"], "web", desktop_receipt())
    altered = desktop_receipt()
    altered["evidence"]["reply_id"] = "different"
    with pytest.raises(ValueError):
        store.acknowledge(check["id"], "web", altered)
    assert detail("douyin")["revision"] == completed["revision"]
    one_write(store)


def test_already_permitted_reply_keeps_its_original_receipt_during_a_login_change(tmp_path, monkeypatch):
    store, original = delivery.prepare(tmp_path, monkeypatch, site="wechat")
    delivery.send(original)
    command = delivery.claim(store)
    delivery.permit(store, command)
    observe(store, "wechat", "other")
    observe(store, "wechat")
    store.acknowledge(command["id"], "web", desktop_receipt(), write_attempt=command["write_attempt"])
    completed = detail("wechat")
    assert completed["site_delivery"]["state"] == "confirmed"
    assert completed["reply"] == original["site_reply"]["text"]
    assert not delivery.claim(store)
    one_write(store)


def test_publication_readback_replay_cannot_add_another_sample_or_alter_the_proof(topic):
    distribution.schedule(topic, "douyin")
    cmd = distribution.claim(topic)
    distribution.prepare(topic, cmd)
    distribution.permit(topic, cmd)
    topic.acknowledge(cmd["id"], "web", dict(state="unknown", submitted=True), write_attempt=cmd["write_attempt"])
    row, = site_publications.catalog(topic, POST)["releases"]
    site_publications.change(topic, POST, dict(action="check", release=row["id"], revision=row["revision"]))
    check = distribution.claim(topic)
    assert check["intent"] == "site.publication.verify"
    topic.acknowledge(check["id"], "web", distribution.report(check))
    completed, = site_publications.catalog(topic, POST)["releases"]
    assert completed["state"] == "published"
    topic.acknowledge(check["id"], "web", distribution.report(check))
    changed = distribution.report(check)
    changed["post"]["counts"]["views"] += 1
    with pytest.raises(ValueError):
        topic.acknowledge(check["id"], "web", changed)
    assert site_publications.catalog(topic, POST)["releases"] == [completed]


def test_editor_readback_cannot_turn_an_expired_check_into_readiness_by_retrying(topic):
    from tests.plugins.test_operations_site_lifecycle import editor_claim, inspect_request

    site_publications.change(topic, POST, inspect_request(topic))
    cmd = editor_claim(topic)
    assert cmd["intent"] == "site.editor.inspect"
    observe(topic, cmd["payload"]["platform"], "other")
    observe(topic, cmd["payload"]["platform"])
    result = {"state": "confirmed", "editor": "ready"}
    topic.acknowledge(cmd["id"], "web", result)
    assert topic.command(cmd["id"])["result"]["editor"] == "expired"
    topic.acknowledge(cmd["id"], "web", result)
    with pytest.raises(ValueError):
        topic.acknowledge(cmd["id"], "wrong-worker", result)
    assert topic.command(cmd["id"])["result"]["editor"] == "expired"
