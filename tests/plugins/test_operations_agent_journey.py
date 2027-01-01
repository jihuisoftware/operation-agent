"""An isolated operator journey. Only web and model transports are replaced by local responses."""
from datetime import UTC, datetime
import json
from types import SimpleNamespace

import pytest

from plugins.operations import (
    content_release, login_status, outcomes, publication_measurements, publication_plan,
    review_queue, run_receipts, topic_feedback, topics, workflow, writing_preferences,
)
from plugins.operations.store import Store
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.operations_support import approve_due, approved_image, organized_response, record_agent_requests
from tests.plugins.test_operations_collection_agent import scenario
from tests.plugins.test_operations_creative_brief import configure
from tests.plugins.test_operations_creative_evidence import accepted
from tests.plugins.test_operations_publication_measurements import reading
from tests.plugins.test_operations_topic_feedback import choice
from tests.plugins.test_operations_turn_receipts import TOOLS


def stage(store, day, name, slot):
    version, policy = store.policy()
    run = store.start_run(day, name, "manual:" + slot, version)
    assert run
    task = {"research": workflow.research, "organize": workflow.organize,
            "topics": workflow.topics, "content": workflow.produce}[name]
    result = task(store, policy, day, version)
    state, detail = outcomes.describe(name, result)
    store.finish_run(run, state, detail, result=result)
    assert state == "completed", detail
    return run


def candidate(key, title, scene, need, decision):
    return dict(title=title, source_ids=[key], scene=scene, focus=title, intent="记录本人整理厨房的一次变化",
                need=need, sharing=dict(decision=decision, detail="收好后才发现门能打开了", reason="一个能看见的细节"))


