"""Local operator decisions used by writing recommendations are revocable evidence."""
from datetime import date, timedelta
import json

import pytest

from plugins.operations import operator_memory, writing_learning
from plugins.operations import writing_preferences as prefs
from plugins.operations.policy import local_day
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.test_operations_portable_assets import workspace
from tests.plugins.test_operations_preference_adoption import SITE, request, suggest

STATEMENT = "用采访现场的细节开场，不代替读者下结论。"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return workspace(tmp_path / "preferences", monkeypatch).store()


def author(store, *, statement=STATEMENT, **fields):
    return operator_memory.author(store, dict(epoch=store.scope["run_epoch"], category="长期偏好",
                                             statement=statement, **fields))


def decide(store, row, action):
    operator_memory.decide(store, "experience", row["id"],
                           dict(epoch=store.scope["run_epoch"], action=action, revision=row["revision"]))


def proposal(store, monkeypatch):
    page = prefs.catalog(store, SITE)
    result, calls = suggest(store, monkeypatch, page, page["values"]["scene"])
    command = dict(request(page, length=result["values"]["length"]), recommended=True,
                   recommended_fields=["length"], recommendation_stamp=result["recommendation_stamp"])
    return command, calls


@pytest.mark.parametrize("action", ["observe", "expire", "remove", "reapprove"])
def test_withdrawal_including_same_text_reapproval_blocks_save_preview_and_recommendation(desk, monkeypatch, action):
    choice = author(desk)
    page = prefs.catalog(desk, SITE)
    command, calls = proposal(desk, monkeypatch)
    assert calls[0]["已采用经验"] == [STATEMENT] and choice["id"] not in str(calls)
    decide(desk, choice, "observe" if action == "reapprove" else action)
    if action == "reapprove":
        assert author(desk)["revision"] > choice["revision"]
    assert prefs.catalog(desk, SITE)["stamp"] == page["stamp"]
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(command, action="save"))
    for mode in ("suggest", "preview"):
        with pytest.raises(DraftConflict, match="依据"):
            writing_learning.generate(desk, dict(command, mode=mode))
    assert len(calls) == 1
    assert prefs.catalog(desk, SITE)["values"] == page["values"]
    assert not desk.objects("content_release")


def test_retraction_during_a_model_call_discards_output_and_releases_the_lease(desk, monkeypatch):
    choice = author(desk)
    page = prefs.catalog(desk, SITE)

    def withdraw(_store, _policy, _day, _instruction, data, **_):
        assert data["已采用经验"] == [STATEMENT]
        decide(desk, choice, "observe")
        return {"values": page["values"], "reason": "不应保留"}

    monkeypatch.setattr(writing_learning.model, "generate", withdraw)
    with pytest.raises(DraftConflict, match="依据"):
        writing_learning.generate(desk, dict(request(page), mode="suggest"))
    fresh, calls = proposal(desk, monkeypatch)
    assert not calls[0]["已采用经验"]
    assert prefs.update(desk, dict(fresh, action="save"))["values"] == fresh["values"]


def test_different_topic_or_an_exact_reply_does_not_invalidate_the_used_choice(desk, monkeypatch):
    author(desk)
    command, _ = proposal(desk, monkeypatch)
    other = desk.workspace.create("独立调研", business=desk.scope["business_id"])
    author(desk.workspace.store(other["business_id"], other["topic_id"]), topic_only=True)
    author(desk, question="采访在哪里进行")
    assert prefs.update(desk, dict(command, action="save"))["values"] == command["values"]


def research(store):
    policy = store.policy()[1]
    url = "https://records.example.org/post/1"
    day = local_day(policy)
    key = store.put("source", dict(title="访谈记录", text="公开采访从征得本人许可开始。", day=day,
                                   url=url, scope_topic=policy["topic"]))
    finding = dict(source_id=key, url=url, text="读者关注采访如何开始")
    with store.workspace.connection() as db:
        operator_memory.save(db, store.scope["business_id"], "candidate", dict(
            id="test-research", revision=1, topic_id=store.scope["id"], platform=SITE, name="演练",
            findings=[finding]))
    return key, finding


def test_research_removed_before_save_cannot_be_reused(desk, monkeypatch):
    key, finding = research(desk)
    command, calls = proposal(desk, monkeypatch)
    assert calls[0]["平台研究"] == [finding["text"]]
    with desk.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (key,))
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(command, action="save"))
    _, latest = proposal(desk, monkeypatch)
    assert latest[0]["平台研究"] == []


