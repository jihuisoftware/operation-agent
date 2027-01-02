"""Portable custom-site replies retain duplicate guards without replaying inbox state."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from plugins.operations import (
    manual_platforms, message_review, messages, portable, portable_effects, site_delivery, site_reply, workspace_broker,
)
from plugins.operations.execution.principals import ReservedEffect
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_inbox_rotation as rotation

sites = rotation.sites


def enable(store, site):
    version, policy = store.policy()
    policy["allowed"]["reply"] = True
    policy["modules"]["dm"] = True
    policy["receive"]["reply"] = True
    store.configure(dict(policy, enabled=True, paused=False), version)
    rotation.grant(store, [site])


def review(store, site, monkeypatch, native="native-88", *, slot="poll:10:00"):
    from plugins.operations import site_reply_agent, workflow
    from tests.plugins.test_operations_inbox_attempts import running, intake

    def read(owner, kind, request):
        assert kind == "account" and request["platform"] == site
        item = dict(id=native, native=native, text="周六是否营业", comment="周六是否营业")
        return dict(notification_platform=site, platform_identity=request["expected_identity"],
                    groups={"reply": [item]})

    monkeypatch.setattr(workflow, "browser", read)
    monkeypatch.setattr(site_reply_agent, "_proposal", lambda *_: ("suggested", "请查看营业安排。"))
    prior = {row["id"] for row in messages.listing(store, account_view=True, platform=site)["items"]}
    with running(store, slot):
        intake(store)
    entry, = (row for row in messages.listing(store, account_view=True, platform=site)["items"]
              if row["id"] not in prior)
    row = messages.detail(store, entry["id"], account_view=True)
    site_reply.handle(store, row["id"], dict(operation="site_review", revision=row["revision"],
                                             review=row["site_reply"]["review"], text="周六正常营业。"))
    return messages.detail(store, entry["id"], account_view=True)


def approve(store, row):
    return site_reply.handle(store, row["id"], dict(operation="site_send", revision=row["revision"],
                                                    review=row["site_reply"]["review"], confirmed=True))


def claim(store):
    return workspace_broker.poll(store.workspace, store.scope["account"], "desk", False,
        read_protocol=2, write_protocol=1, site_reply_protocol=1, web_protocol=1)["command"]


def source_reply(sites, monkeypatch, confirmed, *, readback=False):
    store, site, _ = sites
    enable(store, site)
    row = review(store, site, monkeypatch)
    assert row["site_reply"]["can_send"]
    approve(store, row)
    cmd = claim(store)
    assert cmd["intent"] == "site.reply"
    permit = message_review.check_execution(store, cmd["id"], "desk", True,
                                            write_attempt=cmd["write_attempt"], step="reply")
    assert permit["permit"]["operation"] == "reply"
    proof = dict(state="confirmed", verified={"reply": "原评论已确认"},
                 evidence=dict(native="native-88", author="member-1", reply_id="response-1", text="周六正常营业。"))
    store.acknowledge(cmd["id"], "desk", proof if confirmed else {"state": "unknown"},
                      write_attempt=cmd["write_attempt"])
    delivery = messages.detail(store, row["id"], account_view=True)["site_delivery"]
    assert delivery["state"] == ("confirmed" if confirmed else "unknown")
    if readback:
        pending = messages.detail(store, row["id"], account_view=True)
        site_delivery.recheck(store, row["id"], dict(operation="site_verify", revision=pending["revision"]))
        check = claim(store)
        assert check["intent"] == "site.verify" and not check.get("write_attempt")
        store.acknowledge(check["id"], "desk", proof)
        current = messages.detail(store, row["id"], account_view=True)["site_delivery"]
        assert current["state"] == "confirmed" and current["transfer_reference"] == delivery["transfer_reference"]
    return delivery


def source_backup(sites, monkeypatch, confirmed, *, readback=False):
    store, site, _ = sites
    delivery = source_reply(sites, monkeypatch, confirmed, readback=readback)
    result = portable.local_copy(store)
    assert result["pending"] == int(not (confirmed or readback))
    path = Path(result["location"])
    with ZipFile(path) as archive:
        raw = archive.read("manifest.json").decode()
        topic = next(item for item in json.loads(raw)["topics"] if item["id"] == store.scope["id"])
        effect, = topic["effects"]
        assert effect["reference"] == delivery["transfer_reference"]
        for private in (site, "member-1", "native-88", "tea.invalid", "周六是否营业", "周六正常营业。"):
            assert private not in raw
    return path


def restored(home, monkeypatch, scope, path):
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    (home / "config.yaml").write_text("{}", encoding="utf-8")
    business, topic = scope["business_id"], scope["id"]
    assert portable.restore(Workspaces(), path)["paused"]
    directory = Workspaces()
    store = directory.store(business, topic)
    policy = store.policy()[1]
    assert store.scope["paused"] and not policy["enabled"] and policy["paused"]
    assert not any(policy["allowed"].values()) and not policy["inbox_drafts"] and not policy["scheduled_inboxes"]
    assert not store.objects("inbox_rotation") and not store.objects("site_reply_draft")
    assert not messages.listing(store, account_view=True)["total"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM runs UNION ALL SELECT 1 FROM inbox_draft_attempts "
                              "UNION ALL SELECT 1 FROM leases").fetchone()
    rotation.identity.no_writes(store)
    directory.update_state("businesses", business, "resume")
    return directory.store(business, topic)


def register(store, url="https://tea.invalid/new", account="member-1"):
    pages = manual_platforms.change(store.workspace, dict(action="add_platform", name="新店名",
        business_id=store.scope["business_id"], account_id=store.scope["account"], url=url))["manual_platforms"]
    site = next(page["id"] for page in pages if page["name"] == "新店名")
    store.claim("desk", busy=True)
    rotation.identity.observe(store, site, account=account)
    enable(store, site)
    return site


@pytest.mark.parametrize("confirmed,readback", [(True, False), (False, False), (False, True)])
def test_readded_site_after_two_transfers_cannot_repeat_a_reply(sites, monkeypatch, tmp_path, confirmed, readback):
    original, first, _ = sites
    path = source_backup(sites, monkeypatch, confirmed, readback=readback)
    applied = confirmed or readback
    copy = restored(tmp_path / "first", monkeypatch, original.scope, path)
    second = portable.local_copy(copy)
    store = restored(tmp_path / "second", monkeypatch, original.scope, second["location"])
    site = register(store)
    assert site != first
    row = review(store, site, monkeypatch)
    ledger = portable_effects.review(store.workspace, dict(action="list", business=store.scope["business_id"],
                                                          epoch=store.scope["run_epoch"]))
    entry, = ledger["items"]
    assert entry["state"] == ("applied" if applied else "pending")
    assert entry["reference"] in row["site_reply"]["send_blocked"]
    assert not row["site_reply"].get("can_send") and "approval_receipt" not in row["site_reply"]
    with pytest.raises(ReservedEffect, match=portable_effects.APPLIED if applied else portable_effects.PENDING):
        approve(store, row)
    rotation.identity.no_writes(store)


@pytest.mark.parametrize("url,account,native", [
    ("https://other.invalid/", "member-1", "native-88"),
    ("https://tea.invalid/", "member-2", "native-88"),
    ("https://tea.invalid/", "member-1", "native-89"),
])
def test_a_different_site_actor_or_comment_still_requires_its_own_approval(
        sites, monkeypatch, tmp_path, url, account, native):
    path = source_backup(sites, monkeypatch, True)
    store = restored(tmp_path / "next", monkeypatch, sites[0].scope, path)
    row = review(store, register(store, url, account), monkeypatch, native)
    assert row["site_reply"]["can_send"]
    rotation.identity.no_writes(store)
    assert approve(store, row)["ok"]
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE state='queued'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_clearing_one_transfer_cannot_reactivate_an_old_approval(sites, monkeypatch, tmp_path):
    path = source_backup(sites, monkeypatch, False)
    store = restored(tmp_path / "next", monkeypatch, sites[0].scope, path)
    row = review(store, register(store, "https://www.tea.invalid:443/"), monkeypatch)
    assert "send_blocked" in row["site_reply"]
    scope = dict(business=store.scope["business_id"], epoch=store.scope["run_epoch"])
    item, = portable_effects.review(store.workspace, dict(scope, action="list"))["items"]
    result = portable_effects.review(store.workspace, dict(scope, action="resolve", outcome="absent", id=item["id"]))
    assert result["items"][0]["state"] == "absent"
    with pytest.raises(messages.Conflict):
        approve(store, row)
    rotation.identity.no_writes(store)
    fresh = messages.detail(store, row["id"], account_view=True)
    assert fresh["site_reply"]["can_send"] and approve(store, fresh)["ok"]


def test_missing_guard_is_rejected_before_install_even_with_recomputed_manifest(sites, monkeypatch, tmp_path):
    path = source_backup(sites, monkeypatch, False)
    with ZipFile(path) as archive:
        data = json.loads(archive.read("manifest.json"))
    data["topics"][0]["effects"].clear()
    raw = json.dumps(data).encode()
    broken = tmp_path / "incomplete.zip"
    with ZipFile(broken, "x") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    directory = Workspaces(tmp_path / "recovery")
    before = directory.catalog()
    with pytest.raises(ValueError, match="自定义网站回复防重"):
        portable.restore(directory, broken)
    assert directory.catalog() == before


def test_backup_of_an_unclaimed_reply_does_not_create_a_guard_or_replay_it(sites, monkeypatch, tmp_path):
    store, site, _ = sites
    enable(store, site)
    row = review(store, site, monkeypatch)
    assert approve(store, row)["ok"]
    path = portable.local_copy(store)["location"]
    with ZipFile(path) as archive:
        topic, = portable.inspect(archive)["topics"]
        assert not topic["effects"] and "site_reply_guard" not in topic
    copy = restored(tmp_path / "fresh", monkeypatch, store.scope, path)
    assert not claim(copy)
    rotation.identity.no_writes(copy)


def test_reopen_after_loss_of_transferred_reply_records_stops_before_running(sites, monkeypatch, tmp_path):
    path = source_backup(sites, monkeypatch, False)
    copy = restored(tmp_path / "fresh", monkeypatch, sites[0].scope, path)
    with copy.workspace.connection() as db:
        db.execute("DELETE FROM transfer_effects WHERE operation='site_reply'")
    with pytest.raises(ValueError, match="自定义网站回复防重"):
        Workspaces()
