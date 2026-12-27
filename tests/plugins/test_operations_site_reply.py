"""Manual-site suggestions never enter the operational notification command workflow."""

from threading import Event
from concurrent.futures import ThreadPoolExecutor
import json

from fastapi import HTTPException
import pytest

from plugins.operations import login_status, messages
from plugins.operations.dashboard import message_api
from tests.plugins import test_operations_web_notification_lessons as intake
from tests.plugins.operations_support import record_agent_requests

lesson = intake.lesson
FACT = "下周会整理一份茶园采摘清单。"
REPLY = "好呀，下周一起看看采摘清单吧。"


@pytest.fixture
def inbox(lesson):
    store, call, login, _ = lesson
    site = login["platform"]
    intake.save_pull_platforms({"platforms": [site]})
    intake.teach(call)
    rows = intake.ROWS[:1]
    call("receive", prior=intake.preview(call, rows), rows=rows)
    (row,) = message_api.listing(source="reply", platform=site)["items"]
    assert "site_reply" not in row
    return store, login, row


def decision(row, operation="site_suggest", **fields):
    return dict(operation=operation, revision=row["revision"], review=row["site_reply"]["review"], **fields)


def unchanged(store, ident):
    row = messages.detail(store, ident, account_view=True)
    assert not row["reply"] and row["flow_state"] is None and not row.get("proposal")
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()
        assert not db.execute("SELECT 1 FROM leases WHERE id='account'").fetchone()


def test_explicit_one_off_draft_cannot_approve_post_or_leak_to_sibling(inbox, monkeypatch, tmp_path):
    store, login, row = inbox
    ident = row["id"]
    calls = record_agent_requests(monkeypatch, lambda _: {"reply": REPLY})
    current = message_api.detail(ident)
    assert current["site_reply"]["state"] == "available"
    request = decision(current, fact=FACT, confirmed=True)
    with pytest.raises(HTTPException):
        message_api.update(ident, {**request, "confirmed": False})
    with pytest.raises(HTTPException):
        message_api.update(ident, {**request, "fact": "验证码 512304"})
    assert not calls
    assert message_api.update(ident, request)["ok"]
    with pytest.raises(HTTPException):
        message_api.update(ident, request)
    assert len(calls) == 1
    assert json.loads(calls[0][-1]["content"]) == {"comment": intake.ROWS[0][1], "fact": FACT}
    assert all(
        v not in json.dumps(calls, ensure_ascii=False)
        for v in (login["account_id"], login["platform"], ident, request["review"])
    )
    proposed = message_api.detail(ident)
    assert proposed["state"] == "manual" and proposed["site_reply"]["text"] == REPLY
    for body in [
        decision(proposed, "site_copy"),
        dict(operation="approve", revision=row["revision"]),
        dict(operation="execute", revision=row["revision"]),
    ]:
        with pytest.raises(HTTPException):
            message_api.update(ident, body)
    edited = "谢谢建议，整理好再分享。"
    review = decision(proposed, "site_review", text=edited)
    message_api.update(ident, review)
    checked = message_api.detail(ident)
    assert checked["site_reply"]["state"] == "reviewed"
    assert message_api.update(ident, decision(checked, "site_copy")) == {"text": edited}
    from zipfile import ZipFile
    from plugins.operations import portable

    path = tmp_path / "site-reply.zip"
    portable.export_business(store.workspace, store.scope["business_id"], path)
    with ZipFile(path) as archive:
        manifest = json.dumps(json.loads(archive.read("manifest.json")), ensure_ascii=False)
        assert all(
            value not in manifest
            for value in (FACT, REPLY, edited, ident, request["review"], "site_reply_draft")
        )
    with pytest.raises(HTTPException):
        message_api.update(ident, review)
    business = store.scope["business_id"]
    other = store.workspace.create("别的主题", business=business)
    sibling = store.workspace.store(business, other["topic_id"])
    peer = messages.detail(sibling, ident, account_view=True)
    assert peer["read_only"] and "site_reply" not in peer and edited not in str(peer)
    assert edited not in str(
        messages.listing(store, kind="reply", platform=login["platform"], account_view=True)
    )
    with store.connection() as db:
        (event,) = db.execute("SELECT data FROM events WHERE kind='agent_turn'")
        receipt = json.loads(event[0])
        assert receipt["role"] == "site_reply" and receipt["tools"] == {} and receipt["tool_limit"] == 0
        run = db.execute("SELECT * FROM runs WHERE id=?", (receipt["run_id"],)).fetchone()
        assert run["stage"] == "site_reply" and run["state"] == "completed"
        assert request["review"] not in run["slot"]
        assert (
            db.execute(
                "SELECT exempt FROM directory.model_budget_usage WHERE id=?", (receipt["budget_id"],)
            ).fetchone()[0]
            == 0
        )
    from plugins.operations import run_receipts, task_consumption

    evidence = run_receipts.read(store, run["id"])["run"]
    assert (
        evidence["stage"] == "site_reply"
        and evidence["usage"]["requests"] == 1
        and evidence["usage"]["exempt"] == 0
    )
    assert evidence["turns"][0]["role"] == "site_reply"
    (totals,) = task_consumption.by_role(store, run["day"])["items"]
    assert totals["role"] == "site_reply" and totals["tokens"] == 30
    unchanged(store, ident)


