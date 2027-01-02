"""An ordinary trial must still own its inputs and one weekly slot at commit."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
import json
from threading import Barrier
from types import SimpleNamespace

import pytest

from plugins.operations import model, operator_memory, operator_plan, operator_research, platform_discovery, runtime
from plugins.operations.outcomes import StageSkipped
from plugins.operations import writing_preferences
from tests.plugins import test_operations_platform_editions as research

desk = research.desk
DRAFT = dict(title="采访前的准备", body="先问对方是否愿意受访。", metric="阅读")


def login(store, platform, state="logged_in", account="author", *, worker="offline"):
    record = json.dumps(dict(state=state, account_id=account, worker=worker))
    evidence = json.dumps(dict(state="logged_in", account_id=account))
    with store.workspace.connection() as db:
        db.execute("INSERT OR REPLACE INTO account_logins VALUES(?,?,?,?)",
                   (store.scope["account"], platform, record, evidence))


def start(store, day, platform, account="人工发布"):
    business = store.scope["business_id"]
    with store.workspace.connection() as db:
        row = next(r for r in operator_memory.records(db, business, "candidate") if r["platform"] == platform)
        row.update(status="trial", account=account, started=day,
                   review_on=str(date.fromisoformat(day) + timedelta(days=7)))
        operator_memory.save(db, business, "candidate", row)
    store.daily_slot = "operator:trial:" + row["id"]
    return row


def setup(store, monkeypatch, *, signed=False):
    policy, day = research.setup(store, "www.zhihu.com" if signed else "www.douyin.com")
    research.study(store, monkeypatch, policy, day, lambda *_: research.response())
    if signed:
        login(store, "zhihu")
        return policy, day, start(store, day, "zhihu", "author")
    return policy, day, start(store, day, "douyin")


def withdraw(store, row):
    operator_memory.decide(store, "candidate", row["id"],
                           dict(action="stop", epoch=store.scope["run_epoch"], revision=row["revision"]))


def assert_clean(store):
    assert not store.objects("platform_draft") and not store.objects("content")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


@pytest.mark.parametrize("change", ["stop", "replace", "return", "settings", "preferences", "switch", "midnight"])
def test_change_during_writing_discards_only_the_pending_result(desk, monkeypatch, change):
    from plugins.operations.planning import trial_drafts

    policy, day, row = setup(desk, monkeypatch)
    calls = []

    def restore_settings():
        version = desk.policy()[0]
        desk.configure(dict(policy, goal="新的采访安排"), version)
        desk.configure(policy, version + 1)

    def edit_preferences():
        page = writing_preferences.catalog(desk, "douyin")
        writing_preferences.update(desk, dict(page, action="save", values=dict(page["values"], notes="保留现场细节")))

    def restore_source():
        research.replace(desk)
        research.replace(desk, research.FIRST)

    tomorrow = str(date.fromisoformat(day) + timedelta(days=1))
    actions = {
        "stop": lambda: withdraw(desk, row),
        "replace": lambda: research.replace(desk),
        "return": restore_source,
        "settings": restore_settings,
        "preferences": edit_preferences,
        "switch": lambda: desk.workspace.create("另一项业务"),
        "midnight": lambda: monkeypatch.setattr(trial_drafts, "local_day", lambda _: tomorrow),
    }

    def generate(_store, _policy, _day, _prompt, data):
        calls.append(data)
        assert data["findings"][0]["text"] == research.OLD
        assert "_edition" not in str(data) and "scope" not in data["writing_skill"]
        actions[change]()
        return DRAFT

    monkeypatch.setattr(model, "generate", generate)
    with pytest.raises(StageSkipped):
        operator_research.trial(desk, policy, day)
    assert len(calls) == 1
    assert_clean(desk)


@pytest.mark.parametrize("event", ["completed", "interrupted", "stop", "quota", "reserved"])
def test_runtime_finishes_only_for_the_owner_and_unspent_budget(desk, monkeypatch, event):
    policy, day, row = setup(desk, monkeypatch)
    version = desk.policy()[0]
    run = desk.start_run(day, "trial", desk.daily_slot, version)
    assert run
    calls = []

    def interrupt():
        with desk.connection() as db:
            db.execute("UPDATE runs SET state='interrupted', detail='已接管' WHERE id=?", (run,))

    def spend():
        for number in range(policy["draft_goal"]):
            desk.put("daily_draft", dict(day=day, topic=f"其他选题{number}", root=f"existing-{number}"))

    def reserve():
        with desk.connection() as db:
            db.execute("""INSERT INTO operator_tasks(id,epoch,day,stage,slot,policy_version,state,reason,instruction,updated)
                          VALUES('approved',?,?,'content','daily:content:1',?,'ready','','保留本人要求','')""",
                       (desk.scope["run_epoch"], day, version))

    def generate(*_):
        calls.append(True)
        actions = {"interrupted": interrupt, "stop": lambda: withdraw(desk, row), "quota": spend, "reserved": reserve}
        if event in actions:
            actions[event]()
        return DRAFT

    monkeypatch.setattr(model, "generate", generate)
    runtime._execute(desk, policy, day, version, "trial", run)
    assert calls == [True]
    with desk.connection() as db:
        state, detail = db.execute("SELECT state,detail FROM runs WHERE id=?", (run,)).fetchone()
    if event == "completed":
        assert state == "completed", detail
        saved, = desk.objects("platform_draft")
        assert saved["run_id"] == run and saved["title"] == DRAFT["title"]
    else:
        assert state == ("interrupted" if event == "interrupted" else "skipped"), detail
        assert_clean(desk)
        if event == "reserved":
            with desk.connection() as db:
                assert db.execute("SELECT instruction FROM operator_tasks WHERE id='approved'").fetchone()[0] == "保留本人要求"


@pytest.mark.parametrize("state", ["unknown", "verification", "logged_out"])
def test_last_known_login_alone_cannot_start_a_trial(desk, monkeypatch, state):
    policy, day, _ = setup(desk, monkeypatch, signed=True)
    login(desk, "zhihu", state)
    monkeypatch.setattr(model, "generate", lambda *_: pytest.fail("身份未确认时不得调用模型"))
    with pytest.raises(StageSkipped, match="账号|身份"):
        operator_research.trial(desk, policy, day)
    assert_clean(desk)


@pytest.mark.parametrize("change", ["unknown", "switched", "returned", "takeover", "heartbeat"])
def test_login_continuity_is_checked_even_on_the_same_author_name(desk, monkeypatch, change):
    policy, day, _ = setup(desk, monkeypatch, signed=True)

    def generate(*_):
        if change == "takeover":
            with desk.workspace.connection() as db:
                for held in (1, 0):
                    db.execute("UPDATE accounts SET held=? WHERE id=?", (held, desk.scope["account"]))
            return DRAFT
        if change == "heartbeat":
            login(desk, "zhihu", worker="another")
        elif change == "unknown":
            login(desk, "zhihu", state="unknown")
        else:
            login(desk, "zhihu", account="other")
            if change == "returned":
                login(desk, "zhihu")
        return DRAFT

    monkeypatch.setattr(model, "generate", generate)
    if change == "heartbeat":
        operator_research.trial(desk, policy, day)
        saved, = desk.objects("platform_draft")
        assert saved["account"] == "author" and saved["body"] == DRAFT["body"]
    else:
        with pytest.raises(StageSkipped):
            operator_research.trial(desk, policy, day)
        assert_clean(desk)


@pytest.mark.parametrize("same", [False, True])
def test_two_model_replies_share_one_trial_slot_without_overwriting_the_winner(desk, monkeypatch, same):
    policy, day, row = setup(desk, monkeypatch)
    other = desk.workspace.store(desk.scope["business_id"], desk.scope["id"])
    if same:
        other.daily_slot = desk.daily_slot
    else:
        url = "https://community.example.org/"
        platform_discovery.discover(other, day, [dict(source_id="site", url=url, reason="公开记录")],
                                    [dict(id="site", url=url)])
        start(other, day, "community.example.org")
    barrier = Barrier(2)

    def generate(store, *_):
        barrier.wait(timeout=10)
        return dict(DRAFT, title="甲" if store is desk else "乙")

    def attempt(store):
        try:
            operator_research.trial(store, policy, day)
            return "甲" if store is desk else "乙"
        except StageSkipped:
            return None

    monkeypatch.setattr(model, "generate", generate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, = [title for title in pool.map(attempt, [desk, other]) if title]
    draft, = desk.objects("platform_draft")
    assert draft["title"] == winner
    if same:
        assert draft["candidate_id"] == row["id"]
    monkeypatch.setattr(model, "generate", lambda *_: pytest.fail("本周已经试稿"))
    with pytest.raises(StageSkipped):
        operator_research.trial(desk, policy, day)


def test_withdrawal_in_transport_rejects_draft_but_keeps_the_consumed_call(desk, monkeypatch):
    with monkeypatch.context() as study:
        policy, day, _ = setup(desk, study)
    choice = operator_memory.author(desk, dict(epoch=desk.scope["run_epoch"], category="长期偏好",
                                                statement="保留采访中的一个细节。"))
    calls = []

    def transport(**kwargs):
        payload = json.loads(kwargs["messages"][1]["content"])
        calls.append(payload)
        assert [row["id"] for row in payload["business_experience"]] == [choice["id"]]
        operator_memory.decide(desk, "experience", choice["id"], dict(
            epoch=desk.scope["run_epoch"], action="observe", revision=choice["revision"]))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(DRAFT)))],
                               usage={"total_tokens": 100, "cost": 0.01, "currency": "CNY"})

    monkeypatch.setattr("agent.auxiliary_client.call_llm", transport)
    with pytest.raises(StageSkipped, match="依据"):
        operator_research.trial(desk, policy, day)
    assert len(calls) == 1 and not desk.objects("platform_draft")
    with desk.connection() as db:
        assert db.execute("SELECT count(*) FROM events WHERE kind='model_call'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='model'").fetchone()[0] == 1
        usage, = db.execute("SELECT data FROM events WHERE kind='usage'").fetchall()
        receipt = json.loads(usage[0])
        assert receipt["tokens"]["total_tokens"] == 100 and receipt["cost"] == 0.01
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("account", ["author", "other"])
def test_scheduled_trial_only_uses_checked_findings_for_its_current_account(desk, monkeypatch, account):
    from tests.plugins import test_operations_advice_evidence as advice

    policy, day, _ = setup(desk, monkeypatch, signed=True)
    evidence = advice.trial(desk, account)
    login(desk, "zhihu")
    entry = (day, "trial", desk.daily_slot)
    assert list(operator_plan.scheduled(desk, policy, datetime.now(UTC), [entry])) == [entry]
    version = desk.policy()[0]
    run = desk.start_run(day, "trial", desk.daily_slot, version)
    assert run and desk.plan_task_id
    seen = []

    def generate(_store, _policy, _day, _prompt, data):
        seen.append(data["prior_trials"])
        advice.decide(desk, evidence, "expire")
        return DRAFT

    monkeypatch.setattr(model, "generate", generate)
    runtime._execute(desk, policy, day, version, "trial", run)
    with desk.connection() as db:
        state, detail = db.execute("SELECT state,detail FROM runs WHERE id=?", (run,)).fetchone()
    if account == "author":
        assert seen[0][0]["id"] == evidence["id"] and state == "skipped", detail
        assert_clean(desk)
    else:
        assert seen == [[]] and state == "completed", detail
        assert len(desk.objects("platform_draft")) == 1
