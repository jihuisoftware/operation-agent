"""XHS can render the trailing sticker as text or as an image on successive visits."""
import hashlib
import json

import pytest

from plugins.operations import message_review, messages, notification_intake
from plugins.operations.message_storage import message_id
from plugins.operations.store import Store
from tests.plugins.test_operations_workspace_accounts import account_topics


def reply(content, user="reader", note="", day="2026-12-08", platform_id=None):
    key = platform_id or json.dumps(
        [user, note, "回复了你的评论", content, "你觉得开头慢吗？"], ensure_ascii=False, separators=(",", ":")
    )
    return dict(id=key, text=content, sender_id=user, note_id=note, content=content, time_label=day)


def direct(content, *, note="", time="2026-12-23 15:52", user="reader", hint="评论了你的笔记"):
    key = json.dumps([user, note, hint, content, ""], ensure_ascii=False, separators=(",", ":"))
    return dict(id=key, text=content, content=content, sender_id=user, note_id=note, time_label=time)


def sync(store, monkeypatch, *items):
    def browser(*args):
        return dict(notification_source="reply", account_id="me", items=[dict(item) for item in items])

    monkeypatch.setattr(notification_intake, "browser", browser)
    monkeypatch.setattr(notification_intake, "resolve_account", lambda *_: "me")
    version, policy = store.policy()
    if not policy["modules"]["dm"] or not policy["enabled"]:
        policy.update(enabled=True, topic="游戏", goal="答复评论")
        policy["modules"]["dm"] = True
        policy["receive"] = {"reply": True, "follow": False, "dm": False}
        version = store.configure(policy, version)
    notification_intake.receive_locked(store, policy, version, "xiaohongshu", ("reply",))


@pytest.mark.parametrize("first,second", [("好玩", "好玩[皱眉R]"), ("好玩[皱眉R]", "好玩")])
def test_sync_reuses_one_review_across_sticker_renderings(tmp_path, monkeypatch, first, second):
    _, (store, peer) = account_topics(tmp_path)
    sync(store, monkeypatch, reply(first))
    original, = messages.listing(store)["items"]
    sync(store, monkeypatch, reply(second))
    sync(peer, monkeypatch, reply(first))
    sync(store, monkeypatch, reply(first))
    current, = messages.listing(store)["items"]
    assert current["id"] == original["id"]
    assert current["text"] == "好玩[皱眉R]"
    assert not messages.listing(peer)["items"]
    sync(store, monkeypatch, reply(second, user="other"), reply(second, note="other"),
         reply("好玩[赞R]", day="2026-12-09"), reply(first, platform_id="1"), reply(second, platform_id="2"))
    assert messages.listing(store)["total"] == 6
    sync(store, monkeypatch, reply(second))
    assert messages.listing(store)["total"] == 6


@pytest.mark.parametrize("notification", [reply, direct])
def test_approved_variant_has_one_command_and_cannot_be_approved_again(tmp_path, monkeypatch, notification):
    store = Store(tmp_path / "topic.db")
    plain, marked = notification("好玩"), notification("好玩[皱眉R]")
    monkeypatch.setattr("plugins.operations.workflow.generate", lambda *_: {
        "actions": ["reply"], "reply": "谢谢", "reason": "感谢反馈"
    })
    sync(store, monkeypatch, plain)
    row, = messages.listing(store)["items"]

    def decide(operation):
        revision = messages.detail(store, row["id"])["revision"]
        message_review.decide(store, row["id"], {"revision": revision, "operation": operation})

    decide("generate")
    sync(store, monkeypatch, marked)
    decide("approve")
    decide("execute")
    sync(store, monkeypatch, plain)
    with pytest.raises(messages.Conflict):
        decide("approve")
    assert messages.listing(store)["total"] == 1
    command = store.claim("worker")
    item = command["payload"]["item"]
    assert item["notification_key"] == plain["id"]
    assert item["notification_aliases"] == [marked["id"]]
    assert command["payload"]["target"] == row["target"]


