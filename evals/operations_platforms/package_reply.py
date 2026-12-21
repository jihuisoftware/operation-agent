"""Prepare one synthetic incoming comment and verify the packaged desktop's final state."""
import json

from package_upgrade import enforce


def seed(store):
    from unittest.mock import patch
    from plugins.operations import login_status, message_review, messages, workflow
    from plugins.operations.notification_intake import _normalize
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="公开评论", goal="离线核对", account_id="fixture",
                  receive={"reply": True, "dm": False, "follow": False})
    policy["modules"]["dm"] = True
    policy["allowed"]["reply"] = True
    store.configure(policy, version)
    store.claim("fixture-seed", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", account_id="fixture", state="logged_in", worker="fixture-seed"))
    item = dict(id="comment1", comment_id="comment1", note_id="post1", sender_id="user",
                text="访客 · 评论了你的笔记 · 可以介绍一下吗", content="可以介绍一下吗")
    messages.read_items(store, "reply", "fixture", _normalize("reply", [item]), auto=False, day=local_day(policy))
    row, = messages.listing(store)["items"]
    with patch.object(workflow, "generate", return_value=dict(actions=["reply"], reply="演示答复", reason="合成通知")):
        message_review.decide(store, row["id"], dict(operation="generate", revision=row["revision"]))
    enforce(messages.detail(store, row["id"])["state"] == "review_pending", "合成回复须先等待人工审核")


def verify(store):
    from plugins.operations import messages

    row, = messages.listing(store)["items"]
    detail = messages.detail(store, row["id"])
    enforce(detail["state"] == "handled" and not detail["reply"], "未完成回复核对，或错误保留了原方案")
    events = detail["history"]
    enforce([entry["event"] for entry in events] == [
        "proposal", "approved", "phone_assigned", "phone_preview", "phone_preview", "phone_edited", "phone_reply_verified"
    ], "审核、接手或核对顺序不符")
    enforce(events[4].get("displayed") is True, "缺少手机显示回执")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits UNION ALL "
                               "SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone(), "出现平台写入或回复扣次")
        check, = db.execute("SELECT id,payload,result FROM commands WHERE kind!='account'").fetchall()
        payload, result = json.loads(check["payload"]), json.loads(check["result"])
        enforce(payload["verify_only"] is True and not payload["proposal"]["reply"]
                and result.get("edited_match") == check["id"] and result.get("submitted") is False, "只读核验不完整")
        enforce("editedReply426" not in str([detail, payload, result]), "实际回复原文进入业务记录")
    print("packaged inbox: approval, assignment, display and edited reply verified, zero write permits or charges")