def produce(tmp_path, patch):
    _, policy, day, queries, reads = scenario(tmp_path, patch)
    (tmp_path / "config.yaml").write_text("{}")
    store = Store()
    policy.update(image_mode="basic", account_id="me", manual_confirmation=True)
    policy["modules"].update(organize=True, topics=True, content=True, publish=True)
    policy["allowed"]["publish"] = False
    store.configure(policy, 0)
    store.claim("web", busy=True)
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
    configure(store, "auto")
    sequence = []
    selected = []

    def auxiliary(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        if data.get("task") == "organize_sources":
            result = organized_response(data)
        else:
            assert "content" in data
            assert data["content"]["source_ids"] == selected
            result = accepted()
        return SimpleNamespace(usage={"total_tokens": 12},
                               choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

    def reply(data):
        if data.get("writing_stage"):
            assert data["writing_stage"] == "writing_draft"
            assert data["selected_topic"]["creative_brief"]["observation"] == "收好袋子以后柜门能打开。"
            assert [row["id"] for row in data["sources"]] == selected
            return dict(title="柜门终于能打开了", body="袋子往旁边挪，柜门开了。", source_ids=selected)
        if "recent_content" in data:
            key = data["sources"][0]["id"]
            selected[:] = [key]
            sequence.append(data)
            return dict(topics=[candidate(key, "柜门旁的袋子", "日常记录", "实拍", "可写"),
                                candidate(key, "袋子收在哪里", "互动求助", "无需补充", "可写"),
                                candidate(key, "厨房收纳清单", "互动求助", "无需补充", "待本人判断"),
                                candidate(key, "换个名字再说一次", "互动求助", "无需补充", "本轮跳过")])
        if "items" in data:
            return {"plan": "核对厨房空间", "scores": [[2, 95], [3, 86]]}
        return "ops_collect_search", {"index": 1}

    patch.setattr("agent.auxiliary_client.call_llm", auxiliary)
    sent = record_agent_requests(patch, reply, expected_tools=lambda _: TOOLS if len(sent) >= 2 else {"ops_collect_search"})
    runs = {s: stage(store, day, s, "journey") for s in ("research", "organize", "topics")}
    assert queries and all("厨房" in query for query in queries) and len(reads) == 2
    assert len(store.objects("source")) == 1 and len(sequence) == 1
    before = topics.catalog(store)
    runs["reuse"] = stage(store, day, "topics", "reopen")
    assert len(sequence) == 1 and topics.catalog(store)["brief_id"] == before["brief_id"]
    image = approved_image(store)
    index = next(i for i, row in enumerate(before["candidates"]) if row["title"] == "柜门旁的袋子")
    locked = topics.select(store, dict(candidate_index=index, version=before["version"], brief_id=before["brief_id"],
                          creative_stamp=before["creative_stamp"], creative=dict(asset_id=image,
                          confirmed=True, observation="收好袋子以后柜门能打开。")))
    runs["content"] = stage(store, day, "content", "journey")
    assert len(sent) == 4
    post, = store.objects("content")
    assert post["source_ids"] == selected and post["asset_ids"] == [image]
    assert post["selected_topic"]["id"] == locked["id"] and post["require_operator_release"]
    assert not store.objects("content_release")
    return store, day, runs, post, sequence


@pytest.fixture
def journey(tmp_path, monkeypatch):
    return produce(tmp_path, monkeypatch)


def test_agent_handoffs_preserve_actual_outputs_and_distinguish_reuse(journey):
    store, day, runs, post, _ = journey
    runs["same"] = stage(store, day, "content", "same")
    info = {key: run_receipts.read(store, run)["run"] for key, run in runs.items()}
    assert info["research"]["output"]["counts"]["new"] == 1
    assert info["organize"]["output"]["counts"]["usable"] == 1
    assert [row["role"] for row in info["topics"]["turns"]] == ["topics"]
    for name in ("topics", "reuse"):
        counts = info[name]["output"]["counts"]
        assert counts["candidates"] == 4 and counts["sources"] == 1
        assert counts["reused"] == (4 if name == "reuse" else 0)
        assert [counts[k] for k in ("writable", "needs_material", "needs_judgment", "skipped")] == [1, 1, 1, 1]
    assert not info["reuse"]["turns"]
    assert info["content"]["output"]["counts"]["generated"] == 1
    assert info["content"]["output"]["counts"]["ready"] == 1
    with store.connection() as db:
        detail = db.execute("SELECT detail FROM runs WHERE id=?", (runs["content"],)).fetchone()[0]
        assert "等待人工审核" in detail
    assert [turn["phase"] for turn in info["content"]["turns"]] == ["writing_draft"]
    assert info["same"]["output"]["counts"]["reused"] == 1
    assert info["same"]["output"]["counts"]["generated"] == 0
    assert len(store.objects("content")) == 1 and not store.objects("content_release")
    for receipt in info.values():
        assert post["body"] not in str(receipt["output"]) and "example.org" not in str(receipt["output"])
    old = store.start_run(day, "topics", "manual:old", store.policy()[0])
    key = post["selected_topic"]["brief_id"]
    store.event("topics_reused", dict(day=day, brief_id=key, reused_from=key, applied_signature="wrong",
                                      input_signature="a" * 64))
    store.finish_run(old, "completed", "复用选题")
    assert run_receipts.read(store, old)["run"]["output"] is None


def dispatch(store, monkeypatch):
    original = store.command
    queued = []

    def consume(key):
        command = writes.poll(store)["command"]
        assert command and command["id"] == key and command["kind"] == "publish"
        queued.append(command)
        writes.grant(store, command)
        store.acknowledge(key, "web", dict(state="submitted", submitted=True, url=writes.REFERENCE["url"],
                          evidence="合成页面已提交", publication=dict(execution="submitted", platform="unknown", content="unknown")),
                          write_attempt=command["write_attempt"])
        return original(key)

    monkeypatch.setattr(store, "command", consume)
    assert publication_plan.publish_due(store, datetime.now(UTC))
    assert len(queued) == 1
    return original(queued[0]["id"])["action_id"]


def test_one_approval_and_read_only_verification_close_the_feedback_loop(journey, monkeypatch):
    store, day, _, post, inputs = journey
    assert not publication_plan.publish_due(store, datetime.now(UTC))
    approve_due(store, post["id"])
    action = dispatch(store, monkeypatch)
    assert not topic_feedback.catalog(store)["items"]
    assert not publication_plan.publish_due(store, datetime.now(UTC))
    current = Store()
    verify = writes.poll(current)["command"]
    assert verify["kind"] == "verify" and verify["payload"]["verification_action_id"] == action
    assert not verify.get("write_attempt")
    partial = dict(state="submitted", evidence="已定位作品，还没有核实配图",
                   publication=dict(execution="verified", platform="published", content="incomplete"), **writes.REFERENCE)
    current.acknowledge(verify["id"], "web", partial, read_attempt=verify.get("read_attempt"))
    assert not topic_feedback.catalog(current)["items"]
    assert not publication_plan.publish_due(current, datetime.now(UTC))
    _finish_verification(current, action, post)
    view = publication_measurements.catalog(current, action)
    entry = reading(view, value=2)
    assert publication_measurements.save(current, action, entry)["state"] == "saved"
    assert publication_measurements.save(current, action, entry)["state"] == "recorded"
    published, = topic_feedback.catalog(current)["items"]
    assert published["metrics"][0]["value"] == 2
    topic_feedback.change(current, choice(published, "reframe"))
    sample, = writing_preferences.catalog(current, "xiaohongshu")["outcomes"]["items"]
    assert sample["verified"] and sample["adopted"] and sample["direction"] == "换个角度"
    stage(current, day, "topics", "after_verification")
    assert len(inputs) == 2 and "换个角度" in str(inputs[-1]["recent_content"])
    assert topics.catalog(current)["selected"]["id"] == post["selected_topic"]["id"]


def _finish_verification(current, action, post):
    check = review_queue.request_check(current, action)
    verify = writes.poll(current)["command"]
    assert verify["id"] == check["command_id"] and verify["kind"] == "verify" and not verify.get("write_attempt")
    matched = dict(state="submitted", evidence="原作品、账号、正文和图片顺序一致",
                   publication=dict(execution="verified", platform="published", content="matched"), **writes.REFERENCE)
    current.acknowledge(verify["id"], "web", matched, read_attempt=verify.get("read_attempt"))
    with current.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id=?", (action,)).fetchone()[0] == "published"
        assert content_release.load(db, post["id"])["state"] == "published"
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1
    assert not publication_plan.publish_due(current, datetime.now(UTC))