def test_preexisting_pending_pair_keeps_both_keys_and_one_approval(tmp_path, monkeypatch):
    directory, (store, _) = account_topics(tmp_path)
    messages.initialize(store)
    keys = []
    with directory.connection() as db:
        db.execute("DROP INDEX IF EXISTS inbound_reply_sender")
        for text in ("好玩", "好玩[皱眉R]"):
            item = reply(text)
            key = item["id"]
            keys.append(key)
            target = "notification:" + hashlib.sha256(key.encode()).hexdigest()
            item.update(id=target, notification_key=key, platform_time="约 2026-12-08")
            slot = store.scope["account"]
            db.execute(
                "INSERT INTO inbound_messages(id,slot,account,kind,target,topic,status,item,created,updated,history) "
                "VALUES (?,?,?,'reply',?,?,'review_pending',?,?,?,?)",
                (message_id(slot, "me", "reply", target), slot, "me", target, store.scope["id"],
                 json.dumps(item), "2026-12-12", "2026-12-12", '[{"event":"proposal","reply":"你好"}]'),
            )
            db.execute("INSERT INTO account_claims VALUES (?, 'reply', ?, ?, '')", (slot, target, store.scope["id"]))
    row, = messages.listing(store, state="flow_review")["items"]
    assert messages.detail(store, row["id"])["proposal"]["reply"] == "你好"
    # A still-running older client can save the same variant before its next restart.
    with directory.connection() as db:
        db.execute("DROP INDEX inbound_reply_sender")
        db.execute(
            "INSERT INTO inbound_messages(id,slot,account,kind,target,topic,status,item,created,updated) "
            "VALUES (?,?,?,'reply',?,?,'manual',?,?,?)",
            (message_id(slot, "me", "reply", target), slot, "me", target, store.scope["id"],
             json.dumps(item), "2026-12-15", "2026-12-15"),
        )
    sync(store, monkeypatch, reply("好玩"))
    with directory.connection() as db:
        remaining, = db.execute("SELECT item FROM inbound_messages")
        stored = json.loads(remaining["item"])
        assert {stored["notification_key"], *stored["notification_aliases"]} == set(keys)
        assert db.execute("SELECT count(*) FROM account_claims").fetchone()[0] == 1


@pytest.mark.parametrize("first,second", [("很好玩[偷笑R]", "很好玩"), ("很好玩", "很好玩[偷笑R]")])
def test_direct_note_comment_without_quote_keeps_one_pending_review(tmp_path, monkeypatch, first, second):
    directory, (store, _) = account_topics(tmp_path)
    sync(store, monkeypatch, direct(first))
    original, = messages.listing(store)["items"]
    sync(store, monkeypatch, direct(second))
    sync(store, monkeypatch, direct(first))
    sync(store, monkeypatch, direct(second, time="2026-12-23"))
    row, = messages.listing(store)["items"]
    assert row["id"] == original["id"] and row["text"] == "很好玩[偷笑R]"
    with directory.connection() as db:
        item = json.loads(db.execute("SELECT item FROM inbound_messages WHERE id=?", (row["id"],)).fetchone()[0])
        assert item["notification_aliases"] == [direct(second)["id"]]
        assert db.execute("SELECT count(*) FROM account_claims WHERE kind='reply'").fetchone()[0] == 1


@pytest.mark.parametrize("left,right", [
    ({"note": "a"}, {"note": "b"}),
    ({}, {"time": "2026-12-23 15:53"}),
    ({"time": "2026-12-23"}, {"time": "2026-12-23"}),
    ({"time": ""}, {"time": ""}),
    ({}, {"user": "other"}),
    ({"hint": "回复了你的评论"}, {"hint": "回复了你的评论"}),
])
def test_direct_comments_need_matching_identity_and_time(tmp_path, monkeypatch, left, right):
    store = Store(tmp_path / "topic.db")
    sync(store, monkeypatch, direct("很好玩", **left))
    sync(store, monkeypatch, direct("很好玩[偷笑R]", **right))
    assert messages.listing(store)["total"] == 2


def test_distinct_direct_reactions_do_not_absorb_an_ambiguous_plain_comment(tmp_path, monkeypatch):
    store = Store(tmp_path / "topic.db")
    sync(store, monkeypatch, direct("好玩[赞R]", note="post"), direct("好玩[偷笑R]", note="post"))
    sync(store, monkeypatch, direct("好玩", note="post"))
    assert messages.listing(store)["total"] == 3


def test_upgrade_existing_sender_index_merges_only_pending_direct_comments(tmp_path, monkeypatch):
    directory, (store, _) = account_topics(tmp_path)
    messages.initialize(store)
    with directory.connection() as db:
        db.execute("DELETE FROM inbound_follow_import WHERE version>1")
        slot = store.scope["account"]
        for item in notification_intake._normalize("reply", [direct("很好玩"), direct("很好玩[偷笑R]")]):
            target = item["id"]
            db.execute(
                "INSERT INTO inbound_messages(id,slot,account,kind,target,topic,status,item,created,updated,history) "
                "VALUES (?,?,?,'reply',?,?,'review_pending',?,?,?,?)",
                (message_id(slot, "me", "reply", target), slot, "me", target, store.scope["id"],
                 json.dumps(item), "2026-12-23", "2026-12-23", '[{"event":"proposal","reply":"谢谢"}]'),
            )
            db.execute("INSERT INTO account_claims VALUES (?, 'reply', ?, ?, '')", (slot, target, store.scope["id"]))
    original, = messages.listing(store, state="flow_review")["items"]
    sync(store, monkeypatch, direct("很好玩[偷笑R]"))
    current, = messages.listing(store)["items"]
    assert current["id"] == original["id"] and current["text"] == "很好玩[偷笑R]"
    detail = messages.detail(store, current["id"])
    assert detail["proposal"]["reply"] == "谢谢"
    assert [entry["event"] for entry in detail["history"]].count("merged") == 1
    with directory.connection() as db:
        assert db.execute("SELECT count(*) FROM account_claims WHERE kind='reply'").fetchone()[0] == 1
    assert not store.snapshot()["actions"]
