"""T07: user-shared public references never confer a second authorization."""
from concurrent.futures import ThreadPoolExecutor
import time
import uuid

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, message_review, messages
from plugins.operations.notification_intake import _normalize
from plugins.operations.workspaces import Workspaces

POST = "1234abcd" * 3
COMMENT = "1a2b3c4d" * 3
ACCOUNT = "customer"
DEVICE = "c" * 64


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    directory = Workspaces()
    store = directory.store()
    version, policy = store.policy()
    policy.update(topic="收件", goal="核对同一条公开评论", enabled=True, paused=False)
    policy["modules"].update(dm=True)
    policy["receive"] = {"reply": True, "dm": False, "follow": False}
    policy["allowed"]["reply"] = True
    store.configure(policy, version)
    store.claim("viewer", busy=True)
    login_status.observe(store, {"platform": "xiaohongshu", "account_id": ACCOUNT, "state": "logged_in", "worker": "viewer"})
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        route = "/api/plugins/operations/messages/phone-observations"
        scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
        body = {"epoch": store.scope["run_epoch"], "account": store.scope["account"], "action": "receive",
                "version": store.policy()[0], "principal": ACCOUNT, "device": DEVICE, "event": str(uuid.uuid4()),
                "post": POST, "comment": COMMENT}
        prepare = dict(account=body["account"], epoch=body["epoch"], action="prepare")
        body["review"] = client.post(route, params=scope, json=prepare).json()["review"]

        def send(code=200, **extra):
            response = client.post(route, params=scope, json={**body, **extra})
            assert response.status_code == code, response.text
            return response.json()

        def listing():
            response = client.get(route, params=scope)
            assert response.status_code == 200, response.text
            return response.json()["items"]

        yield store, send, listing, client, route, scope, body


def web(store, *, post=POST, comment=COMMENT, native=True):
    item = {"id": comment, "sender_id": "reader", "note_id": post, "text": "可以介绍一下吗？"}
    if native:
        item["comment_id"] = comment
    messages.read_items(store, "reply", ACCOUNT, _normalize("reply", [item]), auto=False, day="2026-12-19")


@pytest.mark.parametrize("phone_first", [False, True])
def test_one_message_two_sources_one_permitted_reply(inbox, monkeypatch, phone_first):
    store, send, listing, _, _, _, _ = inbox
    if phone_first:
        assert send()["state"] == "waiting"
        assert messages.listing(store)["total"] == 0
        assert store.claim("viewer") is None
    web(store)
    web(store)
    row, = messages.listing(store)["items"]
    rev = row["revision"]
    assert send()["state"] == "linked"
    assert send(event=str(uuid.uuid4()))["state"] == "linked"
    link, = listing()
    assert link["message"] == row["id"]
    detail = messages.detail(store, row["id"])
    assert detail["revision"] == rev
    assert [o["surface"] for o in detail["observations"]] == ["web", "android"]
    assert DEVICE not in str(detail)
    monkeypatch.setattr("plugins.operations.workflow.generate", lambda *a: {
        "actions": ["reply"], "reply": "请看笔记正文", "reason": "答复"})
    for operation in ("generate", "approve", "execute"):
        rev = messages.detail(store, row["id"])["revision"]
        message_review.decide(store, row["id"], {"operation": operation, "revision": rev})
    with pytest.raises(messages.Conflict):
        message_review.decide(store, row["id"], {"operation": "execute", "revision": rev})
    command = store.claim("viewer")
    assert command["kind"] == "message_review" and command["payload"]["target"] == COMMENT
    assert "observations" not in command["payload"]["item"]
    assert store.claim("peer") is None
    message_review.check_execution(store, command["id"], "viewer", submitting=True)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM operator.submissions WHERE command=?", (command["id"],)).fetchone()[0] == 1
    store.acknowledge(command["id"], "viewer", {"state": "confirmed", "verified": {"reply": "原通知已核对"}})
    assert send()["state"] == "linked"
    assert messages.detail(store, row["id"])["state"] == "handled"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='message_review'").fetchone()[0] == 1


