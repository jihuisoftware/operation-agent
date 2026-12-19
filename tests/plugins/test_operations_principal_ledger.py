"""T04. Sequential slots share reservations by the observed platform account, never nickname."""
import json
import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from plugins.operations import account_calendar, automatic_schedule, login_status, service
from plugins.operations.action_admission import ActionDeferred
from plugins.operations.workspace_execution import link_account
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action
from tests.plugins.test_operations_message_review import decide, prepare
from tests.plugins.test_operations_publication_independence import manuscript

DAY = "2026-12-19"


def login(store, principal="me", platform="xiaohongshu"):
    store.claim("web", busy=True)
    login_status.observe(store, {"platform": platform, "state": "logged_in", "account_id": principal, "worker": "web"})


def configure(store, principal):
    version, policy = store.policy()
    policy.update(enabled=True, topic="账号", goal="核对额度", account_id=principal)
    policy["limits"]["publish"] = 1
    policy["modules"].update(publish=True, comments=True, dm=True, follow=True)
    store.configure(policy, version)


def setup(directory, principal="me"):
    store = directory.store()
    configure(store, principal)
    login(store, principal)
    return store


def switch_slot(directory, principal="me"):
    second = directory.create("第二业务")
    slot = uuid.uuid4().hex
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES (?)", (slot,))
    link_account(directory, second["business_id"], slot)
    store = directory.store(second["business_id"], second["topic_id"])
    configure(store, principal)
    login(store, principal)
    return store


def settle(store, state):
    command = store.claim("web")
    assert command
    store.acknowledge(command["id"], "web", {"state": state, "evidence": "isolated receipt"})


def count(directory, kind):
    with directory.connection() as db:
        return db.execute("SELECT count(*) FROM charges WHERE kind=?", (kind,)).fetchone()[0]


@pytest.mark.parametrize("state", ["published", "unknown", "submitted"])
def test_same_principal_after_slot_change_retains_publication_history_and_origin(tmp_path, state):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    identity = first.reserve_action(manuscript("original"), 1, DAY)
    settle(first, state)
    second = switch_slot(Workspaces(tmp_path))
    assert first.scope["account"] != second.scope["account"]
    second.manual_run_id = "new-batch"
    with pytest.raises(ActionDeferred) as caught:
        second.reserve_action(manuscript("original"), 1, DAY)
    original = caught.value.result["blocking_action"]
    assert original["id"] == identity and original["topic_id"] == first.scope["id"]
    assert count(directory, "publish") == 1
    assert not second.snapshot()["actions"]