def test_login_loss_during_model_request_never_saves_or_retries(inbox, monkeypatch):
    store, login, row = inbox
    ident = row["id"]

    def switched(_):
        login_status.observe(store, dict(login, account_id="foreign"))
        login_status.observe(store, login)
        return {"reply": REPLY}

    calls = record_agent_requests(monkeypatch, switched)
    body = decision(message_api.detail(ident), fact="", confirmed=True)
    with pytest.raises(HTTPException):
        message_api.update(ident, body)
    assert len(calls) == 1
    current = message_api.detail(ident)
    assert REPLY not in str(current)
    with pytest.raises(HTTPException):
        message_api.update(ident, body)
    assert len(calls) == 1
    unchanged(store, ident)


def test_untrusted_actions_or_sensitive_output_never_become_copyable(inbox, monkeypatch):
    store, _, row = inbox
    ident = row["id"]
    replies = iter(
        [{"reply": "验证码 517234"}, {"reply": REPLY, "actions": ["reply"]}, {"question": "哪天可以采摘？"}]
    )
    calls = record_agent_requests(monkeypatch, lambda _: next(replies))
    for _ in range(2):
        request = decision(message_api.detail(ident), fact="", confirmed=True)
        with pytest.raises(HTTPException):
            message_api.update(ident, request)
        with pytest.raises(HTTPException):
            message_api.update(ident, request)
    message_api.update(ident, decision(message_api.detail(ident), fact="", confirmed=True))
    question = message_api.detail(ident)
    assert (
        question["site_reply"]["state"] == "question" and question["site_reply"]["text"] == "哪天可以采摘？"
    )
    with pytest.raises(HTTPException):
        message_api.update(ident, decision(question, "site_copy"))
    message_api.update(ident, decision(question, "site_discard"))
    assert message_api.detail(ident)["site_reply"]["state"] == "available"
    assert len(calls) == 3
    unchanged(store, ident)


