"""A platform finding belongs to the actual public source edition reviewed by the model."""
from datetime import date, timedelta
import json

import pytest

from plugins.operations import collection, model, operator_memory, operator_plan, operator_research, platform_discovery, writing_guidance
from plugins.operations.outcomes import StageSkipped
from plugins.operations.policy import local_day
from tests.plugins import test_operations_advice_evidence as advice

desk = advice.desk
FIRST = "采访要先问对方是否同意记录。"
LATER = "走访店铺前先核对开门时间。"
OLD = "先说明采访用途，征得同意后再开始记录。"


def setup(store, host="www.zhihu.com"):
    version, policy = store.policy()
    policy.update(enabled=True, topic="走访笔记", goal="准备采访")
    policy["modules"]["research"] = True
    store.configure(policy, version)
    policy = store.policy()[1]
    day = local_day(policy)
    source = dict(title="走访笔记", text=FIRST, day=day, scope_topic=policy["topic"],
                  url="https://" + host + "/question/123")
    store.put("source", source, "record")
    platform_discovery.discover(store, day, [dict(source_id="record", url=source["url"], reason="走访讨论")],
                                [dict(source, id="record")])
    store.daily_slot = "operator:platform_study:" + candidate(store)["id"]
    return policy, day


def candidate(store):
    row, = operator_plan.snapshot(store.workspace, store.scope["business_id"])["candidates"]
    return row


def replace(store, text=LATER):
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text',?) WHERE id='record'", (text,))


def response(text=OLD):
    return dict(findings=[dict(type="实际内容", source_id="record", text=text)],
                summary_action="update", summary=text, summary_source_ids=["record"], unknowns=["是否允许录音"])


def study(store, monkeypatch, policy, day, generate):
    monkeypatch.setattr(collection, "collect", lambda *_: None)
    monkeypatch.setattr(model, "generate", generate)
    return platform_discovery.research(store, policy, day)


def learned(store, policy):
    with store.connection() as db:
        fields, _ = writing_guidance.capture(store, db, policy, advice.SITE)
    return fields["平台研究"]


def test_same_address_new_document_retires_recommendation_card_and_previous_context(desk, monkeypatch):
    policy, day = setup(desk)
    study(desk, monkeypatch, policy, day, lambda *_: response())
    assert learned(desk, policy) == [OLD] and candidate(desk)["summary"] == OLD
    replace(desk)
    assert learned(desk, policy) == []
    shown = candidate(desk)
    assert shown["research_stale"] and not shown.get("summary") and not shown.get("findings")

    def refresh(_store, _policy, _day, _instruction, data):
        assert not data["previous_summary"] and not data["previous_findings"] and not data["previous_unknowns"]
        assert data["sources"][0]["text"] == LATER and OLD not in str(data)
        assert "organization_id" not in str(data) and "source_edition" not in str(data)
        return response(LATER)

    study(desk, monkeypatch, policy, day, refresh)
    assert learned(desk, policy) == [LATER]
    current = candidate(desk)
    assert current["summary"] == LATER and not current.get("research_stale")
    assert "source_edition" not in str(current) and OLD not in str(current)


@pytest.mark.parametrize("change", ["replace", "withdraw", "restore"])
def test_recheck_before_saving_and_before_a_repair_call(desk, monkeypatch, change):
    policy, day = setup(desk)
    before = candidate(desk)
    calls = []

    def concurrent(*args):
        calls.append(1)
        if change == "withdraw":
            with desk.connection() as db:
                db.execute("UPDATE objects SET kind='recycled_source' WHERE id='record'")
        else:
            replace(desk)
            if change == "restore":
                replace(desk, FIRST)
        result = response()
        if change == "replace":
            result.pop("summary")
        return result

    with pytest.raises(StageSkipped, match="资料"):
        study(desk, monkeypatch, policy, day, concurrent)
    assert len(calls) == 1
    assert candidate(desk)["revision"] == before["revision"]
    assert not learned(desk, policy)


