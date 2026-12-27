"""One local reminder per active topic and operating day. No queueing of external work."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import time

import pytest
from starlette.testclient import TestClient

from plugins.operations import readiness, service, workspace_broker
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_carryover as pending

topics = pending.topics
insert = pending.insert


@pytest.fixture
def clock(monkeypatch):
    tick = [datetime(2026, 11, 5, 1, 30, tzinfo=UTC)]
    monkeypatch.setattr(time, "time", lambda: tick[0].timestamp())

    def advance(**kwargs):
        tick[0] += timedelta(**kwargs)

    return advance


def poll(store, worker="desk", **fields):
    data = dict(
        account_id=store.scope["account"],
        worker=worker,
        busy=False,
        operator_notices=True,
        carryover_notices=True,
    )
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.post("/api/plugins/operations/workspaces/worker/poll", json={**data, **fields})
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["command"]
    return [r for r in result["operator_notices"] if "carryover_day" in r]


def test_refresh_filters_per_topic_local_day_and_keeps_unconfirmed_work_out_of_the_queue(topics, clock):
    first, other = topics
    for store in topics:
        insert(store, "unresolved", "2026-11-04")
        insert(store, "draft", "2026-11-04", "publish", "submitted")
        insert(store, "later", "2026-11-05", "follow")
        insert(store, "debug", "2026-11-03", debug=True)
    assert not poll(first, carryover_notices=False)
    clock(seconds=10)
    assert not poll(first, wake_only=True)
    clock(seconds=10)
    assert not poll(first, operator_notices=False)
    clock(seconds=10)
    (item,) = poll(first)
    assert item["scope"] == {"business_id": first.scope["business_id"], "topic_id": first.scope["id"]}
    assert item["carryover_day"] == "2026-11-05" and "2 条" in item["message"] and "不重发" in item["message"]
    assert all(
        s not in json.dumps(item, ensure_ascii=False)
        for s in ("unresolved", "draft", "internal-user", "仅限原记录的文字")
    )
    assert not poll(first, notice_ack=[item["id"]])
    clock(seconds=60)
    assert not poll(first)
    clock(hours=15)
    (next_item,) = poll(first)
    assert next_item["scope"]["topic_id"] == other.scope["id"] and next_item["carryover_day"] == "2026-11-05"
    assert not poll(first, notice_ack=[next_item["id"]])
    clock(hours=9)
    (later,) = poll(first)
    assert later["scope"] == item["scope"] and later["id"] != item["id"] and "3 条" in later["message"]
    for store in topics:
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
            assert not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone()


def test_disconnect_rechecks_evidence_and_only_current_worker_can_acknowledge(topics, clock):
    first, _ = topics
    insert(first, "first", "2026-11-02")
    insert(first, "second", "2026-11-03")
    (notice,) = poll(first)
    assert not poll(first, "foreign", notice_ack=[notice["id"]])
    clock(seconds=12)
    assert not poll(first, "foreign")
    service.resolve_action(first, "first", "confirmed", "人工核对原帖")
    clock(seconds=46)
    (again,) = poll(first, "next")
    assert again["id"] == notice["id"] and "1 条" in again["message"]
    assert not poll(first, "desk", notice_ack=[notice["id"]])
    clock(seconds=46)
    (repeated,) = poll(first, "next")
    assert repeated["id"] == notice["id"]
    service.resolve_action(first, "second", "confirmed", "人工核对原帖")
    clock(seconds=50)
    assert not poll(first, "desk")
    assert not pending.summary(first, datetime(2026, 11, 5, 2, tzinfo=UTC))["count"]


def test_paused_plan_and_manual_takeover_delay_the_alert_but_never_acknowledge_it(topics, clock):
    first, _ = topics
    insert(first, "pending", "2026-11-02")
    version, policy = first.policy()
    first.configure(dict(policy, paused=True), version)
    assert not poll(first)
    first.configure(policy, version + 1)
    readiness.takeover(first, "desk", True)
    clock(seconds=6)
    assert not poll(first, takeover=True)
    readiness.takeover(first, "desk", False)
    clock(seconds=7)
    assert not poll(first, busy=True)
    clock(seconds=7)
    (reminder,) = poll(first)
    assert not poll(first, notice_ack=[reminder["id"]])
    first.workspace.update_state("businesses", first.scope["business_id"], "pause")
    clock(seconds=46)
    assert not poll(first)
    first.workspace.update_state("businesses", first.scope["business_id"], "resume")
    clock(seconds=20)
    assert not poll(first)


def test_competing_windows_claim_once_and_idle_polls_keep_topic_hints(topics, clock, monkeypatch):
    first, _ = topics
    insert(first, "first", "2026-11-02")
    account = first.scope["account"]

    def beat(worker):
        return workspace_broker.poll(Workspaces(), account, worker, False, notify=True, carryover=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(beat, ("w1", "w2")))
    claimed = [n for result in results for n in result["operator_notices"] if n.get("carryover_day")]
    assert len(claimed) == 1
    monkeypatch.setattr(Workspaces, "store", lambda *_: pytest.fail("空闲心跳不应重开主题库"))
    assert not beat("w1")["operator_notices"]


def test_one_failed_topic_receipt_does_not_block_its_neighbor_or_the_next_refresh(topics, clock):
    first, other = topics
    for store in topics:
        insert(store, "previous", "2026-11-02")
    clock(hours=24 - 1)  # 上海次日 08:30，洛杉矶当日 16:30。
    with first.workspace.connection() as db:
        db.execute(f"""CREATE TRIGGER fault BEFORE INSERT ON carryover_notices
                       WHEN NEW.topic='{first.scope["id"]}'
                       BEGIN SELECT RAISE(ABORT,'injected'); END""")
    (healthy,) = poll(first)
    assert healthy["scope"]["topic_id"] == other.scope["id"]
    with first.workspace.connection() as db:
        db.execute("DROP TRIGGER fault")
    clock(seconds=6)
    (recovered,) = poll(first, notice_ack=[healthy["id"]])
    assert recovered["scope"]["topic_id"] == first.scope["id"]


def test_regular_notices_keep_priority_and_acknowledgements_survive_optional_receipt_failure(topics, clock):
    from plugins.operations.operator_notices import enqueue

    first, _ = topics
    insert(first, "previous", "2026-11-02")
    with first.connection() as db:
        for n in range(6):
            enqueue(first, db, "review", str(n), f"审阅任务{n}")

    def beat(ack):
        result = workspace_broker.poll(
            first.workspace,
            first.scope["account"],
            "desk",
            False,
            notify=True,
            carryover=True,
            notice_ack=ack,
        )
        return result["operator_notices"]

    batch = beat([])
    assert len(batch) == 5 and all("carryover_day" not in n for n in batch)
    clock(seconds=6)
    last, reminder = beat([n["id"] for n in batch])
    assert last["message"].startswith("审阅任务") and reminder["carryover_day"] == "2026-11-05"
    with first.workspace.connection() as db:
        db.execute("""CREATE TRIGGER fault BEFORE UPDATE OF delivered ON carryover_notices
                      BEGIN SELECT RAISE(ABORT,'injected'); END""")
    assert not beat([last["id"], reminder["id"]])
    with first.workspace.connection() as db:
        db.execute("DROP TRIGGER fault")
    clock(seconds=46)
    (retry,) = beat([])
    assert retry["id"] == reminder["id"]
    assert not beat([retry["id"]])
    clock(seconds=46)
    assert not beat([])
