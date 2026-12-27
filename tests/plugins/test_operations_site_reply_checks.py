"""A reported manual reply is uncertain until an operator checks its result."""

import json
from zipfile import ZipFile

from fastapi import HTTPException
import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, messages, portable
from plugins.operations.dashboard import message_api as api
from tests.plugins import test_operations_site_comment_origin as source
from tests.plugins.test_operations_site_reply import decision, unchanged

lesson = source.lesson
NOTE = "人工打开原会话核对了发送时间和正文"


def report(row):
    return decision(row, "site_attempt", confirmed=True)


def conclusion(row, result, note=NOTE):
    return decision(row, "site_conclude", result=result, note=note, confirmed=True)


def hold(row):
    ident = row["id"]
    api.update(ident, report(row))
    pending = api.detail(ident)
    assert pending["state"] == "site_checking" and pending["revision"] != row["revision"]
    assert pending["site_reply"]["state"] == "checking"
    return pending


def test_manual_attempt_restarts_read_only_and_never_becomes_a_remote_receipt(lesson, tmp_path):
    from hermes_cli import web_server

    store, _, row, _ = source.setup(lesson)
    ident = row["id"]
    assert api.update(ident, decision(row, "site_copy")) == {"text": source.REPLY}
    assert api.detail(ident) == row
    with pytest.raises(HTTPException):
        api.update(ident, {**report(row), "confirmed": False})
    pending = hold(row)
    assert pending["site_reply"]["text"] == source.REPLY
    assert not pending["site_reply"].get("answer")
    assert not pending["site_reply"]["origin"]["reviewed"]
    assert not pending["reply"] and pending["flow_state"] is None
    page = api.listing(platform=row["platform"], source="reply", state="site_checking")
    assert [item["id"] for item in page["items"]] == [ident]
    assert ident in [item["id"] for item in api.listing(state="attention")["items"]]

    blocked = [
        report(row),
        report(pending),
        decision(pending, "site_copy"),
        decision(pending, "site_discard"),
        decision(pending, "site_review", text="改文"),
        decision(pending, "site_author", text="再来一次", confirmed=True),
        decision(pending, "site_suggest", fact="", confirmed=True),
    ]
    blocked.extend(
        dict(operation=operation, revision=pending["revision"])
        for operation in ("take", "handle", "generate", "approve", "execute", "retry_review")
    )
    for body in blocked:
        with pytest.raises(HTTPException):
            api.update(ident, body)
    assert api.detail(ident) == pending
    with pytest.raises(HTTPException):
        api.update(ident, conclusion(pending, "replied", "验证码 421706"))
    scope = dict(topic_id=store.scope["id"], business_id=store.scope["business_id"])
    with TestClient(web_server.app) as client:
        base = "/api/plugins/operations/messages/" + ident
        assert client.get(base, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.get(base, params=scope).json() == pending
        post = conclusion(pending, "replied")
        assert client.post(base, params=scope, json=post).status_code == 200
        assert client.post(base, params=scope, json=post).status_code == 409
    done = api.detail(ident)
    assert done["state"] == "handled" and not done.get("site_reply") and not done["reply"]
    assert done["site_results"][0]["note"] == NOTE
    assert done["site_results"][0]["result"] == "replied"
    assert [e["event"] for e in done["history"]] == ["site_attempt", "site_conclude"]
    assert NOTE not in str(done["history"])
    assert source.REPLY not in str(done)
    unchanged(store, ident)
    path = tmp_path / "isolated.zip"
    portable.export_business(store.workspace, scope["business_id"], path)
    with ZipFile(path) as archive:
        manifest = json.dumps(json.loads(archive.read("manifest.json")), ensure_ascii=False)
        assert all(value not in manifest for value in (NOTE, source.REPLY, ident, "site_reply_result"))
    other = store.workspace.create("相邻主题", business=scope["business_id"])
    peer = store.workspace.store(scope["business_id"], other["topic_id"])
    readonly = messages.detail(peer, ident, account_view=True)
    assert readonly["read_only"] and NOTE not in str(readonly)
    assert "site_results" not in readonly


def test_not_sent_needs_an_explicit_conclusion_and_a_fresh_review(lesson):
    store, _, row, _ = source.setup(lesson)
    ident = row["id"]
    pending = hold(row)
    for invalid in ("", "  "):
        with pytest.raises(HTTPException):
            api.update(ident, conclusion(pending, "not_sent", invalid))
    api.update(ident, conclusion(pending, "not_sent"))
    active = api.detail(ident)
    assert active["state"] == "working" and active["site_reply"]["state"] == "suggested"
    assert active["site_results"][0]["result"] == "not_sent"
    for request in [
        decision(row, "site_copy"),
        decision(active, "site_copy"),
        report(active),
        conclusion(pending, "replied"),
    ]:
        with pytest.raises(HTTPException):
            api.update(ident, request)
    api.update(ident, decision(active, "site_review", text="重新确认的回复"))
    again = hold(api.detail(ident))
    api.update(ident, conclusion(again, "stop"))
    closed = api.detail(ident)
    assert [item["result"] for item in closed["site_results"]] == ["stop", "not_sent"]
    assert not closed["reply"] and closed["state"] == "handled"
    unchanged(store, ident)


def test_old_screen_and_wrong_login_cannot_conclude_even_after_switching_back(lesson):
    store, _, row, _ = source.setup(lesson)
    ident = row["id"]
    held = hold(row)
    origin = lesson[2]
    login_status.observe(store, dict(origin, account_id="elsewhere"))
    assert source.REPLY not in str(api.detail(ident))
    with pytest.raises(HTTPException):
        api.update(ident, conclusion(held, "replied"))
    login_status.observe(store, origin)
    with pytest.raises(HTTPException):
        api.update(ident, conclusion(held, "replied"))
    source.pages.save_pull_platforms({"platforms": []})
    api.update(ident, conclusion(api.detail(ident), "stop"))
    assert api.detail(ident)["site_results"][0]["result"] == "stop"
    unchanged(store, ident)