def test_reading_a_lost_receipt_never_registers_a_comment_or_consumes_a_later_share(inbox):
    store, send, listing, client, route, scope, body = inbox
    assert send(action="receipt") == {"state": "unknown"}
    assert not listing()
    received = send()
    assert send(action="receipt") == {"state": "waiting", "phone": 1, "sequence": 1}
    send(action="receipt", code=400, post="b" * 24)
    send(action="receipt", code=400, version=body["version"] + 1)
    assert send(action="receipt", device="e" * 64) == {"state": "unknown"}
    # The same target on the same phone is not proof a second share arrived.
    assert send(action="receipt", event=str(uuid.uuid4())) == {"state": "unknown"}
    web(store)
    assert send(action="receipt") == {"state": "linked", "phone": 1, "sequence": 1}
    assert client.post(route, params=scope, json={"action": "withdraw", "id": received["id"]}).status_code == 200
    assert send(action="receipt") == {"state": "withdrawn"}
    assert not listing()
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.phone_comment_events").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()


def test_comment_numbers_stay_distinct_after_replay_withdrawal_and_reopen(inbox):
    store, send, listing, client, route, scope, _ = inbox
    first = send()
    second_key = {"device": DEVICE[:8] + "b" * 56, "event": str(uuid.uuid4())}
    second = send(**second_key)
    assert (first["phone"], first["sequence"]) == (1, 1)
    assert (second["phone"], second["sequence"]) == (2, 2)
    assert send(event=str(uuid.uuid4())) == first
    web(store)
    reopened = Workspaces().store()

    def number(row):
        return row["phone"], row["sequence"]

    assert list(map(number, listing())) == [(2, 2), (1, 1)]
    row, = messages.listing(reopened)["items"]
    sources = messages.detail(reopened, row["id"])["observations"]
    assert list(map(number, sources[1:])) == [(1, 1), (2, 2)]
    assert DEVICE[:8] not in str([listing(), sources, first, second])

    def withdraw(ref):
        client.post(route, params=scope, json={"action": "withdraw", "id": ref["id"]}).raise_for_status()

    withdraw(second)
    assert send(action="receipt", **second_key) == {"state": "withdrawn"}
    assert number(send(action="receipt")) == (1, 1)
    third = send(comment="", event=str(uuid.uuid4()))
    assert number(third) == (1, 3)
    withdraw(first)
    withdraw(third)
    assert not listing()
    assert number(send(event=str(uuid.uuid4()))) == (3, 4)
    assert send(action="receipt") == {"state": "withdrawn"}


def test_weak_missing_or_wrong_parent_never_produce_automation(inbox):
    store, send, listing, client, route, scope, _ = inbox
    assert send(comment="")["state"] == "manual"
    web(store, native=False)
    assert send(event=str(uuid.uuid4()))["state"] == "waiting"
    web(store)
    assert send(post="b" * 24, event=str(uuid.uuid4()))["state"] == "conflict"
    assert sorted(row["state"] for row in listing()) == ["conflict", "linked", "manual"]
    for row in listing():
        assert "text" not in row
        assert client.post(route, params=scope, json={"action": "withdraw", "id": row["id"]}).status_code == 200
    assert not listing()
    assert send(comment="")["state"] == "withdrawn"
    original, = messages.listing(store)["items"]
    assert [o["surface"] for o in messages.detail(store, original["id"])["observations"]] == ["web"]


def test_scope_rollback_and_private_field_rejection(inbox):
    store, send, listing, client, route, scope, body = inbox
    assert client.post(route, json=body).status_code == 400
    assert client.get(route, params={**scope, "before": 2**65}).status_code == 400
    assert client.post(route, params=scope, json={"action": "withdraw", "id": []}).status_code == 400
    for extra in ({"text": "private"}, {"token": "credential"}, {"principal": "other"}, {"device": "serial"},
                  {"version": 0}, {"epoch": True}, {"account": "wrong"}, {"post": "https://invalid"},
                  {"kind": "dm"}, {"comment": "bad query"}):
        send(code=400, **extra)
    assert not listing()
    assert send()["state"] == "waiting"
    send(code=400, post="a" * 24)
    with store.connection() as db:
        db.execute("UPDATE directory.account_logins SET record=json_set(record,'$.checked',?)", (time.time() - 3600,))
    send(code=400, event=str(uuid.uuid4()))
    assert len(listing()) == 1


