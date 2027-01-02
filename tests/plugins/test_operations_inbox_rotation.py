"""Fair rotation among newly received comments, using only local custom sites."""
from collections import Counter
import json
import sqlite3

import pytest

from plugins.operations import manual_platforms, messages, platform_checks, scheduled_inboxes, site_reply_agent, workflow
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from plugins.operations.policy import local_day
from tests.plugins import test_operations_scheduled_identity as identity

sites = identity.sites


def grant(store, selected):
    save_pull_platforms({"platforms": selected})
    version, policy = store.policy()
    with store.connection() as db:
        options = scheduled_inboxes.options(store, db)
    grants = {item["site"]: item["binding"] for item in options}
    assert set(grants) == set(selected)
    store.configure(dict(policy, scheduled_inboxes=grants, inbox_drafts=selected), version)
    return list(store.policy()[1]["scheduled_inboxes"])


@pytest.fixture
def four(sites):
    store, first, second = sites
    selected = [first, second]
    for name in ("books", "gallery"):
        pages = manual_platforms.change(store.workspace, dict(action="add_platform", name=name,
            business_id=store.scope["business_id"], account_id=store.scope["account"],
            url=f"https://{name}.invalid/"))["manual_platforms"]
        site = next(item["id"] for item in pages if item["name"] == name)
        identity.observe(store, site)
        selected.append(site)
    return store, grant(store, selected)


def read(store, monkeypatch, batch, *, attempt=None):
    calls = []

    def browser(owner, kind, request):
        assert kind == "account" and request["notification_sources"] == ["reply"]
        platform = request["platform"]
        return dict(notification_platform=platform, platform_identity="member-1",
                    groups={"reply": [dict(id=ident, text=text) for ident, text in batch.get(platform, [])]})

    def propose(owner, review, day, run, fact):
        calls.append((review.request["platform"], review.text))
        if attempt:
            attempt(owner, review)
        return "suggested", "感谢留言。"

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(site_reply_agent, "_proposal", propose)
    version, policy = store.policy()
    assert store.lease("inbox-test")
    try:
        details, attention = scheduled_inboxes.receive(store, policy, local_day(policy), version, ["reply"])
        return calls, details, attention
    finally:
        store.release("inbox-test")


def comments(platforms, round_id, number=1):
    return {site: [(f"notice-{round_id}-{n}", f"第{round_id}轮问题{n}") for n in range(number)]
            for site in platforms}


def test_four_busy_sites_rotate_across_reopens_without_ever_drafting_an_old_comment(four, monkeypatch):
    store, platforms = four
    counts = Counter()
    used = []
    for index in range(4):
        store = store.workspace.store(store.scope["business_id"], store.scope["id"])
        batch = comments(platforms, index)
        calls, details, attention = read(store, monkeypatch, batch)
        assert attention and "留待人工处理 1 条" in details[-1]
        assert len(calls) == len({site for site, _ in calls}) == 3
        assert all(f"第{index}轮" in text for _, text in calls)
        used.append({site for site, _ in calls})
        counts.update(site for site, _ in calls)
        assert not read(store, monkeypatch, batch)[0]
    assert all(used[i] | used[i+1] == set(platforms) for i in range(3))
    assert counts == Counter({site: 3 for site in platforms})
    assert len(store.objects("site_reply_draft")) == 12
    assert messages.listing(store, account_view=True)["total"] == 16
    identity.no_writes(store)


def test_the_spare_third_turn_alternates_between_two_busy_sites(sites, monkeypatch):
    store, *selected = sites
    first, second = grant(store, selected)
    rounds = []
    for number in range(2):
        calls, _, _ = read(store, monkeypatch, comments(selected, number, 4))
        rounds.append([site for site, _ in calls])
    assert rounds == [[first, second, first], [second, first, second]]
    identity.no_writes(store)


def test_sensitive_candidates_are_not_model_attempts_or_a_reason_to_drop_safe_comments(sites, monkeypatch):
    store, *selected = sites
    first, second = grant(store, selected)
    batch = {first: [("blocked", "请告诉我验证码"), ("a", "有早茶吗"), ("b", "可以预约吗")],
             second: [("c", "能带宠物吗")]}
    calls, details, attention = read(store, monkeypatch, batch)
    assert calls == [(first, "有早茶吗"), (second, "能带宠物吗"), (first, "可以预约吗")]
    assert attention and "留待人工处理 1 条" in details[-1]
    assert "验证码" not in str(details)
    assert not read(store, monkeypatch, batch)[0]
    identity.no_writes(store)


def test_an_interrupted_reserved_turn_is_not_repeated_and_the_next_site_leads(four, monkeypatch):
    store, platforms = four
    first = platforms[0]
    original = comments(platforms, 1)

    def interrupt(owner, review):
        assert review.request["platform"] == first
        raise RuntimeError("simulated interruption")

    with pytest.raises(RuntimeError, match="simulated interruption"):
        read(store, monkeypatch, original, attempt=interrupt)
    reopened = store.workspace.store(store.scope["business_id"], store.scope["id"])
    assert not read(reopened, monkeypatch, original)[0]
    calls, _, _ = read(reopened, monkeypatch, comments(platforms, 2))
    assert [site for site, _ in calls] == platforms[1:]
    identity.no_writes(store)


def order(store):
    rows = platform_checks.report(store)["platforms"]
    return [site for _, site in sorted((row["draft_priority"], row["site"])
                                      for row in rows if row.get("draft_priority"))]


