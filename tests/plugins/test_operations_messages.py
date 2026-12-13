"""Message intake, local handling, shared ownership and delivery receipts."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from plugins.operations import attention, message_actions, messages, workflow
from plugins.operations.policy import local_day
from plugins.operations.store import Store
from tests.plugins.test_operations_workspace_accounts import account_topics


def configured(store, kind, *, send=True):
    version, p = store.policy()
    p.update(
        topic="路线",
        goal="答疑",
        account_id="me",
        enabled=True,
        knowledge=["九点开放"],
        receive={"reply": kind == "reply", "dm": kind == "dm"},
        receive_reactions=False,
    )
    p["modules"]["dm"] = True
    p["allowed"][kind] = send
    version = store.configure(p, version)
    return p, version


def scan(store, kind, p, version):
    return workflow.interact(store, p, local_day(p), version, kinds=(kind,))


def test_notification_stage_never_opens_private_chats(tmp_path, monkeypatch):
    store = Store(tmp_path / "topic.db")
    p,v = configured(store, "dm", send=True)
    monkeypatch.setattr(workflow, "browser", lambda *_: pytest.fail("通知处理不能访问私信"))
    monkeypatch.setattr(workflow, "generate", lambda *_: pytest.fail("没有通知不调用模型"))
    assert "没有新的" in scan(store, "dm", p, v)
    store.manual_run_id = "manual-repeat"
    assert "没有新的" in scan(store, "dm", p, v)
    assert not store.snapshot()["actions"]


def test_legacy_private_history_is_not_in_notification_view(tmp_path, monkeypatch):
    store = Store(tmp_path / "topic.db")
    p,v = configured(store, "dm")
    messages.read_items(store,"dm","me",[{"id":"past","inbound":True,"text":"历史私信"}],auto=False,day=local_day(p))
    monkeypatch.setattr(workflow, "generate", lambda *_: pytest.fail("不能处理历史私信"))
    scan(store, "dm", p,v)
    assert messages.listing(store,account_view=True)["total"]==0
    assert messages.listing(store)["total"]==1


def test_two_topics_one_owner_and_transfer_never_sends(tmp_path):
    _, stores = account_topics(tmp_path)
    barrier = Barrier(2)
    item = {"id": "platform:42", "text": "问题"}

    def receive(store):
        barrier.wait(timeout=5)
        messages.read_items(store, "reply", "me", [item], auto=True, day="2026-11-26")

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(receive, stores))
    source, destination = sorted(stores, key=lambda s: messages.listing(s)["total"], reverse=True)
    (row,) = messages.listing(source)["items"]
    assert not messages.listing(destination)["total"]
    req = {"operation": "transfer", "revision": row["revision"], "target_topic": destination.scope["id"]}
    assert message_actions.change(source, row["id"], req) == message_actions.change(source, row["id"], req)
    for store in stores:
        assert not messages.read_items(store, "reply", "me", [item], auto=True, day="2026-11-26")
        assert not store.snapshot()["actions"]
    moved = messages.detail(destination, row["id"])
    assert moved["state"] == "manual" and moved["history"][-1]["request"]["from"] == source.scope["id"]


def empty_notifications(store,kind,payload):
    assert kind=="inbox" and payload["notification_source"] in ("reply","follow")
    return {"account_id":"me","notification_source":payload["notification_source"],"items":[]}


def test_proposal_generation_failure_can_retry_without_sending(tmp_path, monkeypatch):
    store = Store(tmp_path / "topic.db")
    p,v=configured(store,"reply")
    monkeypatch.setattr("plugins.operations.notification_intake.browser",empty_notifications)
    messages.read_items(store,"reply","me",[{"id":"r","text":"几点开门"}],auto=False,day=local_day(p))
    def offline(*_):
        raise TimeoutError("模型超时")
    monkeypatch.setattr(workflow,"generate",offline)
    with pytest.raises(TimeoutError):
        scan(store,"dm",p,v)
    assert messages.listing(store,state="flow_generate")["total"]==1
    monkeypatch.setattr(workflow,"generate",lambda *_: {"actions":["reply"],"reply":"九点开门","reason":"已有资料"})
    scan(store,"dm",p,v)
    assert messages.listing(store,state="flow_review")["total"]==1
    assert store.claim("worker") is None


def test_legacy_duplicate_never_reopens_on_scan(tmp_path):
    store = Store(tmp_path / "topic.db")
    row = {"kind": "dm", "id": "m", "account_id": "me", "text": "退款", "inbound": True}
    store.put("inbox", {**row, "state": "proposed"}, "me:dm:m")
    store.put("inbox", {**row, "state": "needs_review", "reason": "需要客服"}, "random")
    store.put("inbox", {**row, "state": "handled"}, "finished")
    store.put("inbox", {"kind": "dm", "state": "needs_review", "text": "无法匹配"}, "old")
    page = messages.listing(store)
    assert page["total"] == 2
    assert {r["state"] for r in page["items"]} == {"handled", "archived"}
    assert not messages.read_items(store, "dm", "me", [row], auto=True, day="2026-11-26")
    joined = next(r for r in page["items"] if r["state"] == "handled")
    assert len(messages.detail(store, joined["id"])["history"]) == 3


def test_take_and_send_are_mutually_exclusive(tmp_path):
    store = Store(tmp_path / "race.db")
    policy, version = configured(store, "reply")
    day = local_day(policy)
    item = {"id": "incoming", "text": "问题"}
    messages.read_items(store, "reply", "me", [item], auto=True, day=day)
    (row,) = messages.listing(store)["items"]
    barrier = Barrier(2)

    def take():
        barrier.wait(timeout=5)
        try:
            return message_actions.change(store, row["id"], {"revision": row["revision"], "operation": "take"})[
                "ok"
            ]
        except messages.Conflict:
            return False

    def send():
        barrier.wait(timeout=5)
        action = {"kind": "reply", "account_id": "me", "target": item["id"], "item": item, "text": "九点开放"}
        return bool(store.reserve_action(action, version, day))

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(take), pool.submit(send)
        taken, sent = first.result(), second.result()
    assert taken != sent
    assert messages.detail(store, row["id"])["state"] == ("working" if taken else "sending")
    assert len(store.snapshot()["actions"]) == int(sent)


def test_approved_notifications_obey_daily_quota(tmp_path,monkeypatch):
    from plugins.operations.message_review import decide, prepare_notifications
    store=Store(tmp_path/"quota.db")
    p,v=configured(store,"reply")
    p["limits"]["reply"]=1
    v=store.configure(p,v)
    messages.read_items(store,"reply","me",[{"id":k,"text":"问题"} for k in ("a","b")],auto=False,day=local_day(p))
    monkeypatch.setattr(workflow,"generate",lambda *_: {"actions":["reply"],"reply":"答复","reason":"已有资料"})
    prepare_notifications(store,p,local_day(p),v)
    first,second=messages.listing(store,state="flow_review")["items"]
    decide(store,first["id"],{"operation":"approve","revision":first["revision"]})
    first = messages.detail(store, first["id"])
    decide(store,second["id"],{"operation":"approve","revision":second["revision"]})
    second = messages.detail(store, second["id"])
    decide(store,first["id"],{"operation":"execute","revision":first["revision"]})
    with pytest.raises(ValueError,match="额度"):
        decide(store,second["id"],{"operation":"execute","revision":second["revision"]})


def test_api_filters_and_conflicts_are_scoped(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    item = {"id": "abc", "text": "你好", "inbound": True}
    messages.read_items(store, "reply", "acct", [item], auto=False, day="2026-11-26")
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    other = store.workspace.create("其他业务")
    url = "/api/plugins/operations/messages"
    with TestClient(web_server.app) as client:
        assert client.get(url, params=params).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        page = client.get(url, params={**params, "state": "attention", "source": "reply"}).json()
        assert (
            page["total"]
            == client.get("/api/plugins/operations/overview", params=params).json()["pending"]["inbox"]
            == 1
        )
        row = page["items"][0]
        assert client.get(url + "/" + row["id"], params=other).status_code == 404
        req = {"operation": "approve", "revision": row["revision"]}
        assert client.post(url + "/" + row["id"], params=params, json=req).status_code == 409
        assert client.get(url, params={**params, "state":"flow_generate"}).json()["total"]==1


def test_repeated_debug_uses_stored_notifications_without_regenerating(tmp_path,monkeypatch):
    store=Store(tmp_path/"debug.db")
    p,v=configured(store,"reply")
    p["modules"]["follow"]=True
    p["receive"]["follow"]=True
    v=store.configure(p,v)
    from devtools.operations_debug import invoke
    monkeypatch.setattr("plugins.operations.notification_intake.browser",lambda *args:pytest.fail("调试只处理已保存通知"))
    messages.read_items(store,"follow","me",[{"id":"fan","follows_me":True}],auto=False,day=local_day(p))
    messages.read_items(store,"reaction","me",[{"id":"like","text":"赞了笔记"}],auto=False,day=local_day(p))
    calls=[]
    def propose(*args):
        calls.append(args[-1]["kind"])
        return {"actions":[],"reply":"","reason":"无需操作"}
    monkeypatch.setattr(workflow,"generate",propose)
    for _ in range(2):
        assert invoke(store,"dm",p,local_day(p),v)["state"]=="completed"
    assert calls==["follow"] and messages.listing(store,state="flow_review")["total"]==1


def test_message_api_shares_reads_by_bound_account_but_keeps_handling_with_owner(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    source = Store()
    directory = source.workspace
    origin = {"business_id": source.scope["business_id"], "topic_id": source.scope["id"]}
    peer = directory.create("第二个主题", business=origin["business_id"])
    other = directory.create("独立业务")
    with directory.connection() as db:
        db.execute("UPDATE accounts SET identity='acct' WHERE id=?", (source.scope["account"],))
    messages.read_items(source, "reply", "acct", [{"id": "m", "text": "几点开门", "inbound": True}], auto=False, day="2026-11-27")
    url = "/api/plugins/operations/messages"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        page = client.get(url, params={**peer, "source": "reply", "state": "attention"}).json()
        assert page["total"] == 1
        row, = page["items"]
        path = url + "/" + row["id"]
        detail = client.get(path, params=peer).json()
        assert detail["text"] == "几点开门" and detail["owner_topic"] == source.scope["name"]
        assert detail["read_only"] and not client.get(path, params=origin).json()["read_only"]
        assert client.post(path, params=peer, json={"revision": row["revision"], "operation": "take"}).status_code == 404
        assert client.get(url, params=other).json()["total"] == 0
        assert client.get(path, params=other).status_code == 404
        with directory.connection() as db:
            db.execute("UPDATE accounts SET identity='replacement' WHERE id=?", (source.scope["account"],))
        assert client.get(path, params=peer).status_code == 404
        assert client.get(url, params=peer).json()["total"] == 0


def test_numbered_notification_pages_preserve_order_filters_and_cursor_consumers(tmp_path):
    store = Store(tmp_path / "paged.db")
    items = [{"id": str(i), "text": str(i), "platform_time_sort": 100} for i in range(27)]
    messages.read_items(store, "reply", "me", items, auto=False, day="2026-12-01")
    first = messages.listing(store, account_view=True)
    rest = messages.listing(store, before=first["next"], account_view=True)
    pages = [messages.listing(store, page=n, account_view=True) for n in (1, 2, 99)]
    assert [p["page"] for p in pages] == [1, 2, 3]
    assert all(p["total_pages"] == 3 for p in pages)
    assert [len(p["items"]) for p in pages] == [10, 10, 7]
    assert [row for p in pages for row in p["items"]] == first["items"] + rest["items"]
    empty = messages.listing(store, kind="follow", page=3, account_view=True)
    assert (empty["page"], empty["total_pages"], empty["items"]) == (1, 1, [])
