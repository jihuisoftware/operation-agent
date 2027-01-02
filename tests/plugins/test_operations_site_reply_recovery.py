"""Read back a permitted, unresolved reply after re-registering the original HTTPS site."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from plugins.operations import message_review, messages, portable, readiness, site_delivery, site_reply
from tests.plugins import test_operations_inbox_transfer as transfer
from tests.plugins import test_operations_site_reply_holds as holds

sites = transfer.sites


def original(sites, monkeypatch, *, confirmed=False):
    delivery = transfer.source_reply(sites, monkeypatch, confirmed)
    store, site, _ = sites
    entry, = messages.listing(store, account_view=True, platform=site)["items"]
    return entry["id"], delivery["transfer_reference"]


def replacement(sites, monkeypatch, *, move=False, url="https://tea.invalid:443/inbox"):
    store, first, _ = sites
    return holds.replace(store, first, monkeypatch, move=move, url=url)


def recover(store, row):
    offer = row["site_reply"]
    return site_reply.handle(store, row["id"], dict(operation="site_recover", revision=row["revision"],
        review=offer["review"], proof=offer["previous_reply"]["proof"]))


def read(store, row):
    return messages.detail(store, row["id"], account_view=True)


def proof(text="周六正常营业。"):
    return dict(state="confirmed", verified={"reply": "核对成功"},
                evidence=dict(native="native-88", author="member-1", reply_id="reply-9", text=text))


def check_only(store):
    cmd = transfer.claim(store)
    assert cmd["intent"] == "site.verify" and not cmd.get("write_attempt")
    assert cmd["payload"]["verify_only"] and cmd["payload"]["proposal"]["reply"] == "周六正常营业。"
    with pytest.raises(messages.Conflict, match="只能读取"):
        message_review.check_execution(store, cmd["id"], "desk", True, step="reply")
    assert message_review.check_execution(store, cmd["id"], "desk")["ok"]
    return cmd


@pytest.mark.parametrize("move", [False, True])
def test_only_the_original_approved_text_can_settle_both_records_and_the_backup(sites, monkeypatch, move):
    old, reference = original(sites, monkeypatch)
    store, row = replacement(sites, monkeypatch, move=move)
    offer = row["site_reply"]
    assert offer["previous_reply"]["reference"] == reference
    assert not offer.get("can_send")
    site_reply.handle(store, row["id"], dict(operation="site_review", revision=row["revision"],
        review=offer["review"], text="这次只是编辑新草稿。"))
    with pytest.raises(messages.Conflict):
        recover(store, row)
    latest = read(store, row)
    assert recover(store, latest)["ok"]
    check = check_only(store)
    assert check["payload"]["platform"] == row["platform"]
    store.acknowledge(check["id"], "desk", proof("这次只是编辑新草稿。"))
    pending = read(store, row)
    assert pending["site_delivery"]["state"] == "unknown"
    assert portable.local_copy(store)["pending"] == 1
    site_delivery.recheck(store, row["id"], dict(operation="site_verify", revision=pending["revision"]))
    retry = check_only(store)
    store.acknowledge(retry["id"], "desk", proof())
    assert read(store, row)["site_delivery"]["state"] == "confirmed"
    with store.connection() as db:
        results = db.execute("SELECT status,reply FROM directory.inbound_messages WHERE id IN (?,?)",
                             (old, row["id"])).fetchall()
        assert [tuple(item) for item in results] == [("handled", "周六正常营业。")] * 2
    assert portable.local_copy(store)["pending"] == 0
    assert holds.counts(store) == (3, 1, 1)


def test_two_open_windows_queue_one_read_and_takeover_discards_its_result(sites, monkeypatch):
    original(sites, monkeypatch)
    store, row = replacement(sites, monkeypatch)
    barrier = Barrier(2)

    def launch(_):
        barrier.wait(timeout=10)
        try:
            return recover(store, row)["ok"]
        except messages.Conflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(launch, range(2))) == [False, True]
    check = check_only(store)
    readiness.takeover(store, "desk", True)
    store.acknowledge(check["id"], "desk", proof())
    assert read(store, row)["site_delivery"]["state"] == "unknown"
    assert holds.counts(store) == (2, 1, 1)
    assert portable.local_copy(store)["pending"] == 1


@pytest.mark.parametrize("confirmed,url", [(True, "https://tea.invalid/"), (False, "https://www.tea.invalid/")])
def test_a_confirmed_result_or_different_origin_never_offers_the_old_reply(sites, monkeypatch, confirmed, url):
    original(sites, monkeypatch, confirmed=confirmed)
    store, row = replacement(sites, monkeypatch, url=url)
    assert "previous_reply" not in row["site_reply"]
    assert not row["site_reply"].get("can_send")
    assert holds.counts(store) == (1, 1, 1)


def test_a_changed_original_comment_invalidates_the_recovery_before_receipt(sites, monkeypatch):
    old, _ = original(sites, monkeypatch)
    store, row = replacement(sites, monkeypatch)
    assert recover(store, row)["ok"]
    check = check_only(store)
    with store.connection() as db:
        db.execute("""UPDATE directory.inbound_messages SET item=json_set(item,'$.reply_target.comment',?),
                      revision=revision+1 WHERE id=?""", ("原评论已经改变", old))
    store.acknowledge(check["id"], "desk", proof())
    assert read(store, row)["site_delivery"]["state"] == "unknown"
    assert holds.counts(store) == (2, 1, 1)
    assert portable.local_copy(store)["pending"] == 1


@pytest.mark.parametrize("claimed", [False, True])
def test_switching_to_a_peer_topic_and_back_expires_only_the_read(sites, monkeypatch, claimed):
    from plugins.operations.dashboard.workspace_api import selection

    original(sites, monkeypatch)
    store, row = replacement(sites, monkeypatch)
    sibling = store.workspace.create("另一个主题", business=store.scope["business_id"])
    assert recover(store, row)["ok"]
    check = check_only(store) if claimed else None
    selection(sibling)
    peer = store.workspace.store(sibling["business_id"], sibling["topic_id"])
    visible = read(peer, row)
    assert visible["read_only"] and not visible.get("site_reply") and not visible.get("site_delivery")
    selection(dict(business_id=store.scope["business_id"], topic_id=store.scope["id"]))
    if claimed:
        store.acknowledge(check["id"], "desk", proof())
    else:
        assert transfer.claim(store) is None
    pending = read(store, row)
    assert pending["site_delivery"]["state"] == "unknown" and pending["site_delivery"]["check_expired"]
    site_delivery.recheck(store, row["id"], dict(operation="site_verify", revision=pending["revision"]))
    fresh = check_only(store)
    store.acknowledge(fresh["id"], "desk", proof())
    assert read(store, row)["site_delivery"]["state"] == "confirmed"
    assert holds.counts(store) == (3, 1, 1)


def test_a_different_account_never_receives_the_old_reference_or_a_check(sites, monkeypatch):
    original(sites, monkeypatch)
    store, row = holds.replace(sites[0], sites[1], monkeypatch, url="https://tea.invalid/", account="other")
    offer = row["site_reply"]
    assert "previous_reply" not in offer
    with pytest.raises(messages.Conflict):
        site_reply.handle(store, row["id"], dict(operation="site_recover", revision=row["revision"],
                          review=offer["review"], proof="bad"))
    assert holds.counts(store) == (1, 1, 1)
    assert transfer.claim(store) is None