def test_legacy_finding_cannot_reenter_new_recommendations_after_a_source_edit(desk, monkeypatch):
    key, finding = advice.research(desk)
    assert advice.proposal(desk, monkeypatch)[1][0]["平台研究"] == [finding["text"]]
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text',?) WHERE id=?", (LATER, key))
    assert advice.proposal(desk, monkeypatch)[1][0]["平台研究"] == []


def test_metadata_only_updates_keep_reviewed_content_available(desk, monkeypatch):
    policy, day = setup(desk)
    study(desk, monkeypatch, policy, day, lambda *_: response())
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.origins',json(?)) WHERE id='record'",
                   (json.dumps([dict(query="新增检索词")]),))
    assert learned(desk, policy) == [OLD]
    assert candidate(desk)["summary"] == OLD


def test_refresh_and_account_listing_drop_only_the_changed_observation(desk, monkeypatch):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api

    policy, day = setup(desk)
    desk.put("source", dict(title="走访日期", text=LATER, day=day, scope_topic=policy["topic"],
                           url="https://www.zhihu.com/question/456"), "date")
    both = response()
    both["findings"].append(dict(type="实际内容", source_id="date", text=LATER))
    study(desk, monkeypatch, policy, day, lambda *_: both)
    params = dict(topic_id=desk.scope["id"], business_id=desk.scope["business_id"])
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        first = client.get("/operator", params=params).json()
        previous = dict(params, since=first["snapshot_version"])
        assert client.get("/operator", params=previous).json() == {"unchanged": True}
        replace(desk, "此页已删除原有访谈。")
        updated = client.get("/operator", params=previous).json()
        assert not updated.get("unchanged")
        for result in (updated, client.get("/operator/platforms", params=params).json()):
            shown, = result["candidates"]
            assert shown["research_stale"] and shown["discovery_stale"]
            assert not shown["reason"] and not shown.get("unknowns") and not shown.get("summary")
            assert [f["text"] for f in shown["findings"]] == [LATER]
            assert OLD not in str(shown) and "_edition" not in str(shown)
    assert learned(desk, policy) == [LATER]


def test_withdrawal_in_summary_only_call_never_commits_a_replacement(desk, monkeypatch):
    policy, day = setup(desk)
    report = response()
    report["summary_action"] = "insufficient"
    study(desk, monkeypatch, policy, day, lambda *_: report)
    row = candidate(desk)
    desk.daily_slot = "operator:platform_study:summary:" + row["id"]

    def withdraw(*_):
        replace(desk)
        return {"summary": OLD, "references": [1]}

    with pytest.raises(StageSkipped, match="资料"):
        study(desk, monkeypatch, policy, day, withdraw)
    latest = candidate(desk)
    assert not latest.get("summary") and latest["revision"] == row["revision"]


def test_policy_change_during_research_keeps_original_candidate(desk, monkeypatch):
    policy, day = setup(desk)
    before = candidate(desk)

    def change(*_):
        desk.configure(dict(policy, goal="核对时间"), desk.policy()[0])
        return response()

    with pytest.raises(StageSkipped, match="设置"):
        study(desk, monkeypatch, policy, day, change)
    assert candidate(desk)["revision"] == before["revision"]


def test_trial_inputs_exclude_obsolete_research_and_discovery_reasons(desk, monkeypatch):
    policy, day = setup(desk, "www.douyin.com")
    study(desk, monkeypatch, policy, day, lambda *_: response())
    business = desk.scope["business_id"]
    with desk.workspace.connection() as db:
        row, = operator_memory.records(db, business, "candidate")
        assert row["platform"] == "douyin"
        row.update(status="trial", account="人工发布", started=day,
                   review_on=str(date.fromisoformat(day) + timedelta(days=7)))
        operator_memory.save(db, business, "candidate", row)
    replace(desk)
    desk.daily_slot = "operator:trial:" + row["id"]

    def generate(_store, _policy, _day, _prompt, data):
        assert not data["findings"] and not data["unknowns"] and not data["evidence"]
        assert OLD not in str(data) and "_edition" not in str(data)
        return dict(title="走访准备", body="先记录待确认的问题。", metric="阅读")

    monkeypatch.setattr(model, "generate", generate)
    operator_research.trial(desk, policy, day)
    draft, = desk.objects("platform_draft")
    assert draft["title"] == "走访准备"
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
