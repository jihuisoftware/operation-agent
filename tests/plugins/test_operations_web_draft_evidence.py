"""Public comparison events stay anchored to a single local handoff across page changes."""
from datetime import UTC, datetime
import json
import time

from plugins.operations import attention, login_status, readiness, web_automation
from tests.plugins import test_operations_carryover_notices as alerts
from tests.plugins import test_operations_web_draft_checks as checks
from tests.plugins import test_operations_web_draft_public as direct

lesson = checks.lesson
clock = alerts.clock
ORIGINAL = direct.PATH
SECOND = "/post/second"
EDITED = "这个地址的原文已经修改，标题不变，正文中的时间由周五改为周六。"


def observe(call, path=ORIGINAL, *, text=None):
    proof = direct.evidence(call, path=path)
    if text:
        proof["words"] = checks.articles.digest("", text=text)
    return call("public_finish", **proof)["state"]


def library(lesson):
    _, directory, context, client, _, scope = lesson
    store = directory.store()
    worker = context["worker"]
    readiness.takeover(store, worker, True)
    binding = dict(worker=worker, site=context["site"], local=True, version=store.policy()[0])
    generation = web_automation.manual_context(store, binding, local=True)["generation"]
    payload = dict(binding, generation=generation, sample=web_automation.digest(91), principal=checks.PRINCIPAL)

    def request(action="discrepancies", *, status=200, **extra):
        args = dict(payload, action=action, issued=int(time.time()), page=1, pending_only=True)
        response = client.post("/api/plugins/operations/worker/draft-lesson", params=scope, json={**args, **extra})
        assert response.status_code == status, response.text
        return response.json()

    return request


def choose(request, view, index=0, **extra):
    row = view["items"][index]
    args = dict(page=view["page"], issued=view["issued"], pending_only=view["pending_only"], position=index,
                choice="reopen" if row["reviewed_at"] else "ack", review=row["review"])
    return request("review_discrepancy", **{**args, **extra})


def test_first_address_stays_bound_after_another_address_match_and_separate_edits(lesson):
    call, store, _ = direct.held(lesson)
    assert observe(call) == "matched"
    assert observe(call, SECOND) == "multiple"
    assert observe(call, text=EDITED) == "changed"
    assert observe(call, SECOND, text=EDITED) == "changed"
    request = library(lesson)
    view = request()
    assert [(i["number"], i["state"]) for i in view["items"]] == [(2, "changed"), (1, "changed"), (2, "multiple")]
    assert view["items"][2]["latest"] == "changed"
    assert view["pending"] == 3
    assert all(word not in json.dumps(view, ensure_ascii=False) for word in
               (ORIGINAL, SECOND, checks.articles.TITLE, EDITED, "author", "address", "effect", "words", "ticket"))
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands "
                              "UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert db.execute("SELECT outcome FROM directory.web_draft_transfers").fetchone()[0] == "uncertain"


def test_repeated_checks_do_not_reopen_a_review_but_a_new_edit_does(lesson):
    call, store, _ = direct.held(lesson)
    assert observe(call) == "matched"
    assert observe(call, text=EDITED) == "changed"
    request = library(lesson)
    view = request()
    choose(request, view, choice="reopen", status=400)
    choose(request, view, sample=web_automation.digest(92), status=400)
    choose(request, view, issued=view["issued"] - 91, status=400)
    assert not choose(request, view)["pending"]
    choose(request, view, status=400)
    assert observe(call, text=EDITED) == "changed"
    assert request()["pending"] == 0
    complete = request(pending_only=False)
    assert complete["total"] == 1 and complete["items"][0]["reviewed_at"]
    assert observe(call, text=EDITED + "并增加了地点。") == "changed"
    choose(request, complete, status=400)
    assert request()["pending"] == 1
    complete = request(pending_only=False)
    assert complete["total"] == 2 and complete["items"][1]["reviewed_at"]
    opened = choose(request, complete, 1)
    assert opened["pending"] == 2 and opened["recorded"] == "reopen"
    choose(request, view, status=400)
    login_status.observe(store, dict(platform=lesson[2]["site"], worker=lesson[2]["worker"],
                                     state="logged_in", account_id="other"))
    choose(request, opened, status=400)


def test_different_byline_does_not_release_the_original_address_or_erase_an_existing_fill_review(lesson):
    call, store, link = checks.setup(lesson)
    first = checks.start(call, link)
    assert call("article_draft_finish", **first)["draft_check"]["state"] == "matched"
    diff = dict(checks.start(call, link), author="b" * 64)
    assert call("article_draft_finish", **diff)["draft_check"]["state"] == "different"
    updated = checks.start(call, link, text=EDITED)
    assert call("article_draft_finish", **updated)["draft_check"]["state"] == "changed"
    assert call("article_draft_finish", **checks.start(call, link))["draft_check"]["state"] == "matched"
    request = library(lesson)
    view = request()
    assert [row["state"] for row in view["items"]] == ["changed", "different"]
    assert all(row["latest"] == "matched" for row in view["items"])
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-86400")
    waiting = request("history", uncertain_only=False)
    receipt = request("review_fill", uncertain_only=False, issued=waiting["issued"], choice="draft",
                      position=0, review=waiting["items"][0]["choices"]["draft"])
    assert receipt["pending"] == 0
    assert request()["pending"] == 2
    assert not store.objects("source") and not store.objects("platform_receipt")