def trial(store, account):
    day = date.fromisoformat(local_day(store.policy()[1]))
    rows = [dict(day=str(day - timedelta(days=offset)), platform=SITE, account_id=account, sample_times=None,
                 window_hours=24, result="higher", definition="读完比例", unit="比例") for offset in (4, 2)]
    item = operator_memory.observation(store, "内容实验", "访谈试验", [], SITE, [], "trial")
    item.update(guidance="prefer", observations=rows, last_review=str(day - timedelta(days=1)),
                experiment=dict(variable="标题", metric="读完比例", direction="higher"))
    with store.workspace.connection() as db:
        login = json.dumps(dict(state="logged_in", account_id="local"))
        db.execute("INSERT OR REPLACE INTO account_logins VALUES(?,?,?,?)",
                   (store.scope["account"], SITE, login, login))
        operator_memory.save(db, store.scope["business_id"], "experience", item)
    return item


@pytest.mark.parametrize("account", ["local", "unrelated"])
def test_only_the_relevant_accounts_verified_trial_matters(desk, monkeypatch, account):
    item = trial(desk, account)
    command, calls = proposal(desk, monkeypatch)
    assert bool(calls[0]["已验证试验"]) == (account == "local")
    decide(desk, item, "expire")
    if account == "local":
        with pytest.raises(DraftConflict, match="依据"):
            prefs.update(desk, dict(command, action="save"))
    else:
        assert prefs.update(desk, dict(command, action="save"))["values"] == command["values"]


def test_read_only_overlay_matches_index_after_edits_without_committing_the_caller(desk):
    day = local_day(desk.policy()[1])
    business = desk.scope["business_id"]
    first = author(desk)
    author(desk, question="固定答复")
    query = "长期偏好 写作口吻 标题 受众反馈 封面"
    indexed = operator_memory.retrieve(desk, day, query, platform=SITE)
    assert [item["id"] for item in indexed] == [first["id"]]
    author(desk, statement="标题从一件具体的小事切入。")
    with desk.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        before = db.total_changes
        visible = operator_memory.retrieve(desk, day, query, platform=SITE, db=db)
        assert len(visible) == 2 and db.total_changes == before
        db.execute("UPDATE directory.resources SET data=json_set(data,'$.status','removed') "
                   "WHERE business_id=? AND kind='experience' AND id=?", (business, first["id"]))
        scoped = operator_memory.retrieve(desk, day, query, platform=SITE, db=db)
        assert db.in_transaction and scoped == [item for item in visible if item["id"] != first["id"]]
        db.rollback()
    assert operator_memory.retrieve(desk, day, query, platform=SITE) == visible


def test_rebuilding_the_index_and_duplicate_statements_do_not_change_the_proposal(desk, monkeypatch):
    author(desk)
    author(desk, topic_only=True)
    command, calls = proposal(desk, monkeypatch)
    assert calls[0]["已采用经验"] == [STATEMENT]
    assert len(operator_memory.retrieve(desk, local_day(desk.policy()[1]), "长期偏好", platform=SITE)) == 2
    assert prefs.update(desk, dict(command, action="save"))["values"] == command["values"]


def test_same_url_source_replacement_does_not_revalidate_an_old_recommendation(desk, monkeypatch):
    key, _ = research(desk)
    command, _ = proposal(desk, monkeypatch)
    with desk.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data, '$.text', ?) WHERE id=?", ("这篇已替换为不同的访谈。", key))
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(command, action="save"))


def test_missing_business_evidence_stamp_cannot_bypass_withdrawal(desk, monkeypatch):
    choice = author(desk)
    command, _ = proposal(desk, monkeypatch)
    decide(desk, choice, "observe")
    del command["recommendation_stamp"], command["recommended_fields"]
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(command, action="save"))
    manual = dict(command, action="save", recommended=False)
    assert prefs.update(desk, manual)["current_reason"] == "手动保存"


def test_expiry_is_checked_on_the_topic_day_even_without_a_new_revision(desk, monkeypatch):
    from plugins.operations import writing_guidance

    today = date.fromisoformat(local_day(desk.policy()[1]))
    author(desk, valid_until=str(today))
    command, calls = proposal(desk, monkeypatch)
    assert calls[0]["已采用经验"] == [STATEMENT]
    monkeypatch.setattr(writing_guidance, "local_day", lambda policy: str(today + timedelta(days=1)))
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(command, action="save"))


def test_pending_source_revocation_is_visible_to_the_same_transaction(desk):
    from plugins.operations import writing_guidance

    key, finding = research(desk)
    policy = desk.policy()[1]
    with desk.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        active, first = writing_guidance.capture(desk, db, policy, SITE)
        assert active["平台研究"] == [finding["text"]]
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (key,))
        hidden, latest = writing_guidance.capture(desk, db, policy, SITE)
        assert not hidden["平台研究"] and first != latest
        assert db.in_transaction
        db.rollback()
        assert writing_guidance.capture(desk, db, policy, SITE) == (active, first)