def test_publish_quota_and_schedule_follow_the_original_principal_after_old_slot_relogin(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(manuscript("first"), 1, DAY)
    settle(first, "published")
    login(first, "new-owner")
    second = switch_slot(directory)
    with second.connection() as db:
        assert automatic_schedule.capacity(second, second.policy()[1], DAY, db) == 0
        assert automatic_schedule.capacity(second, second.policy()[1], "2026-12-20", db) == 1
    with pytest.raises(ValueError, match="额度"):
        second.reserve_action(manuscript("different"), 1, DAY)
    assert second.reserve_action(manuscript("different"), 1, "2026-12-20")
    assert count(directory, "publish") == 2


def test_known_unsubmitted_copy_reuses_the_existing_daily_charge_across_slots(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    old = first.reserve_action(manuscript("first"), 1, DAY)
    service.cancel_action(first, old)
    second = switch_slot(directory)
    second.current_run_id = "approved-run"
    assert second.reserve_action(manuscript("first"), 1, DAY)
    assert count(directory, "publish") == 1
    with second.connection() as db:
        saved = json.loads(db.execute("SELECT data FROM actions").fetchone()[0])
        assert saved["publication_charge_id"] == first.scope["id"] + ":" + old


def test_same_nickname_or_target_under_different_account_does_not_merge(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(manuscript("same-copy"), 1, DAY)
    settle(first, "published")
    second = switch_slot(directory, "another")
    assert second.reserve_action({**manuscript("same-copy"), "account_id": "another"}, 1, DAY)
    assert count(directory, "publish") == 2


@pytest.mark.parametrize("state", ["unknown", "confirmed"])
def test_comment_target_cannot_be_reused_by_renaming_a_batch_or_rewriting_text(tmp_path, state):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(action(), 1, DAY)
    settle(first, state)
    second = switch_slot(directory)
    second.manual_run_id = "different-batch"
    with pytest.raises(ValueError, match="原记录"):
        second.reserve_action({**action(), "text": "改写"}, 1, DAY)
    assert count(directory, "comment") == 1
    assert second.reserve_action(action(target="another"), 1, DAY)


def test_reviewed_reply_is_not_reissued_in_a_new_slot_and_read_only_checks_cost_nothing(tmp_path, monkeypatch):
    directory = Workspaces(tmp_path)
    first, ident = prepare(tmp_path, monkeypatch, "reply", ["reply"], store=directory.store())
    login(first)
    for op in ("generate", "approve", "execute"):
        decide(first, ident, op)
    command = first.claim("web")
    first.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True})
    decide(first, ident, "verify_review")
    assert count(directory, "reply") == 1
    verify = first.claim("web")
    first.acknowledge(verify["id"], "web", {"state": "confirmed", "verified": {"reply": "receipt"}})
    second = switch_slot(directory)
    second, other = prepare(tmp_path, monkeypatch, "reply", ["reply"], store=second)
    for op in ("generate", "approve"):
        decide(second, other, op)
    with pytest.raises(ValueError, match="原记录"):
        decide(second, other, "execute")
    assert second.claim("new-web") is None
    assert count(directory, "reply") == 1


def test_calendar_allocation_respects_shared_day_when_previous_slot_is_no_longer_current(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(manuscript("first"), 1, DAY)
    settle(first, "published")
    second = switch_slot(directory)
    now = datetime(2026, 12, 19, 2, tzinfo=UTC)
    with second.connection() as db:
        chosen, note = account_calendar.allocation(second, db, second.policy()[1], now, {"content_id": "other", "reviewed_at": now.isoformat()})
        assert not note
        assert datetime.fromisoformat(chosen).astimezone(ZoneInfo("Asia/Shanghai")).day == 20


def test_upgrade_recovers_original_identity_not_current_login_and_never_recharges(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(manuscript("published-before-upgrade"), 1, DAY)
    settle(first, "published")
    login(first, "new-owner")
    with directory.connection() as db:
        db.execute("DROP TABLE principal_charges")
        db.execute("DROP TABLE principal_targets")
    second = switch_slot(Workspaces(tmp_path))
    with pytest.raises(ActionDeferred, match="已发布"):
        second.reserve_action(manuscript("published-before-upgrade"), 1, DAY)
    with pytest.raises(ValueError, match="额度"):
        second.reserve_action(manuscript("another"), 1, DAY)
    with Workspaces(tmp_path).connection() as db:
        assert [r[0] for r in db.execute("SELECT principal FROM principal_charges")] == ["me"]
        assert db.execute("SELECT count(*) FROM charges WHERE kind='publish'").fetchone()[0] == 1


def test_upgrade_reconstructs_a_review_receipt_without_the_original_message_body(tmp_path, monkeypatch):
    directory = Workspaces(tmp_path)
    store, identity = prepare(tmp_path, monkeypatch, "reply", ["reply"], store=directory.store())
    login(store)
    for op in ("generate", "approve", "execute"):
        decide(store, identity, op)
    claimed = store.claim("web")
    store.acknowledge(claimed["id"], "web", {"state": "confirmed", "verified": {"reply": "published"}})
    with directory.connection() as db:
        db.execute("DROP TABLE principal_charges")
        db.execute("DROP TABLE principal_targets")
    other = switch_slot(Workspaces(tmp_path))
    with pytest.raises(ValueError, match="原记录"):
        other.reserve_action(action(kind="reply", target="incoming"), 1, DAY)
    with other.connection() as db:
        records = db.execute("SELECT * FROM directory.principal_targets").fetchall()
        assert len(records) == 1 and records[0]["operation"] == "reply"
        assert "incoming" not in str(dict(records[0]))


@pytest.mark.parametrize("state", ["unknown", "logged_out", "verification"])
def test_legacy_client_must_still_have_current_login_evidence(tmp_path, state):
    from plugins.operations.business_run import permit_submit
    store = setup(Workspaces(tmp_path))
    store.reserve_action(action(), 1, DAY)
    cmd = store.claim("web")
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": state})
    with store.connection() as db, pytest.raises(ValueError, match="账号"):
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, cmd["id"], "web", store.scope["run_epoch"])


def test_regular_comments_share_budget_and_rollback_both_indexes(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    first.reserve_action(action(), 1, DAY)
    settle(first, "confirmed")
    other = switch_slot(directory)
    with directory.connection() as db:
        db.execute("UPDATE preferences SET data=json_set(data,'$.comment',1) WHERE id='limits'")
    with pytest.raises(ValueError, match="共享额度"):
        other.reserve_action(action(target="different"), 1, DAY)
    with other.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_claims WHERE topic_id=?", (other.scope["id"],)).fetchone()
        assert not db.execute("SELECT 1 FROM directory.principal_targets WHERE topic=?", (other.scope["id"],)).fetchone()
    assert count(directory, "comment") == 1


def test_custom_calendar_cannot_be_bypassed_by_rebinding_the_same_principal(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    calendar = account_calendar.configure(first, dict(
        revision=0, account=first.scope["account"], mode="delay", timezone="Asia/Shanghai", limit=0, delay_minutes=15))
    second = switch_slot(directory)
    with second.connection() as db:
        current = account_calendar.settings(second, db, second.policy()[1])
        assert current["limit"] == 0 and current["revision"] == calendar["revision"]
        assert automatic_schedule.capacity(second, second.policy()[1], DAY, db) == 0
    with pytest.raises(ValueError, match="额度"):
        second.reserve_action(manuscript("cannot-bypass"), 1, DAY)
    login(second, "another")
    with second.connection() as db:
        assert account_calendar.settings(second, db, second.policy()[1])["revision"] == 0


def test_a_limit_lowered_after_claim_prevents_a_write_even_on_the_old_protocol(tmp_path):
    from plugins.operations.business_run import permit_submit

    store = setup(Workspaces(tmp_path))
    store.reserve_action(manuscript("queued"), 1)
    command = store.claim("web")
    account_calendar.configure(store, dict(
        revision=0, account=store.scope["account"], mode="delay", timezone="Asia/Shanghai", limit=0))
    with store.connection() as db, pytest.raises(ValueError, match="额度"):
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, command["id"], "web", store.scope["run_epoch"])


def test_shared_calendar_update_is_bound_to_the_login_that_loaded_it(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    store = setup(Workspaces())
    path = "/api/plugins/operations/account/publication-calendar"
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        current = client.get(path, params=params).json()
        assert current["shared_principal"] and current["used"] == 0
        login(store, "another")
        stale = client.put(path, params=params, json={**current, "limit": 0})
        assert stale.status_code == 400
        assert client.get(path, params=params).json()["revision"] == 0


def test_platform_and_private_conversation_are_separate_target_namespaces(tmp_path):
    from plugins.operations.execution import principals
    directory = Workspaces(tmp_path)
    first = setup(directory)
    with first.connection() as db:
        dm = {**action(kind="dm"), "item": {"thread_id": "first"}}
        principals.record(db, first.scope["account"], first.scope["id"], dm, None, "record")
        principals.check(db, "other", {**dm, "platform": "zhihu"})
        principals.check(db, "other", {**dm, "item": {"thread_id": "second"}})
        with pytest.raises(ValueError, match="原记录"):
            principals.check(db, "other", dm)


def test_reopen_after_legacy_writes_recovers_only_their_original_ledger_owner(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    slot, topic = first.scope["account"], first.scope["id"]
    target = action(target="from-older-client")
    with first.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO actions VALUES ('old',?,1,'comment','legacy','confirmed',?,'{}','date')",
                   (DAY, json.dumps(target)))
        db.execute("INSERT INTO directory.charges VALUES (?,?,'comment',1,?,?)",
                   (topic + ":old", DAY, topic, slot))
        db.execute("INSERT INTO directory.account_actions VALUES (?,?,'old','comment','confirmed')", (slot, topic))
    login(first, "someone-else")
    other = switch_slot(Workspaces(tmp_path))
    with pytest.raises(ValueError, match="原记录"):
        other.reserve_action(target, 1, DAY)
    with directory.connection() as db:
        assert db.execute("SELECT count(*) FROM principal_charges").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM principal_targets").fetchone()[0] == 1


def test_stale_topic_instance_cannot_reserve_into_a_replacement_slot(tmp_path):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id,identity) VALUES ('replacement','me')")
    link_account(directory, first.scope["business_id"], "replacement")
    with pytest.raises(ValueError, match="账号"):
        first.reserve_action(action(), 1, DAY)
    assert count(directory, "comment") == 0