def test_two_phones_and_web_racing_replays_are_idempotent(inbox):
    store, send, listing, *_ = inbox
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(send), pool.submit(web, store), pool.submit(send, device="d" * 64), pool.submit(send)]
        for job in jobs:
            job.result()
    assert len(listing()) == 2
    assert sorted((row["phone"], row["sequence"]) for row in listing()) == [(1, 1), (2, 2)]
    row, = messages.listing(store)["items"]
    assert len(messages.detail(store, row["id"])["observations"]) == 3


def test_an_untyped_row_cannot_move_a_verified_comment_to_another_post(inbox):
    store, send, listing, *_ = inbox
    web(store)
    send()
    row, = messages.listing(store)["items"]
    with pytest.raises(messages.Conflict):
        web(store, post="different", native=False)
    with pytest.raises(messages.Conflict):
        web(store, post="different")
    assert listing()[0]["message"] == row["id"]
    assert messages.detail(store, row["id"])["revision"] == row["revision"]


def test_returning_to_the_same_topic_does_not_resurrect_a_comment_confirmation(inbox):
    store, send, listing, client, route, scope, body = inbox
    other = store.workspace.create("切换目标", business=scope["business_id"])
    for selected in (other, scope):
        assert client.put("/api/plugins/operations/workspaces/selection", json=selected).status_code == 200
    send(code=400)
    send(action="receipt", code=400)
    assert not listing()
    fresh = client.post(route, params=scope, json=dict(action="prepare", account=body["account"], epoch=body["epoch"])).json()
    assert send(review=fresh["review"])["state"] == "waiting"


@pytest.mark.parametrize("change", ["selection", "login"])
def test_confirmation_to_withdraw_a_comment_does_not_survive_switching_away_and_back(inbox, change):
    store, send, listing, client, route, scope, _ = inbox
    share = send()

    def review():
        return client.get(route, params=scope).json()["review"]

    withdrawal = {"action": "withdraw", "id": share["id"], "review": review()}
    if change == "selection":
        other = store.workspace.create("先不撤回", business=scope["business_id"])
        for selected in (other, scope):
            client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    else:
        for state, account in (("logged_out", ""), ("logged_in", ACCOUNT)):
            login_status.observe(store, dict(platform="xiaohongshu", account_id=account, state=state, worker="viewer"))
    assert client.post(route, params=scope, json=withdrawal).status_code == 400
    assert listing()[0]["id"] == share["id"]
    client.post(route, params=scope, json={**withdrawal, "review": review()}).raise_for_status()
    assert not listing()


def test_scope_and_approval_are_rechecked_before_receipt(inbox):
    store, send, listing, client, route, scope, body = inbox
    prepare = {key: body[key] for key in ("account", "epoch")}
    assert client.post(route, params=scope, json={**prepare, "action": "prepare"}).json() == {
        "version": body["version"], "principal": ACCOUNT, "review": body["review"], "numbered": True}
    from plugins.operations.readiness import takeover
    takeover(store, "viewer", True)
    send(code=400)
    takeover(store, "viewer", False)
    version, policy = store.policy()
    policy["receive"]["reply"] = False
    store.configure(policy, version)
    send(code=400, version=store.policy()[0])
    assert not listing()


def test_other_topics_and_replaced_logins_do_not_receive_mobile_provenance(inbox):
    store, send, _, client, route, scope, _ = inbox
    web(store)
    send()
    row, = messages.listing(store)["items"]
    directory = Workspaces()
    second = directory.create("其他主题", business=scope["business_id"])
    other = directory.store(second["business_id"], second["topic_id"])
    assert client.get(route, params=second).json()["items"] == []
    assert "observations" not in messages.detail(other, row["id"], account_view=True)
    with store.connection() as db:
        db.execute("UPDATE directory.account_logins SET record=json_set(record,'$.state','logged_out')")
    assert client.get(route, params=scope).status_code == 400
    send(code=400, event=str(uuid.uuid4()))
