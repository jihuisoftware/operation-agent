"""Operator directions about a confirmed post are preferences, never article evidence."""
from copy import deepcopy
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, topics, workflow
from plugins.operations.outcomes import StageSkipped
from plugins.operations.policy import DEFAULT, local_day
from plugins.operations.workspaces import Workspaces
from tests.plugins.operations_support import prepare_materials, record_agent_requests
from tests.plugins.test_operations_topic_agent import TOOLS
from tests.plugins.test_operations_topics import source


def publish(store, key="post", *, account="me", state="published", **extra):
    article = {"id": key, "title": "旧作" + key, "body": "不应作为反馈发送的旧稿正文", **extra}
    data = {"account_id": account, "target": key, "content": article}
    with store.connection() as db:
        db.execute("INSERT INTO actions VALUES (?,?,1,'publish',?,?,?,?,?)",
                   (key, local_day(store.policy()[1]), key, state, json.dumps(data), "{}", "2026-12-23T07:00:00Z"))


@pytest.fixture
def ready(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Workspaces().store()
    policy = deepcopy(DEFAULT)
    policy.update(topic="小户型收纳", goal="根据实测资料策划", enabled=True, account_id="me")
    policy["modules"].update(research=True, organize=True, topics=True)
    store.configure(policy, 0)
    store.claim("web", busy=True)
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
    day = local_day(policy)
    source(store, day)
    prepare_materials(store, policy, day, monkeypatch)
    publish(store)
    return store, policy, day


def choice(row, direction="extend"):
    return {"key": row["key"], "revision": row["revision"], "direction": direction}


def test_post_feedback_is_owned_idempotent_and_revocable_over_the_private_api(ready):
    from hermes_cli import web_server

    store, _, _ = ready
    publish(store, "foreign", account="another")
    publish(store, "uncertain", state="submitted")
    publish(store, "debug", debug_id="sample")
    publish(store, "internal", analysis_context={"private": True})
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = "/api/plugins/operations/topics/feedback"
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get(path, params=scope)
        assert response.status_code == 200
        row, = response.json()["items"]
        assert row["title"] == "旧作post" and not row["direction"]
        assert row["origin"] == {**scope, "action_id": "post"}
        assert "旧稿正文" not in response.text and "account_id" not in response.text
        other = store.workspace.create("同账号", business=scope["business_id"])
        wrong = {**scope, "topic_id": other["topic_id"]}
        assert client.post(path, params=wrong, json=choice(row)).status_code == 409
        assert client.post(path, params=scope, json=choice(row, "publish")).status_code == 400
        saved = client.post(path, params=scope, json=choice(row)).json()
        assert saved["items"][0]["direction"] == "extend"
        assert client.post(path, params=scope, json=choice(row)).json() == saved
        assert client.post(path, params=scope, json=choice(row, "avoid")).status_code == 409
        revoked = client.post(path, params=scope, json=choice(saved["items"][0], "")).json()
        assert revoked["items"][0]["direction"] == ""
        assert client.post(path, params=scope, json=choice(row)).status_code == 409
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM commands").fetchone()
            assert not db.execute("SELECT 1 FROM objects WHERE kind='topic_selection'").fetchone()

def test_directions_go_to_the_topic_turn_never_replace_sources_and_retire_on_withdrawal(ready, monkeypatch):
    from plugins.operations import overview, topic_runs, topic_feedback as feedback

    store, policy, day = ready
    first = feedback.catalog(store)["items"][0]
    seen = []

    def reply(data):
        seen.append(data["recent_content"][0])
        return {"topics": [{"title": "抽屉收纳步骤", "source_ids": ["source"]},
                           {"title": "旧稿不能作为来源", "source_ids": ["post"]}],
                "publication_feedback": [["model-invented", 1]]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    workflow.topics(store, policy, day, 1)
    assert "next_topic" not in seen[0]
    saved = feedback.change(store, choice(first))["items"][0]
    run = topic_runs.run(store, dict(version=1, request_id="fresh", force=False))
    assert run["state"] == "completed", run
    assert overview.overview(store)["counts"]["topics"] == 1
    assert len(requests) == 2 and seen[1]["next_topic"] == "继续深挖"
    assert "body" not in seen[1] and first["key"] not in str(requests)
    assert "复用" in workflow.topics(store, policy, day, 1) and len(requests) == 2
    batch = topics.catalog(store)
    assert batch["feedback_versions"] == {saved["key"]: saved["revision"]}
    assert [c["title"] for c in batch["candidates"]] == ["抽屉收纳步骤"]
    selected = topics.select(store, {"version": 1, "brief_id": batch["brief_id"], "candidate_index": 0})
    feedback.change(store, choice(saved, ""))
    retired = topics.catalog(store)
    assert retired["feedback_stale"] and not retired["candidates"]
    assert overview.overview(store)["counts"]["topics"] == 0
    with store.connection() as db:
        counts = db.execute("SELECT counts FROM run_outputs WHERE run_id=?", (run["run_id"],)).fetchone()
        assert json.loads(counts[0]) == {"sources": 1, "candidates": 1, "reused": 0}
    assert topics.production_topic(store, policy, day)["id"] == selected["id"]
    with pytest.raises(ValueError, match="候选选题已变化"):
        topics.select(store, {"version": 1, "brief_id": batch["brief_id"], "candidate_index": 0})
    assert "复用" in workflow.topics(store, policy, day, 1)
    assert len(requests) == 2 and not topics.catalog(store)["feedback_versions"]


@pytest.mark.parametrize("during_tool", [True, False])
def test_withdrawal_during_generation_discards_the_turn_and_blocks_followup(ready, monkeypatch, during_tool):
    from plugins.operations import topic_feedback as feedback

    store, policy, day = ready
    saved = feedback.change(store, choice(feedback.catalog(store)["items"][0], "avoid"))["items"][0]

    def reply(data):
        assert data["recent_content"][0]["next_topic"] == "减少同类"
        feedback.change(store, choice(saved, ""))
        if during_tool:
            return "ops_source_read", {"id": "source", "query": "原始"}
        return {"topics": [{"title": "过时建议", "source_ids": ["source"]}],
                "summaries": [{"source_id": "source", "summary": "不应写入"}]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="选题反馈"):
        workflow.topics(store, policy, day, 1)
    assert len(requests) == 1 and not store.objects("brief")
    assert store.objects("source")[0].get("summary") != "不应写入"

def test_public_readings_match_both_manuscript_and_external_identity_and_stay_on_device(ready, monkeypatch):
    from plugins.operations import service, topic_feedback as feedback

    store, policy, day = ready
    note = "a" * 24
    with store.connection() as db:
        db.execute("UPDATE actions SET result=json_object('note_id',?) WHERE id='post'", (note,))

    def add(key, value, **custom):
        row = dict(id=key, name="咨询", unit="次", definition="仅供本地查看的口径", source="内部登记人",
                   platform="xiaohongshu", account_id="me", content_id="post", day=day,
                   observed_at=day + "T13:00:00Z", window_hours=24, value=value, publication_id=note)
        service.add_record(store, "metric", {**row, **custom})

    add("earlier", 4, observed_at=day + "T11:00:00Z")
    add("latest", 0, publication_id="https://www.xiaohongshu.com/explore/" + note)
    add("wrong-account", 500, account_id="elsewhere")
    add("wrong-post", 500, publication_id="b" * 24)
    add("wrong-content", 500, content_id="other")
    add("wrong-platform", 500, platform="weibo")
    add("private", 500, visibility="private")
    add("debug", 500, debug_id="scenario")
    add("unknown", None, name="收藏")
    add("first", 9, window_hours=48)
    add("second", 4, window_hours=48)

    article, = feedback.catalog(store)["items"]
    readings = {(m["name"], m["window_hours"]): m for m in article["metrics"]}
    assert len(readings) == 3 and set(readings) == {("咨询", 24), ("咨询", 48), ("收藏", 24)}
    assert readings["咨询", 24]["value"] == 0 and not readings["咨询", 24]["conflict"]
    assert readings["咨询", 48]["value"] is None and readings["咨询", 48]["conflict"]
    assert readings["收藏", 24]["value"] is None and not readings["收藏", 24]["conflict"]
    assert "内部登记人" not in str(article) and note not in str(article)
    feedback.change(store, choice(article, "reframe"))
    requests = record_agent_requests(monkeypatch, lambda _: {
        "topics": [{"title": "窄厨房的动线", "source_ids": ["source"]}]
    }, expected_tools=TOOLS)
    workflow.topics(store, policy, day, 1)
    assert "换个角度" in str(requests) and "仅供本地查看的口径" not in str(requests)
    add("corrected", 3, window_hours=48, observed_at=day + "T14:00:00Z")
    updated, = feedback.catalog(store)["items"]
    assert next(m for m in updated["metrics"] if m["window_hours"] == 48)["value"] == 3
    assert "复用" in workflow.topics(store, policy, day, 1)
    assert len(requests) == 1


def test_withdrawal_in_final_save_transaction_cannot_be_undone_by_partial_recovery(ready, monkeypatch):
    from plugins.operations import topic_feedback as feedback
    from plugins.operations.model_errors import ModelServiceUnavailable

    store, policy, day = ready
    saved = feedback.change(store, choice(feedback.catalog(store)["items"][0]))["items"][0]
    proposal = {"topics": [{"title": "窄厨房的动线", "source_ids": ["source"]}]}
    monkeypatch.setattr(topics, "generate", lambda *args, **kwargs: deepcopy(proposal))
    topics.generate_topics(store, policy, day, 1)
    old = topics.catalog(store)["brief_id"]
    save = topics.save_brief

    def retract_then_save(*args, **kwargs):
        feedback.change(store, choice(saved, ""))
        return save(*args, **kwargs)

    monkeypatch.setattr(topics, "save_brief", retract_then_save)
    with pytest.raises(StageSkipped, match="选题反馈"):
        topics.generate_topics(store, policy, day, 1, force=True)
    assert topics.catalog(store)["brief_id"] == old
    with pytest.raises(StageSkipped, match="选题反馈"):
        topics.production_topic(store, policy, day)

    def unavailable(*args, **kwargs):
        raise ModelServiceUnavailable("模型未连接")

    monkeypatch.setattr(topics, "generate", unavailable)
    with pytest.raises(ModelServiceUnavailable):
        topics.generate_topics(store, policy, day, 1, force=True)
    assert len(store.objects("brief")) == 1
    assert not topics.catalog(store)["candidates"]

def test_logout_and_changed_source_post_cannot_inherit_a_previous_direction(ready):
    from plugins.operations import topic_feedback as feedback
    from plugins.operations.writing_drafts import DraftConflict

    store, _, _ = ready
    intent = choice(feedback.catalog(store)["items"][0])
    saved = feedback.change(store, intent)["items"][0]
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_out"))
    assert not feedback.catalog(store)["items"]
    with pytest.raises(DraftConflict):
        feedback.change(store, choice(saved, "avoid"))
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
    assert feedback.catalog(store)["items"] == [saved]
    with store.connection() as db:
        db.execute("UPDATE actions SET data=json_set(data,'$.content.body','不同版本') WHERE id='post'")
    replacement, = feedback.catalog(store)["items"]
    assert replacement["key"] != saved["key"] and not replacement["direction"]
    with pytest.raises(DraftConflict):
        feedback.change(store, intent)
