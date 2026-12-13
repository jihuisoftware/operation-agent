"""Simple setup must not grant publishing rights or silently relax approval."""

import pytest
from plugins.operations import (
    automatic_review,
    business_folders,
    message_review,
    messages,
    operator_memory,
    review_policy,
)
from plugins.operations.policy import local_day, validate_policy
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_business_folders import new


def test_one_sentence_setup_is_inactive_and_replay_safe(tmp_path):
    directory = Workspaces()
    body = new(
        tmp_path / "coffee",
        name="社区咖啡店",
        introduction="我开了一家社区咖啡店，想吸引附近的上班族",
        audience="附近的上班族",
        keywords=["社区咖啡店", "咖啡"],
    )
    ids = business_folders.create(directory, body)
    assert business_folders.create(directory, body) == ids
    _, plan = directory.store(ids["business_id"], ids["topic_id"]).policy()
    assert plan["goal"] == body["introduction"] and plan["audience"] == body["audience"]
    assert plan["keywords"] == body["keywords"] and not plan["enabled"]
    assert plan["modules"]["content"] and not any(
        plan["modules"][k] for k in ("publish", "dm", "follow", "comments")
    )
    assert not any(plan["allowed"].values())
    with pytest.raises(ValueError):
        business_folders.create(directory, {**body, "introduction": "变更"})


def test_human_mode_blocks_automatic_review_and_previously_authorized_faq(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="选豆",
        goal="给新手建议",
        manual_confirmation=True,
        receive={"reply": True, "dm": False, "follow": False},
    )
    policy["modules"].update(dm=True, publish=True, content=True)
    policy["allowed"]["reply"] = True
    version = store.configure(policy, version)
    review_policy.update(
        store, {"mode": "automatic", "threshold": 85, "expected_revision": 0}
    )
    key = store.put("content", dict(title="选豆", review_policy_revision=1))
    assert automatic_review.after_production(store, {"content_id": key}) == {
        "content_id": key
    }
    with directory.connection() as db:
        db.execute("UPDATE accounts SET identity='me'")
    item = {"id": "u1", "text": "可以带狗吗", "content": "可以带狗吗"}
    day = local_day(policy)
    messages.read_items(store, "reply", "me", [item], auto=False, day=day)
    operator_memory.author(
        store,
        {
            "epoch": store.scope["run_epoch"],
            "category": "行业知识",
            "statement": "可以呀",
            "question": item["content"],
        },
    )
    message_review.prepare_notifications(store, policy, day, version)
    assert messages.listing(store)["items"][0]["state"] == "review_pending"
    with pytest.raises(ValueError):
        validate_policy({**policy, "manual_confirmation": "false"})