def test_carryover_counts_each_manuscript_once_using_the_actual_observation_day(lesson, monkeypatch):
    from plugins.operations import policy

    call, store, _ = direct.held(lesson)
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-345600")
    assert observe(call) == "matched"
    yesterday = datetime.fromtimestamp(time.time() - 86400, UTC).isoformat()
    monkeypatch.setattr(policy, "now_iso", lambda: yesterday)
    assert observe(call, text=EDITED) == "changed"
    assert observe(call, SECOND) == "multiple"
    request = library(lesson)

    def queue():
        return attention.listing(store, "carryover")["drafts"]

    assert queue()["total"] == queue()["differences"] == 1
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET outcome='filled'")
    assert queue()["total"] == 1
    assert queue()["oldest_day"] == policy.local_day(store.policy()[1], datetime.fromisoformat(yesterday))
    one_left = choose(request, request())
    assert one_left["pending"] == 1 and queue()["total"] == 1
    choose(request, one_left)
    assert "drafts" not in attention.listing(store, "carryover")
    choose(request, request(pending_only=False))
    assert queue()["total"] == 1


def test_review_paging_hides_other_attempts_and_fails_closed_when_a_new_result_shifts_the_page(lesson):
    call, _, _ = direct.held(lesson)
    observe(call)
    for number in range(12):
        assert observe(call, text=EDITED + str(number)) == "changed"
    request = library(lesson)
    page = request()
    assert page["pending"] == 12 and page["pages"] == 2 and len(page["items"]) == 10
    second = request(page=2)
    assert len(second["items"]) == 2
    assert {item["review"] for item in page["items"]}.isdisjoint(item["review"] for item in second["items"])
    choose(request, page, page=2, status=400)
    observe(call, text=EDITED + "再版")
    choose(request, second, status=400)
    assert request()["pending"] == 13
    request(page=True, status=400)
    request(pending_only="1", status=400)
    request(extra="arbitrary", status=400)


def test_idle_reminder_checks_do_not_scan_unrelated_completed_transfers(lesson, record_property):
    from plugins.operations.execution import carryover_drafts

    call, store, _ = direct.held(lesson)
    observe(call)
    with store.connection() as db:
        def work():
            steps = 0

            def count():
                nonlocal steps
                steps += 1

            db.set_progress_handler(count, 1)
            try:
                assert not carryover_drafts.available(store, db)
            finally:
                db.set_progress_handler(None, 0)
            return steps

        db.execute("UPDATE directory.web_draft_transfers SET outcome='filled'")
        db.execute("INSERT INTO directory.web_draft_transfers VALUES ('other','d','a','r',1,'filled','another-topic')")
        db.execute("INSERT INTO directory.web_draft_origins VALUES ('other','outside','words')")
        db.execute("INSERT INTO directory.web_draft_checks VALUES ('other','page','changed','2026-10-20T00:00:00Z')")
        small = work()
        topic = store.scope["id"]
        db.executemany("INSERT INTO directory.web_draft_transfers VALUES (?,?,?,'r',1,'filled',?)",
                       ((str(i), str(i), str(i), topic) for i in range(3000)))
        db.executemany("INSERT INTO directory.web_draft_origins VALUES (?,?,?)",
                       ((str(i), "another", str(i)) for i in range(3000)))
        large = work()
        record_property("sqlite_vm_steps", json.dumps(dict(small=small, large=large)))
        assert large <= small * 3, (small, large)

def test_public_only_reminder_requires_both_client_capabilities_and_excludes_site_data(clock, lesson, monkeypatch):
    from plugins.operations import policy

    call, store, _ = direct.held(lesson)
    worker = lesson[2]["worker"]
    assert observe(call) == "matched"
    monkeypatch.setattr(policy, "now_iso", lambda: "2026-11-04T02:30:00+00:00")
    assert observe(call, text=EDITED) == "changed"
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-172800,outcome='filled'")
    readiness.takeover(store, worker, False)
    clock(seconds=10)
    assert not alerts.poll(store, worker, carryover_drafts=True)
    clock(seconds=10)
    assert not alerts.poll(store, worker, carryover_evidence=True)
    clock(seconds=10)
    notice, = alerts.poll(store, worker, carryover_drafts=True, carryover_evidence=True)
    assert "跨日待核对 1 条" in notice["message"] and "2026-11-04" in notice["message"]
    assert all(text not in str(notice) for text in ("新站", "author", ORIGINAL, EDITED, "review"))
    clock(seconds=10)
    assert not alerts.poll(store, worker, notice_ack=[notice["id"]], carryover_drafts=True, carryover_evidence=True)
