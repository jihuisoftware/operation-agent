"""The desktop reviews the sources a trial draft actually used, never a later replacement."""
from datetime import UTC, date, datetime, timedelta
import sqlite3

import pytest

from plugins.operations import model, operator_memory, operator_plan, operator_research, platform_trials, trial_basis
from tests.plugins import test_operations_advice_evidence as advice
from tests.plugins import test_operations_trial_generation as generate

desk = generate.desk
URL = "https://www.douyin.com/video/123456"


def draft(store):
    result, = platform_trials.drafts(store)
    return result


def create(store, monkeypatch, *, signed=False):
    policy, day, candidate = generate.setup(store, monkeypatch, signed=signed)
    choice = advice.author(store)
    monkeypatch.setattr(model, "generate", lambda *_: generate.DRAFT)
    operator_research.trial(store, policy, day)
    return day, candidate, choice


def test_real_sources_are_counted_once_and_removed_inputs_cannot_be_replaced(desk, monkeypatch):
    _, _, choice = create(desk, monkeypatch)
    before = draft(desk)
    basis = before["basis"]
    assert basis["state"] == "unchanged"
    # Discovery, one finding and a follow-up question use the same source.
    assert basis["sources"] == {"total": 1, "changed": 0}
    assert basis["experience"] == {"total": 1, "changed": 0}
    assert not any(secret in str(basis) for secret in (choice["id"], "record", advice.STATEMENT, "http"))
    with desk.connection() as db:
        record, = db.execute("SELECT data FROM objects WHERE kind='trial_basis'").fetchall()
        assert not any(secret in record[0] for secret in (advice.STATEMENT, generate.DRAFT["body"],
                                                         generate.research.FIRST, "https://"))
    advice.author(desk, statement="另一条新经验不改变原稿。")
    assert draft(desk)["basis"] == basis
    generate.research.replace(desk)
    generate.research.replace(desk, generate.research.FIRST)
    stale = draft(desk)["basis"]
    assert stale["state"] == "changed" and stale["sources"]["changed"] == 1
    assert not stale["experience"]["changed"]
    advice.decide(desk, choice, "observe")
    advice.author(desk)
    after = draft(desk)
    assert after["basis"]["experience"] == {"total": 1, "changed": 1}
    assert after["title"] == before["title"] and after["body"] == before["body"]
    assert after["revision"] == before["revision"] == 0