def test_operator_takeover_wins_against_in_flight_work(inbox, monkeypatch):
    from contextvars import copy_context

    store, _, row = inbox
    arrived = Event()
    proceed = Event()

    def respond(_):
        arrived.set()
        assert proceed.wait(30)
        return {"reply": REPLY}

    calls = record_agent_requests(monkeypatch, respond)
    ident = row["id"]
    request = decision(message_api.detail(ident), fact="", confirmed=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(copy_context().run, message_api.update, ident, request)
        try:
            assert arrived.wait(30)
            assert message_api.detail(ident)["site_reply"]["state"] == "pending"
            with pytest.raises(HTTPException):
                message_api.update(ident, request)
            message_api.update(ident, dict(operation="take", revision=row["revision"]))
            held = message_api.detail(ident)
            assert held["site_reply"]["state"] == "available" and not held["site_reply"]["text"]
            with pytest.raises(HTTPException) as rejected:
                message_api.update(ident, decision(held, fact="", confirmed=True))
            assert rejected.value.status_code == 409
            message_api.update(ident, decision(held, "site_author", text="由我跟进。", confirmed=True))
        finally:
            proceed.set()
        with pytest.raises(HTTPException):
            job.result(timeout=30)
    current = message_api.detail(ident)
    assert current["state"] == "working" and current["site_reply"]["text"] == "由我跟进。"
    assert current["site_reply"]["state"] == "reviewed"
    assert REPLY not in str(current) and len(calls) == 1
    unchanged(store, ident)


def test_private_http_does_not_let_old_approvals_survive_relogin_or_closed_work(inbox, monkeypatch):
    from starlette.testclient import TestClient
    from hermes_cli import web_server

    store, login, row = inbox
    calls = record_agent_requests(monkeypatch, lambda _: {"reply": REPLY})
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = "/api/plugins/operations/messages/" + row["id"]
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def read():
            response = client.get(path, params=scope)
            assert response.status_code == 200
            return response.json()

        def update(body, status=200):
            response = client.post(path, params=scope, json=body)
            assert response.status_code == status, response.text

        update(decision(read(), confirmed=True, fact=""))
        current = read()
        update(decision(current, "site_review", text=REPLY))
        previous = decision(read(), "site_copy")
        login_status.observe(store, dict(login, state="logged_out", account_id=""))
        assert REPLY not in str(read())
        login_status.observe(store, login)
        update(previous, 409)
        update(decision(read(), "site_copy"))
        update(dict(operation="take", revision=read()["revision"]))
        owned = read()
        assert owned["state"] == "working" and owned["site_reply"]["text"] == REPLY
        update(decision(owned, "site_copy"))
        update(dict(operation="handle", revision=owned["revision"]))
        update(decision(owned, "site_copy"), 409)
        assert "site_reply" not in read()
        assert len(calls) == 1
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM objects WHERE kind='site_reply_draft'").fetchone()
    unchanged(store, row["id"])


def test_follow_up_needs_new_confirmation_and_uses_only_the_new_public_fact(inbox, monkeypatch):
    store, login, row = inbox
    ident = row["id"]
    replies = iter([{"question": "具体安排是什么？"}, {"reply": REPLY}])
    calls = record_agent_requests(monkeypatch, lambda _: next(replies))
    first = decision(message_api.detail(ident), fact="", confirmed=True)
    message_api.update(ident, first)
    question = message_api.detail(ident)
    with pytest.raises(HTTPException):
        message_api.update(ident, decision(question, fact="", confirmed=True))
    assert len(calls) == 1
    message_api.update(ident, decision(question, fact=FACT, confirmed=True))
    assert len(calls) == 2 and json.loads(calls[-1][-1]["content"]) == {"comment": row["text"], "fact": FACT}
    proposed = message_api.detail(ident)
    assert proposed["site_reply"]["state"] == "suggested"
    intake.save_pull_platforms({"platforms": []})
    assert REPLY not in str(message_api.detail(ident))
    intake.save_pull_platforms({"platforms": [login["platform"]]})
    with pytest.raises(HTTPException):
        message_api.update(ident, decision(proposed, "site_review", text="过时确认"))
    message_api.update(ident, decision(message_api.detail(ident), "site_discard"))
    assert REPLY not in str(message_api.detail(ident))
    unchanged(store, ident)


def test_spent_topic_budget_blocks_a_second_generation_but_not_local_review_or_copy(inbox, monkeypatch):
    store, _, row = inbox
    version, policy = store.policy()
    store.configure(dict(policy, model_tokens=10), version)
    calls = record_agent_requests(monkeypatch, lambda _: {"reply": REPLY})
    ident = row["id"]
    message_api.update(ident, decision(message_api.detail(ident), fact="", confirmed=True))
    message_api.update(ident, decision(message_api.detail(ident), "site_review", text=REPLY))
    assert message_api.update(ident, decision(message_api.detail(ident), "site_copy")) == {"text": REPLY}
    message_api.update(ident, decision(message_api.detail(ident), "site_discard"))
    current = message_api.detail(ident)
    assert "每日 Token 预算" in current["site_reply"]["reason"]
    with pytest.raises(HTTPException, match="每日 Token 预算"):
        message_api.update(ident, decision(current, fact=FACT, confirmed=True))
    assert len(calls) == 1
    unchanged(store, ident)
