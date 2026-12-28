"""A reviewed candidate can seed an exercise without selecting the production topic."""
from contextlib import contextmanager

import pytest
from starlette.testclient import TestClient

from plugins.operations import model, organization, research, topic_feedback, topics, workflow
from plugins.operations.policy import local_day
from tests.plugins import test_operations_training as training
from tests.plugins import test_operations_training_selection as picks
from tests.plugins.operations_support import approved_image, prepare_materials, record_agent_requests
from tests.plugins.test_operations_topic_agent import TOOLS
from tests.plugins.test_operations_topic_feedback import choice, publish
from tests.plugins.test_operations_topics import source

room = training.room
TITLE = "从厨房抽屉开始整理"


def setup(store, monkeypatch, *, count=2, feedback=False, agent=False):
    version, policy = store.policy()
    policy.update(topic="厨房收纳", goal="分享实测方法", enabled=True)
    policy["modules"].update(research=True, topics=True, organize=True, content=True)
    store.configure(policy, version)
    day = local_day(policy)
    source(store, day)
    for i in range(1, count):
        picks.material(store, f"other-{i}", day=day, title=f"厨房记录{i}", text=f"另一篇厨房资料{i}。" * 55)
    prepare_materials(store, policy, day, monkeypatch)
    ids = ["source", *(f"other-{i}" for i in range(1, count))]
    candidate = dict(title=TITLE, source_ids=ids, reason="候选依据只供核对")
    if agent:
        turns = record_agent_requests(monkeypatch, lambda _: {"topics": [candidate]}, expected_tools=TOOLS)
        workflow.topics(store, policy, day, store.policy()[0])
        assert len(turns) == 1
        return topics.catalog(store)["brief_id"]
    sources, evidence = organization.production_evidence(store, policy, day)
    result = dict(topics=[candidate],
                  organized_evidence=evidence, organization_ids=[r["organization_id"] for r in evidence])
    if feedback:
        from plugins.operations import login_status
        store.claim("web", busy=True)
        login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
        publish(store, "prior")
        item = topic_feedback.catalog(store)["items"][0]
        saved = topic_feedback.change(store, choice(item))["items"][0]
        result["publication_feedback"] = [[saved["key"], saved["revision"]]]
    return research.save_brief(store, day, result, sources, scope_topic=policy["topic"], version=store.policy()[0])


@contextmanager
def client(store):
    from hermes_cli import web_server
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    with TestClient(web_server.app) as http:
        assert http.post(picks.API + "/topics/training", params=scope, json={}).status_code in (401, 403)
        http.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def call(path="/topics", body=None, status=200, target=None):
            response = http.request("GET" if body is None else "POST", picks.API + path, params=target or scope, json=body)
            assert response.status_code == status, response.text
            return response.json()

        yield call


def request(trial, rows, platform=picks.SITE):
    return dict(platform=platform, proposal=trial, selection=[dict(id=row["id"], ticket=row["ticket"]) for row in rows])


def start(catalog):
    command = picks.submit_body(catalog, catalog["selection"])
    return dict(command, action="topic_trial", proposal=catalog["proposal"]["reference"], seed=catalog["proposal"]["title"])


def test_exact_older_candidate_sources_reach_training_then_independent_review_once(tmp_path, monkeypatch):
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Workspaces().store()
    brief = setup(store, monkeypatch, agent=True)
    calls = []

    def exercise(_store, policy, day, instruction, data, **options):
        assert options["manual"] and options["evidence_only"]
        calls.append(data)
        return {"versions": [{"title": "厨房笔记", "body": "先整理日常使用的抽屉。"}]}

    monkeypatch.setattr(model, "generate", exercise)
    topics.select(store, {"version": store.policy()[0], "title": "保持正式选题"})
    selected = topics.catalog(store)["selected"]
    for i in range(102):
        picks.material(store, f"recent-{i}", title="未选择的资料")
    with client(store) as call:
        menu = call()
        row, = menu["candidates"]
        trial = row["trial"]
        assert trial["brief_id"] == brief
        assert "原始资料" not in str(menu)
        preview = call("/topics/training", trial)
        assert preview["title"] == TITLE
        assert [r["id"] for r in preview["items"]] == ["source", "other-1"]
        original = preview["items"][0]
        assert original["site"] == "example.org" and original["shortened"] and len(original["excerpt"]) == 1600
        assert "未选择的资料" not in str(preview)
        data = call("/writing-training/selection", request(trial, [original]))
        assert data["proposal"] == {"title": TITLE, "reference": trial}
        assert data["selection"][0]["excerpt"] == original["excerpt"]
        assert not calls and not store.objects("writing_training")
        command = start(data)
        result = call("/writing-training", command)
        assert call("/writing-training", command)["selected"] == result["selected"]
        assert len(calls) == 1 and calls[0]["任务"] == TITLE
        assert [s["正文节选"] for s in calls[0]["资料"]] == [original["excerpt"]]
        assert all(word not in str(calls) for word in (trial["review"], original["ticket"], "另一篇厨房资料", "候选依据只供核对"))
        assert not store.objects("content") and not store.objects("source_pin")
        assert call()["selected"] == selected
    training.act(store, "submit", version_id=result["selected"], cover=approved_image(store), confirmed=True)
    manuscript, = store.objects("content")
    assert manuscript["source_ids"] == ["source"] and manuscript["state"] == "pending_review"
    assert manuscript["require_operator_release"] and not store.objects("content_release")
    assert topics.catalog(store)["selected"] == selected


