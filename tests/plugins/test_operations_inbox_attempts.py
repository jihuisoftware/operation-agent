"""The automatic drafting allowance belongs to one inbox run, including concurrent entries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import sqlite3
from threading import Barrier, local

import pytest

from plugins.operations import inbox_drafts, messages, run_receipts, scheduled_inboxes, site_reply_agent, workflow
from plugins.operations.policy import local_day
from tests.plugins import test_operations_inbox_rotation as rotation

sites = rotation.sites
four = rotation.four


@contextmanager
def running(store, slot="poll:10:00"):
    version, policy = store.policy()
    day = local_day(policy)
    assert store.lease("inbox-test")
    try:
        run = store.start_run(day, "dm", slot, version)
        assert run
        yield run
    finally:
        if store.current_run_id:
            store.finish_run(run, "completed")
        store.release("inbox-test")


def intake(store):
    version, policy = store.policy()
    return scheduled_inboxes.receive(store, policy, local_day(policy), version, ["reply"])


def workload(monkeypatch, *, fail=False, interrupt=False):
    batch = local()
    calls = []

    def browser(owner, kind, request):
        assert kind == "account"
        text = f"公开留言 {batch.number}"
        return dict(notification_platform=request["platform"], platform_identity="member-1",
                    groups={"reply": [dict(id=f"comment-{batch.number}", text=text)]})

    def propose(owner, review, day, run, fact):
        calls.append(review.ident)
        if interrupt:
            with owner.connection() as db:
                db.execute("UPDATE runs SET state='interrupted' WHERE id=?", (run,))
        if fail:
            raise ValueError("interrupted transport")
        return "question", "请核实假期营业时间。"

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(site_reply_agent, "_proposal", propose)
    return calls, batch


def summary(store, run):
    return run_receipts.read(store, run)["run"].get("inbox_drafts")


def test_two_workers_entering_the_same_run_share_three_slots(four, monkeypatch):
    store, platforms = four
    calls, batch = workload(monkeypatch)
    barrier = Barrier(2)
    with running(store) as run:
        def submit(number):
            owner = store.workspace.store(store.scope["business_id"], store.scope["id"])
            owner.lease_token = store.lease_token
            owner.current_run_id = run
            batch.number = number
            barrier.wait(timeout=10)
            return intake(owner)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, (1, 2)))
        assert all(needs_attention for _, needs_attention in results)
        assert len(calls) == len(set(calls)) == 3
    assert messages.listing(store, account_view=True)["total"] == 8
    assert len(store.objects("site_reply_draft")) == 3
    record = summary(store, run)
    assert record["limit"] == record["reserved"] == record["question"] == 3
    assert record["suggested"] == record["pending"] == record["incomplete"] == 0
    assert not any(v in json.dumps(record, ensure_ascii=False)
                   for v in [*platforms, *calls, "member-1", "公开留言", "营业时间"])
    rotation.identity.no_writes(store)


def test_failed_reservations_stay_spent_and_the_next_run_has_its_own_allowance(four, monkeypatch):
    store, _ = four
    calls, batch = workload(monkeypatch, fail=True)
    with running(store) as first:
        for batch.number in (1, 2):
            intake(store)
        assert len(calls) == 3
    assert summary(store, first)["incomplete"] == 3
    with running(store, "poll:11:00") as second:
        batch.number = 3
        intake(store)
    assert len(calls) == 6 and summary(store, second)["reserved"] == 3
    assert summary(store, first)["incomplete"] == 3


def test_late_reply_is_not_saved_and_no_second_turn_starts_after_interruption(four, monkeypatch):
    store, _ = four
    calls, batch = workload(monkeypatch, interrupt=True)
    batch.number = 1
    with running(store) as run:
        intake(store)
        assert len(calls) == 1
        assert not any(row["state"] == "question" for row in store.objects("site_reply_draft"))
        assert summary(store, run)["incomplete"] == 1
        assert messages.detail(store, calls[0], account_view=True)["site_reply"]["state"] == "available"
    assert summary(store, run)["pending"] == 0
    rotation.identity.no_writes(store)


def test_comment_selected_before_a_new_stage_cannot_be_auto_drafted_in_it(four, monkeypatch):
    store, platforms = four
    calls, batch = workload(monkeypatch)
    batch.number = 1
    version, policy = store.policy()
    day = local_day(policy)
    with running(store) as first:
        _, _, candidates = scheduled_inboxes._read(store, platforms[0], "门店", version, ["reply"], day)
        assert len(candidates) == 1
        store.finish_run(first, "interrupted")
        second = store.start_run(day, "dm", "poll:11:00", version)
        assert second
        try:
            inbox_drafts.prepare(store, day, version, [candidates])
            assert not calls and not store.objects("site_reply_draft")
            assert summary(store, second) is None
        finally:
            store.finish_run(second, "completed")


def test_standalone_passes_share_a_lease_but_not_a_fresh_acquisition(four, monkeypatch):
    store, _ = four
    calls, batch = workload(monkeypatch)
    for number in (1, 2):
        assert store.lease("single-topic")
        try:
            for batch.number in (number * 2, number * 2 + 1):
                intake(store)
        finally:
            store.release("single-topic")
        assert len(calls) == number * 3


def test_one_comment_cannot_consume_multiple_slots_or_run_after_the_author_discards_it(four, monkeypatch):
    from plugins.operations import site_reply

    store, platforms = four
    calls, batch = workload(monkeypatch)
    batch.number = 1
    version, policy = store.policy()
    day = local_day(policy)
    with running(store) as run:
        _, _, entries = scheduled_inboxes._read(store, platforms[0], "门店", version, ["reply"], day)
        inbox_drafts.prepare(store, day, version, [entries])
        ident = calls[0]
        current = messages.detail(store, ident, account_view=True)
        site_reply.handle(store, ident, dict(operation="site_discard", review=current["site_reply"]["review"],
                                             revision=current["revision"]))
        inbox_drafts.prepare(store, day, version, [entries])
        assert calls == [ident]
        assert summary(store, run)["reserved"] == 1 and summary(store, run)["question"] == 1


def test_draft_save_and_result_receipt_are_atomic_even_when_the_final_write_fails(four, monkeypatch):
    store, _ = four
    calls, batch = workload(monkeypatch)
    batch.number = 1
    with store.connection() as db:
        db.execute("""CREATE TRIGGER refuse_draft_result BEFORE UPDATE ON inbox_draft_attempts
                      WHEN NEW.outcome='question' BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with running(store) as run:
        with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
            intake(store)
        assert len(calls) == 1
        draft, = store.objects("site_reply_draft")
        assert draft["state"] == "pending" and not draft.get("text")
        assert summary(store, run)["pending"] == 1
    assert summary(store, run)["incomplete"] == 1 and summary(store, run)["question"] == 0


