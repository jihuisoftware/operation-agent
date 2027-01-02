"""Scheduled public reads require the current author on each independent custom site."""
import json

import pytest

from plugins.operations import blueprints, login_status, manual_platforms, messages, scheduled_inboxes, workflow
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


def observe(store, site, state="logged_in", account="member-1"):
    login_status.observe(store, dict(platform=site, worker="desk", state=state,
                                     account_id=account if state == "logged_in" else ""))


@pytest.fixture
def sites(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    directory = Workspaces()
    store = directory.store()
    selected = []
    for name in ("tea", "shop"):
        pages = manual_platforms.change(directory, dict(action="add_platform", name=name,
            business_id=store.scope["business_id"], account_id=store.scope["account"],
            url=f"https://{name}.invalid/"))["manual_platforms"]
        selected.append(next(item["id"] for item in pages if item["name"] == name))
    save_pull_platforms({"platforms": selected})
    store.claim("desk", busy=True)
    for site in selected:
        observe(store, site)
    version, policy = store.policy()
    policy.update(enabled=True, topic="门店", goal="读者反馈",
                  receive=dict(reply=True, dm=False, follow=False), receive_reactions=False)
    policy["modules"]["dm"] = True
    with store.connection() as db:
        policy["scheduled_inboxes"] = {r["site"]: r["binding"] for r in scheduled_inboxes.options(store, db)}
    assert set(policy["scheduled_inboxes"]) == set(selected)
    store.configure(policy, version)
    return store, *selected


def scheduled(store, monkeypatch, transition=None):
    calls = []

    def read(owner, kind, payload):
        assert kind == "account" and payload["readonly_inventory"] == "site_notifications"
        site = payload["platform"]
        calls.append(site)
        with owner.connection() as db:
            scheduled_inboxes.verify(owner, db, payload)
        if transition:
            transition(owner, site)
        return dict(notification_platform=site, platform_identity="member-1",
                    groups={"reply": [dict(id="one", text="周末开门吗")]})

    monkeypatch.setattr(workflow, "browser", read)
    version, policy = store.policy()
    assert store.lease("scheduled")
    try:
        details, attention = scheduled_inboxes.receive(store, policy, local_day(policy), version, ["reply"])
    finally:
        store.release("scheduled")
    return calls, details, attention


def no_writes(store):
    with store.connection() as db:
        assert not db.execute("""SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits
            UNION ALL SELECT 1 FROM directory.charges UNION ALL SELECT 1 FROM commands""").fetchone()


def test_inconclusive_observation_pauses_one_site_without_revoking_consent(sites, monkeypatch):
    store, first, second = sites
    original = store.policy()
    observe(store, first, "unknown")
    calls, details, attention = scheduled(store, monkeypatch)
    assert attention and calls == [second] and "身份" in " ".join(details)
    assert not messages.listing(store, account_view=True, platform=first)["total"]
    assert messages.listing(store, account_view=True, platform=second)["total"] == 1
    view = blueprints.catalog(store)
    assert view["inbox_issues"][first] == {"name": "tea", "reason": "unknown"}
    assert [r["site"] for r in view["inbox_options"]] == [second]
    assert store.policy() == original
    observe(store, first)
    calls, _, attention = scheduled(store, monkeypatch)
    assert not attention and set(calls) == {first, second}
    assert messages.listing(store, account_view=True, platform=first)["total"] == 1
    assert messages.listing(store, account_view=True, platform=second)["total"] == 1
    assert not blueprints.catalog(store)["inbox_issues"]
    no_writes(store)


@pytest.mark.parametrize("state,reason", [("unknown", "unknown"), ("verification", "verification"),
                                          ("logged_out", "logged_out"), ("logged_in", "unstable")])
def test_no_unconfirmed_account_can_be_enrolled_or_enabled_for_drafting(sites, state, reason):
    store, first, second = sites
    observe(store, first, state, "web-" + "a"*24)
    view = blueprints.catalog(store)
    assert first not in {r["site"] for r in view["inbox_options"]}
    assert view["inbox_issues"][first] == {"name": "tea", "reason": reason}
    assert "web-" not in str(view["inbox_issues"])
    version, policy = store.policy()
    with pytest.raises(ValueError):
        store.configure(dict(policy, inbox_drafts=[first]), version)
    with store.connection() as db, pytest.raises(ValueError):
        scheduled_inboxes.binding(store, db, first)
    store.configure(dict(policy, scheduled_inboxes={second: policy["scheduled_inboxes"][second]}), version)
    assert first not in store.policy()[1]["scheduled_inboxes"]
    with pytest.raises(ValueError):
        store.configure(policy, store.policy()[0])
    no_writes(store)


def test_identity_loss_and_return_during_read_discards_the_old_result(sites, monkeypatch):
    store, first, second = sites

    def switch(owner, site):
        if site == first:
            observe(owner, first, "unknown")
            observe(owner, first)

    calls, _, attention = scheduled(store, monkeypatch, switch)
    assert attention and set(calls) == {first, second}
    assert not messages.listing(store, account_view=True, platform=first)["total"]
    assert messages.listing(store, account_view=True, platform=second)["total"] == 1
    no_writes(store)


def test_conflicting_current_and_saved_evidence_cannot_admit_the_old_account(sites, monkeypatch):
    store, first, second = sites
    with store.connection() as db:
        db.execute("""UPDATE directory.account_logins SET record=json_set(record,'$.account_id','different')
                      WHERE account_id=? AND platform=?""", (store.scope["account"], first))
    calls, _, attention = scheduled(store, monkeypatch)
    assert calls == [second] and attention
    view = blueprints.catalog(store)
    assert view["inbox_issues"][first]["reason"] == "unknown"
    assert "different" not in json.dumps(view["inbox_issues"])
    no_writes(store)


def test_a_pending_read_cannot_be_claimed_after_identity_loss(sites):
    store, first, _ = sites
    assert store.lease("pending")
    try:
        payload = scheduled_inboxes._request(store, first, store.policy()[0], ["reply"])
        key = store.enqueue("account", payload)
        observe(store, first, "unknown")
        assert not store.claim("desk", web_protocol=1)
        assert store.command(key)["result"]["error_code"] == "INBOX_CHANGED"
        observe(store, first)
        assert not store.claim("desk", web_protocol=1)
    finally:
        store.release("pending")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_unconfirmed_site_never_sends_comments_to_the_drafting_agent(sites, monkeypatch):
    from plugins.operations import platform_checks, site_reply_agent

    store, first, second = sites
    version, policy = store.policy()
    store.configure(dict(policy, inbox_drafts=[first]), version)
    observe(store, first, "unknown")

    def forbid_agent(*args, **kwargs):
        pytest.fail("An unconfirmed account cannot create a drafting request")

    monkeypatch.setattr(site_reply_agent, "execute", forbid_agent)
    calls, _, attention = scheduled(store, monkeypatch)
    assert attention and calls == [second]
    result = platform_checks.report(store)
    item, = [row for row in result["platforms"] if row["site"] == first]
    assert item["inbox"] == "changed" and item["inbox_issue"] == "unknown"
    assert item["drafts"] and not item["verified_account"] and not item["receipts"]
    assert store.policy()[1]["inbox_drafts"] == [first]
    no_writes(store)


def test_only_selected_sites_report_identity_issues_and_manual_recheck_stays_available(sites):
    from plugins.operations import site_notifications

    store, first, second = sites
    observe(store, first, "unknown")
    with store.connection() as db:
        assert site_notifications.binding(store, db, first)["identity"] == "member-1"
    save_pull_platforms({"platforms": [second]})
    view = blueprints.catalog(store)
    assert first not in view["inbox_issues"] and first not in {r["site"] for r in view["inbox_options"]}
    assert first in view["policy"]["scheduled_inboxes"]
    no_writes(store)


def test_independent_worker_check_fences_an_inflight_window_after_the_author_returns(sites):
    from plugins.operations import site_notifications

    store, first, _ = sites
    assert store.lease("check")
    try:
        payload = scheduled_inboxes._request(store, first, store.policy()[0], ["reply"])
        key = store.enqueue("account", payload)
        claimed = store.claim("desk", web_protocol=1)
        assert claimed["intent"] == "notifications.read" and claimed["id"] == key
        check = dict(worker="desk", id=key, platform=first, identity="member-1")
        assert site_notifications.check(store, check)["ok"]
        observe(store, first, "unknown")
        with pytest.raises(ValueError):
            site_notifications.check(store, check)
        observe(store, first)
        with pytest.raises(ValueError):
            site_notifications.check(store, check)
    finally:
        store.release("check")
    assert messages.listing(store, account_view=True, platform=first)["total"] == 0
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_a_different_author_cannot_inherit_a_standing_schedule(sites, monkeypatch):
    store, first, second = sites
    before = store.policy()
    observe(store, first, account="different")
    calls, _, attention = scheduled(store, monkeypatch)
    assert attention and calls == [second]
    view = blueprints.catalog(store)
    alternative, = [item for item in view["inbox_options"] if item["site"] == first]
    assert alternative["binding"] != before[1]["scheduled_inboxes"][first]
    assert store.policy() == before
    observe(store, first)
    assert not scheduled(store, monkeypatch)[2]
    assert store.policy() == before
    no_writes(store)