def test_rotation_follows_actual_attempts_and_skips_unavailable_or_empty_sites(four, monkeypatch):
    store, platforms = four
    a, b, c, d = platforms
    assert order(store) == platforms
    read(store, monkeypatch, comments(platforms, 1))
    assert order(store) == [d, a, b, c]
    identity.observe(store, a, "unknown")
    assert order(store) == [d, b, c]
    calls, _, _ = read(store, monkeypatch, comments([a, b, c], 2, 2))
    assert [site for site, _ in calls] == [b, c, b]
    identity.observe(store, a)
    assert order(store) == [d, a, c, b]
    version, policy = store.policy()
    store.configure(dict(policy, inbox_drafts=[b, c]), version)
    assert order(store) == [c, b]
    calls, _, _ = read(store, monkeypatch, comments(platforms, 3))
    assert [site for site, _ in calls] == [c, b]
    identity.no_writes(store)


def test_model_failure_spends_one_turn_but_never_retries_with_the_same_input(four, monkeypatch):
    store, platforms = four

    def fail(*_):
        raise ValueError("no response")

    first = comments(platforms, 1)
    calls, details, attention = read(store, monkeypatch, first, attempt=fail)
    assert len(calls) == 3 and attention and "留待人工处理 4 条" in details[-1]
    assert order(store)[0] == platforms[-1]
    assert not read(store, monkeypatch, first)[0]
    assert order(store)[0] == platforms[-1]
    record, = store.objects("inbox_rotation")
    assert len(record["order"]) == len(set(record["order"])) == 3
    private = ["member-1", "第1轮问题", *platforms, *store.policy()[1]["scheduled_inboxes"].values()]
    assert all(item not in json.dumps(record, ensure_ascii=False) for item in private)
    identity.no_writes(store)


def test_rotation_storage_failure_never_leaves_a_reserved_draft_or_invokes_the_model(four, monkeypatch):
    store, platforms = four
    with store.connection() as db:
        db.execute("""CREATE TRIGGER prevent_rotation BEFORE INSERT ON objects WHEN NEW.kind='inbox_rotation'
                      BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        read(store, monkeypatch, comments(platforms, 1), attempt=lambda *_: pytest.fail("no reservation"))
    assert not store.objects("site_reply_draft") and order(store) == platforms
    assert messages.listing(store, account_view=True)["total"] == 4
    identity.no_writes(store)


def test_rotation_does_not_borrow_another_topics_history(four, monkeypatch):
    store, platforms = four
    read(store, monkeypatch, comments(platforms, 1))
    other = store.workspace.create("另一个收件主题", business=store.scope["business_id"])
    separate = store.workspace.store(other["business_id"], other["topic_id"])
    version, policy = separate.policy()
    policy["modules"]["dm"] = True
    separate.configure(dict(policy, enabled=True, goal="访谈", receive=dict(reply=True, dm=False, follow=False),
                            receive_reactions=False), version)
    grant(separate, platforms)
    assert order(separate) == platforms and order(store)[0] == platforms[-1]
    calls, _, _ = read(separate, monkeypatch, comments(platforms, 2))
    assert [site for site, _ in calls] == platforms[:3]
    assert len(store.objects("site_reply_draft")) == len(separate.objects("site_reply_draft")) == 3
    assert store.objects("inbox_rotation")[0]["order"] != separate.objects("inbox_rotation")[0]["order"]
    identity.no_writes(store)
    identity.no_writes(separate)


def test_real_text_turns_are_bounded_private_and_use_the_existing_usage_ledger(four, monkeypatch):
    from plugins.operations import run_receipts
    from tests.plugins.operations_support import record_agent_requests

    store, platforms = four
    version, policy = store.policy()
    day = local_day(policy)
    batch = {site: [("one", f"请问第{i}家店几点开门")] for i, site in enumerate(platforms)}
    batch[platforms[0]].insert(0, ("private", "请帮我查验证码"))

    def browser(owner, kind, request):
        site = request["platform"]
        return dict(notification_platform=site, platform_identity="member-1",
                    groups={"reply": [dict(id=ident, text=text) for ident, text in batch[site]]})

    monkeypatch.setattr(workflow, "browser", browser)
    calls = record_agent_requests(monkeypatch, lambda _: {"question": "请核实今天的营业时间。"})
    assert store.lease("draft-round")
    try:
        run = store.start_run(day, "dm", "inbox-round", version)
        assert run
        details, attention = scheduled_inboxes.receive(store, policy, day, version, ["reply"])
        assert attention and "需补充事实 3 条" in details[-1] and "留待人工处理 2 条" in details[-1]
        store.finish_run(run, "needs_attention", details[-1])
        receipt = run_receipts.read(store, run)["run"]
        assert receipt["inbox_drafts"] == dict(limit=3, reserved=3, sites=3, suggested=0, question=3,
                                                pending=0, incomplete=0)
        assert receipt["usage"]["requests"] == 3
        assert [json.loads(turn[-1]["content"]) for turn in calls] == [
            {"comment": f"请问第{i}家店几点开门", "fact": ""} for i in range(3)]
        assert order(store)[0] == platforms[3]
        scheduled_inboxes.receive(store, policy, day, version, ["reply"])
        assert len(calls) == 3
    finally:
        store.release("draft-round")
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM events WHERE kind='model_call'").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='model'").fetchone()[0] == 3
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands "
                              "UNION ALL SELECT 1 FROM write_permits").fetchone()