def test_an_interrupted_manual_suggestion_is_not_billed_as_a_scheduled_turn_or_saved(four, monkeypatch):
    from plugins.operations import site_reply

    store, platforms = four
    _, batch = workload(monkeypatch)
    batch.number = 1
    version, policy = store.policy()
    day = local_day(policy)
    with running(store) as first:
        _, _, entries = scheduled_inboxes._read(store, platforms[0], "门店", version, ["reply"], day)
        ident = entries[0][0]
    assert summary(store, first) is None
    row = messages.detail(store, ident, account_view=True)
    run_ids = []

    def interrupt(owner, review, day, run, fact):
        run_ids.append(run)
        with owner.connection() as db:
            db.execute("UPDATE runs SET state='interrupted' WHERE id=?", (run,))
        return "suggested", "中断后的返回"

    monkeypatch.setattr(site_reply_agent, "_proposal", interrupt)
    with pytest.raises(messages.Conflict):
        site_reply.handle(store, ident, dict(operation="site_suggest", revision=row["revision"],
                                              review=row["site_reply"]["review"], confirmed=True, fact=""))
    assert len(run_ids) == 1 and summary(store, run_ids[0]) is None
    assert not any(d.get("text") == "中断后的返回" for d in store.objects("site_reply_draft"))


def test_local_receipts_survive_reopen_and_do_not_expose_other_topics(four, monkeypatch):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import resume_api, workspace_api

    store, _ = four
    calls, batch = workload(monkeypatch)
    batch.number = 1
    with running(store) as run:
        intake(store)
    assert len(calls) == 3
    other = store.workspace.create("另一主题", business=store.scope["business_id"])
    origin = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    app = FastAPI()
    app.include_router(resume_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    path = f"/runs/{run}/receipts"
    with TestClient(app) as client:
        assert client.get(path, params=other).status_code == 404
        result = client.get(path, params=origin)
        assert result.status_code == 200, result.text
        assert result.json()["run"]["inbox_drafts"]["question"] == 3
        assert result.json()["run"]["usage"] is None
    rotation.identity.no_writes(store)