def test_topic_preview_rejects_injected_materials_and_rechecks_the_whole_candidate(room, monkeypatch):
    store, calls = room
    setup(store, monkeypatch)
    picks.material(store, "outside")
    with client(store) as call:
        ref = call()["candidates"][0]["trial"]
        preview = call("/topics/training", ref)
        call("/topics/training", dict(ref, title="不接受客户端题目"), 400)
        call("/topics/training", dict(ref, candidate_index=True), 400)
        call("/topics/training", dict(ref, review="a" * 64), 409)
        other = store.workspace.create("其他主题", business=store.scope["business_id"])
        call("/topics/training", ref, 409, other)
        forged = request(ref, preview["items"][:1])
        forged["selection"] = picks.prepare(store, ["outside"])
        call("/writing-training/selection", forged, 409)
        genuine = request(ref, preview["items"][:1])
        data = call("/writing-training/selection", genuine)
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.text','更新后的正文') WHERE id='source'")
        call("/topics/training", ref, 409)
        call("/writing-training/selection", genuine, 409)
        call("/writing-training", start(data), 409)
        assert not calls and not store.objects("writing_training")


def test_retired_feedback_cannot_start_or_commit_a_trial(room, monkeypatch):
    store, calls = room
    setup(store, monkeypatch, feedback=True)
    with client(store) as call:
        ref = call()["candidates"][0]["trial"]
        handoff = request(ref, call("/topics/training", ref)["items"])
        catalog = call("/writing-training/selection", handoff)
        original = model.generate

        def withdraw(*args, **kwargs):
            reply = original(*args, **kwargs)
            row, = topic_feedback.catalog(store)["items"]
            topic_feedback.change(store, choice(row, ""))
            return reply

        monkeypatch.setattr(model, "generate", withdraw)
        command = start(catalog)
        call("/writing-training", command, 409)
        assert not call("/writing-training")["sessions"]
        call("/writing-training/selection", handoff, 409)
        assert not call("/writing-training", command)["sessions"]
        assert len(calls) == 1
        assert not store.objects("content") and not store.objects("topic_selection")
        assert call()["feedback_stale"]

def test_explicit_shortlist_does_not_bypass_a_new_brief_or_the_ten_source_limit(room, monkeypatch):
    store, calls = room
    setup(store, monkeypatch, count=11)
    with client(store) as call:
        trial = call()["candidates"][0]["trial"]
        preview = call("/topics/training", trial)
        assert len(preview["items"]) == 11
        call("/writing-training/selection", request(trial, preview["items"]), 400)
        choice = request(trial, [preview["items"][-1]])
        data = call("/writing-training/selection", choice)
        command = start(data)
        call("/writing-training", dict(command, action="generate"), 400)
        call("/writing-training", dict(command, sources=[], source_editions={}), 400)
        with store.connection() as db:
            db.execute("INSERT INTO objects SELECT 'same-name-new-brief',kind,data,created FROM objects WHERE id=?",
                       (trial["brief_id"],))
        assert call()["brief_id"] == "same-name-new-brief"
        call("/topics/training", trial, 409)
        call("/writing-training/selection", choice, 409)
        call("/writing-training", command, 409)
        assert not calls and not store.objects("topic_selection")


def test_legacy_unattributed_brief_remains_selectable_without_an_invented_trial_reference(room, monkeypatch):
    store, calls = room
    setup(store, monkeypatch, count=1)
    version, policy = store.policy()
    day = local_day(policy)
    sources, evidence = organization.production_evidence(store, policy, day)
    research.save_brief(store, day, {"topics": ["旧候选", {"title": TITLE, "source_ids": ["source"]}],
                        "organized_evidence": evidence}, sources, scope_topic=policy["topic"], version=version)
    with client(store) as call:
        view = call()
        row, supported = view["candidates"]
        assert "trial" not in row and row["title"] == "旧候选"
        assert supported["trial"]["candidate_index"] == 1
        assert call("/topics/select", dict(version=version, brief_id=view["brief_id"], candidate_index=0))["title"] == "旧候选"
    assert not calls

def test_recheck_analysis_authority_without_copying_business_metrics_to_training(room, monkeypatch):
    from plugins.operations import analysis_config

    store, calls = room
    setup(store, monkeypatch, count=1)
    version, policy = store.policy()
    day = local_day(policy)
    sources, evidence = organization.production_evidence(store, policy, day)
    analysis = dict(config_version=0, scope_topic=policy["topic"], datasets=[],
                    window=analysis_config.window(analysis_config.DEFAULT, day), metrics=["内部工作台统计"])
    research.save_brief(store, day, dict(topics=[dict(title=TITLE, source_ids=["source"])],
                        organized_evidence=evidence, analysis_context=analysis),
                        sources, scope_topic=policy["topic"], version=version)
    with client(store) as call:
        view = call()
        trial = view["candidates"][0]["trial"]
        preview = call("/topics/training", trial)
        handoff = request(trial, preview["items"])
        catalog = call("/writing-training/selection", handoff)
        assert "内部工作台统计" not in str([view, preview, catalog])
        analysis_config.configure(store, {"version": 0, "config": {"period": "1"}})
        call("/topics/training", trial, 409)
        call("/writing-training/selection", handoff, 409)
        call("/writing-training", start(catalog), 409)
    assert not calls and not store.objects("writing_training")
