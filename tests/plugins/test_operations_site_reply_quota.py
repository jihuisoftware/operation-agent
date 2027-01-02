"""Custom web replies share the real site's daily budget across account positions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest

from plugins.operations import messages
from tests.plugins import test_operations_inbox_transfer as transfer
from tests.plugins import test_operations_site_reply_holds as holds

sites = transfer.sites


@pytest.fixture(autouse=True)
def separate_shared_limit(sites):
    # A single topic intentionally synchronizes its limits into the directory.
    store = sites[0]
    store.workspace.create("其他门店", business=store.scope["business_id"])


def limit(store, value):
    with store.workspace.connection() as db:
        db.execute("UPDATE preferences SET data=json_set(data,'$.reply',?) WHERE id='limits'", (value,))


def reread(store, row):
    return messages.detail(store, row["id"], account_view=True)


@pytest.mark.parametrize("confirmed", [True, False])
def test_readding_a_site_in_another_position_never_resets_the_account_allowance(sites, monkeypatch, confirmed):
    store, first, _ = sites
    limit(store, 1)
    transfer.source_reply(sites, monkeypatch, confirmed)
    current, row = holds.replace(store, first, monkeypatch, move=True, native="other")
    with pytest.raises(ValueError, match="共享额度"):
        transfer.approve(current, row)
    assert holds.counts(current) == (1, 1, 1)
    offer = row["site_reply"]
    assert not offer.get("can_send") and "approval_receipt" not in offer
    assert offer["shared_reply_quota"]["used"] == offer["shared_reply_quota"]["limit"] == 1
    limit(current, 2)
    fresh = reread(current, row)
    assert fresh["site_reply"]["can_send"] and transfer.approve(current, fresh)["ok"]
    holds.grant(current, transfer.claim(current))
    assert holds.counts(current) == (2, 2, 2)


def test_limit_reduction_after_claim_rechecks_all_positions_before_permit(sites, monkeypatch):
    store, first, _ = sites
    limit(store, 2)
    transfer.source_reply(sites, monkeypatch, False)
    current, row = holds.replace(store, first, monkeypatch, move=True, native="other")
    transfer.approve(current, row)
    cmd = transfer.claim(current)
    limit(current, 1)
    with pytest.raises(ValueError, match="共享额度"):
        holds.grant(current, cmd)
    assert holds.counts(current) == (2, 2, 1)


def test_concurrent_reviews_can_only_reserve_the_last_remaining_reply_once(sites, monkeypatch):
    store, first, _ = sites
    limit(store, 2)
    transfer.source_reply(sites, monkeypatch, True)
    current, one = holds.replace(store, first, monkeypatch, move=True, native="second")
    site, = current.policy()[1]["scheduled_inboxes"]
    two = transfer.review(current, site, monkeypatch, "third", slot="poll:12:00")
    barrier = Barrier(2)

    def approve(row):
        owner = current.workspace.store(current.scope["business_id"], current.scope["id"])
        barrier.wait(timeout=10)
        try:
            return transfer.approve(owner, row)["ok"]
        except ValueError as error:
            assert "共享额度" in str(error)
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(approve, (one, two))) == [False, True]
    assert holds.counts(current) == (2, 2, 1)
    holds.grant(current, transfer.claim(current))
    assert holds.counts(current) == (2, 2, 2)


def test_unclaimed_approval_spends_the_reserved_day_only(sites, monkeypatch):
    store, first, _ = sites
    limit(store, 1)
    store.execution_now = datetime(2027, 1, 2, 15, 59, tzinfo=UTC)
    transfer.enable(store, first)
    original = transfer.review(store, first, monkeypatch)
    transfer.approve(store, original)
    current, row = holds.replace(store, first, monkeypatch, move=True, native="other")
    current.execution_now = store.execution_now
    with pytest.raises(ValueError, match="共享额度"):
        transfer.approve(current, row)
    assert holds.counts(current) == (1, 1, 0)
    current.execution_now += timedelta(minutes=2)
    new = reread(current, row)
    assert new["site_reply"]["shared_reply_quota"] == dict(day="2027-01-03", used=0, limit=1)
    assert transfer.approve(current, new)["ok"]
    assert holds.counts(current) == (2, 2, 0)


@pytest.mark.parametrize("move,account,url,allowed", [
    (False, "member-2", "https://tea.invalid/", False),
    (True, "member-2", "https://tea.invalid/", True),
    (True, "member-1", "https://different.invalid/", True),
    (True, "member-1", "https://tea.invalid:8080/", True),
])
def test_a_new_actor_keeps_the_slot_limit_but_does_not_inherit_another_actors_quota(
        sites, monkeypatch, move, account, url, allowed):
    store, first, _ = sites
    limit(store, 1)
    transfer.source_reply(sites, monkeypatch, True)
    current, row = holds.replace(store, first, monkeypatch, move=move, account=account, url=url)
    if allowed:
        assert transfer.approve(current, row)["ok"]
        holds.grant(current, transfer.claim(current))
        assert holds.counts(current) == (2, 2, 2)
    else:
        with pytest.raises(ValueError, match="共享额度"):
            transfer.approve(current, row)
        assert holds.counts(current) == (1, 1, 1)