def test_desktop_cache_refreshes_and_stale_evidence_allows_only_existing_record_workflow(desk, monkeypatch):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import operator_api, workspace_api

    day, _, choice = create(desk, monkeypatch)
    params = dict(business_id=desk.scope["business_id"], topic_id=desk.scope["id"])
    app = FastAPI()
    app.include_router(operator_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as client:
        page = client.get("/operator", params=params).json()
        since = dict(params, since=page["snapshot_version"])
        assert client.get("/operator", params=since).json() == {"unchanged": True}
        advice.decide(desk, choice, "remove")
        current = client.get("/operator", params=since).json()
        row, = current["drafts"]
        assert row["basis"]["state"] == "changed"
        target = "/operator/trials/" + row["id"]
        body = dict(target_topic=params["topic_id"], epoch=current["epoch"], action="release",
                    revision=0, url=URL, account_id="author")
        response = client.post(target, params=params, json=body)
        assert response.status_code == 200, response.text
        assert client.post(target, params=params, json=body).status_code == 400
        generate.research.replace(desk)
        measured = client.post(target, params=params, json=dict(body, revision=1, action="measure",
                               day=day, window_hours=24, name="咨询", definition="按提问者去重", value=3, unit="人"))
        assert measured.status_code == 200, measured.text
        visible, = client.get("/operator", params=params).json()["drafts"]
        assert visible["publication_url"] == URL and visible["measurements"][0]["value"] == 3
        assert visible["basis"]["sources"]["changed"] == 1 and visible["revision"] == 2
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_stopped_signed_trial_is_read_only_even_when_its_sources_are_intact(desk, monkeypatch):
    _, candidate, _ = create(desk, monkeypatch, signed=True)
    generate.withdraw(desk, candidate)
    row = draft(desk)
    assert row["inactive_trial"] and row["basis"]["state"] == "unchanged"
    with pytest.raises(ValueError, match="试运营状态"):
        platform_trials.record(desk, row["id"], dict(action="release", revision=0, epoch=desk.scope["run_epoch"],
                                                     url="https://www.zhihu.com/question/1/answer/2"))


def test_legacy_and_modified_drafts_are_never_rebound_from_current_research(desk, monkeypatch):
    create(desk, monkeypatch)
    key = draft(desk)["id"]
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.body','已经是另一份文字') WHERE id=?", (key,))
    assert draft(desk)["basis"] == {"state": "mismatch"}
    with desk.connection() as db:
        db.execute("DELETE FROM objects WHERE kind='trial_basis'")
    assert draft(desk)["basis"] == {"state": "unrecorded"}
    assert not desk.objects("trial_basis")


def test_failed_basis_insert_rolls_back_draft_and_leaves_weekly_slot_free(desk, monkeypatch):
    policy, day, _ = generate.setup(desk, monkeypatch)
    with desk.connection() as db:
        db.execute("""CREATE TRIGGER block_basis BEFORE INSERT ON objects WHEN NEW.kind='trial_basis'
                    BEGIN SELECT RAISE(ABORT,'依据写入中断'); END""")
    monkeypatch.setattr(model, "generate", lambda *_: generate.DRAFT)
    with pytest.raises(sqlite3.IntegrityError, match="依据写入中断"):
        operator_research.trial(desk, policy, day)
    generate.assert_clean(desk)
    with desk.connection() as db:
        db.execute("DROP TRIGGER block_basis")
    operator_research.trial(desk, policy, day)
    assert draft(desk)["basis"]["state"] == "unchanged"


def test_later_trial_correction_is_limited_to_the_account_referenced_at_generation(desk, monkeypatch):
    policy, day, _ = generate.setup(desk, monkeypatch, signed=True)
    evidence = advice.trial(desk, "author")
    generate.login(desk, "zhihu")
    entry = (day, "trial", desk.daily_slot)
    assert list(operator_plan.scheduled(desk, policy, datetime.now(UTC), [entry])) == [entry]
    run = desk.start_run(day, "trial", desk.daily_slot, desk.policy()[0])
    assert run
    monkeypatch.setattr(model, "generate", lambda *_: generate.DRAFT)
    operator_research.trial(desk, policy, day)
    desk.finish_run(run, "completed")
    assert draft(desk)["basis"]["trials"] == {"total": 1, "changed": 0}
    advice.decide(desk, evidence, "expire")
    assert draft(desk)["basis"]["trials"] == {"total": 1, "changed": 1}


def test_only_material_that_reached_the_model_counts_even_after_later_research(desk, monkeypatch):
    policy, day, candidate = generate.setup(desk, monkeypatch)
    for n in range(10):
        url = f"https://www.douyin.com/video/{n + 100}"
        key = desk.put("source", dict(text=f"第{n}次采访", day=day, scope_topic=policy["topic"], url=url))
        candidate["findings"].append(dict(source_id=key, url=url, day=day, type="实际内容", text=f"观察{n}"))
    with desk.workspace.connection() as db:
        operator_memory.save(db, desk.scope["business_id"], "candidate", candidate)
    supplied = []

    def inspect(_store, _policy, _day, _prompt, inputs):
        supplied.extend(item["source_id"] for item in inputs["findings"])
        return generate.DRAFT

    monkeypatch.setattr(model, "generate", inspect)
    operator_research.trial(desk, policy, day)
    assert len(supplied) == 8 and key not in supplied
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (key,))
    assert draft(desk)["basis"]["sources"] == {"total": 8, "changed": 0}
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (supplied[-1],))
    assert draft(desk)["basis"]["sources"] == {"total": 8, "changed": 1}


def test_time_limited_experience_uses_current_topic_date_even_for_a_historical_draft(desk, monkeypatch):
    policy, day, _ = generate.setup(desk, monkeypatch)
    advice.author(desk, valid_until=day)
    monkeypatch.setattr(model, "generate", lambda *_: generate.DRAFT)
    operator_research.trial(desk, policy, day)
    assert draft(desk)["basis"]["state"] == "unchanged"
    tomorrow = str(date.fromisoformat(day) + timedelta(days=1))
    monkeypatch.setattr(trial_basis, "local_day", lambda _: tomorrow)
    old, = platform_trials.drafts(desk, day)
    assert old["basis"]["experience"] == {"total": 1, "changed": 1}
    assert old["day"] == day


def test_new_manuscript_without_usable_research_is_distinct_from_missing_history(desk, monkeypatch):
    policy, day, _ = generate.setup(desk, monkeypatch)
    generate.research.replace(desk)
    monkeypatch.setattr(model, "generate", lambda *_: generate.DRAFT)
    operator_research.trial(desk, policy, day)
    assert draft(desk)["basis"] == {"state": "empty"}
