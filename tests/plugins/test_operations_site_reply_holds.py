"""A custom-site registration is replaceable. A consumed reply permit is not."""
import sqlite3

import pytest

from plugins.operations import manual_platforms, message_review, messages, workspace_execution
from plugins.operations.execution.principals import ReservedEffect
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_inbox_transfer as transfer

sites = transfer.sites


def replace(store, site, monkeypatch, *, move=False, account="member-1", native="native-88",
            url="https://www.tea.invalid:443/new"):
    business = store.scope["business_id"]
    slot = store.scope["account"]
    if move:
        with store.workspace.connection() as db:
            db.execute("INSERT INTO accounts(id) VALUES ('separate')")
        workspace_execution.link_account(store.workspace, business, "separate", expected=slot)
    else:
        manual_platforms.change(store.workspace, dict(action="remove_platform", id=site, business_id=business,
                                                       account_id=slot))
    current = Workspaces().store(business, store.scope["id"])
    replacement = transfer.register(current, url, account)
    assert site != replacement
    return current, transfer.review(current, replacement, monkeypatch, native, slot="poll:11:00")


def counts(store):
    with store.connection() as db:
        return tuple(db.execute("SELECT (SELECT count(*) FROM commands WHERE kind='message_review'),"
                                "(SELECT count(*) FROM directory.charges WHERE kind='reply'),"
                                "(SELECT count(*) FROM write_permits)").fetchone())


@pytest.mark.parametrize("confirmed,move", [(False, False), (True, False), (False, True), (True, True)])
def test_new_registration_cannot_approve_the_same_reply_again(sites, monkeypatch, confirmed, move):
    store, original, _ = sites
    transfer.source_backup(sites, monkeypatch, confirmed)
    current, row = replace(store, original, monkeypatch, move=move)
    before = counts(current)
    assert before == (1, 1, 1)
    with pytest.raises(ReservedEffect, match="回复核对编号"):
        transfer.approve(current, row)
    assert not row["site_reply"].get("can_send") and "approval_receipt" not in row["site_reply"]
    assert "回复核对编号" in row["site_reply"]["send_blocked"]
    assert counts(current) == before


@pytest.mark.parametrize("account,native", [("member-2", "native-88"), ("member-1", "new-id")])
def test_independent_targets_can_still_get_a_new_permit(sites, monkeypatch, account, native):
    store, original, _ = sites
    transfer.source_backup(sites, monkeypatch, True)
    current, row = replace(store, original, monkeypatch, account=account, native=native)
    assert row["site_reply"]["can_send"] and transfer.approve(current, row)["ok"]
    command = transfer.claim(current)
    grant(current, command)
    assert counts(current) == (2, 2, 2)


def grant(store, command):
    result = message_review.check_execution(store, command["id"], "desk", True,
                                            write_attempt=command["write_attempt"], step="reply")
    assert result["permit"]["operation"] == "reply"


def test_unarmed_attempt_does_not_lock_a_target_forever(sites, monkeypatch):
    store, original, _ = sites
    transfer.enable(store, original)
    row = transfer.review(store, original, monkeypatch)
    transfer.approve(store, row)
    cmd = transfer.claim(store)
    store.acknowledge(cmd["id"], "desk", dict(state="blocked", submitted=False, dispatch_state="not_started"),
                      write_attempt=cmd["write_attempt"])
    assert messages.detail(store, row["id"], account_view=True)["site_reply"]["can_send"]
    current, fresh = replace(store, original, monkeypatch)
    assert fresh["site_reply"]["can_send"] and transfer.approve(current, fresh)["ok"]
    grant(current, transfer.claim(current))
    assert counts(current) == (2, 2, 1)


def test_permit_and_local_guard_commit_together_before_the_browser_returns(sites, monkeypatch):
    store, site, _ = sites
    transfer.enable(store, site)
    row = transfer.review(store, site, monkeypatch)
    transfer.approve(store, row)
    command = transfer.claim(store)
    with store.workspace.connection() as db:
        db.execute("""CREATE TRIGGER hold_fault BEFORE INSERT ON site_reply_holds
                      BEGIN SELECT RAISE(ABORT,'injected storage error'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="injected storage error"):
        grant(store, command)
    assert counts(store) == (1, 1, 0)
    with store.workspace.connection() as db:
        db.execute("DROP TRIGGER hold_fault")
    grant(store, command)
    assert counts(store) == (1, 1, 1)
    current, other = replace(store, site, monkeypatch)
    with pytest.raises(ReservedEffect, match="回复核对编号"):
        transfer.approve(current, other)
    assert counts(current) == (1, 1, 1)
