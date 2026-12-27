"""Earlier manual replies and executed notification plans share a read-only topic queue."""

from datetime import UTC, datetime, timedelta
import json

from starlette.testclient import TestClient

from plugins.operations import attention, messages, readiness, site_reply_checks
from plugins.operations.dashboard import message_api
from plugins.operations.policy import local_day
from tests.plugins import test_operations_carryover as actions
from tests.plugins import test_operations_carryover_notices as alerts
from tests.plugins import test_operations_site_comment_origin as origin
from tests.plugins.test_operations_message_review import decide, prepare
from tests.plugins.test_operations_notification_quality import request
from tests.plugins.test_operations_site_reply import decision
from tests.plugins.test_operations_site_reply_checks import conclusion, hold

lesson = origin.lesson
topics = actions.topics
clock = alerts.clock
MOMENT = datetime(2026, 11, 5, 1, 30, tzinfo=UTC)


def queue(store):
    return attention.listing(store, "carryover", day="2026-11-05")


def approve(store, tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=store)
    day = ["2026-11-03"]
    monkeypatch.setattr("plugins.operations.message_review.local_day", lambda *_: day[0])
    decide(store, ident, "generate")
    decide(store, ident, "approve")
    return ident, day


def test_count_per_notification_and_only_its_unresolved_steps(topics, tmp_path, monkeypatch):
    store, peer = topics
    ident, day = approve(store, tmp_path, monkeypatch)
    assert not queue(store).get("inbox")
    work = request(store, ident, "execute")
    assert not queue(store).get("inbox")
    store.acknowledge(work["id"], "worker", {"state": "unknown", "submitted": True})
    (item,) = queue(store)["inbox"]["items"]
    assert item["steps"] == ["like", "reply"]
    assert item["id"] == ident and item["platform"] == "xiaohongshu" and item["source"] == "reply"
    assert not queue(peer).get("inbox")
    actions.insert(store, "manual", "2026-11-02", "publish", "unknown")
    day[0] = "2026-11-05"
    pending = request(store, ident, "verify_review")
    assert queue(store)["inbox"]["items"][0]["checking"]
    store.acknowledge(pending["id"], "worker", {"state": "unknown", "verified": {"like": "private-proof"}})
    page = queue(store)
    assert page["total"] == 1 and page["items"][0]["id"] == "manual"
    (current,) = page["inbox"]["items"]
    assert current["day"] == "2026-11-03" and current["steps"] == ["reply"] and not current["checking"]
    assert actions.summary(store, MOMENT)["inbox"] == dict(
        total=1, manual=0, approved=1, oldest_day="2026-11-03"
    )
    raw = json.dumps(page, ensure_ascii=False)
    assert all(
        word not in raw for word in ("private-proof", "问题", "答复", "incoming", work["id"], pending["id"])
    )
    verify = request(store, ident, "verify_review")
    store.acknowledge(verify["id"], "worker", {"state": "confirmed", "verified": {"reply": "done"}})
    assert not queue(store).get("inbox")
    assert "inbox" not in actions.summary(store, MOMENT)


def test_definite_absence_and_retry_today_do_not_revive_a_past_wait(topics, tmp_path, monkeypatch):
    store, _ = topics
    ident, day = approve(store, tmp_path, monkeypatch)
    first = request(store, ident, "execute")
    store.acknowledge(first["id"], "worker", {"state": "unknown", "verified": {"reply": "done"}})
    probe = request(store, ident, "verify_review")
    store.acknowledge(probe["id"], "worker", {"state": "failed", "not_applied": ["like"]})
    assert not queue(store).get("inbox")
    day[0] = "2026-11-05"
    retry = request(store, ident, "retry_review")
    store.acknowledge(retry["id"], "worker", {"state": "unknown", "submitted": True})
    assert not queue(store).get("inbox")
    tomorrow = attention.listing(store, "carryover", day="2026-11-06")
    (row,) = tomorrow["inbox"]["items"]
    assert row["day"] == "2026-11-05" and row["steps"] == ["like"]


def test_reported_time_uses_topic_timezone_and_a_new_report_gets_a_new_day(lesson, monkeypatch):
    store, _, row, other = origin.setup(lesson)
    when = ["2026-11-04T15:59:59+00:00"]
    monkeypatch.setattr(site_reply_checks, "now_iso", lambda: when[0])
    previous = hold(row)
    when[0] = "2026-11-04T16:00:00+00:00"
    message_api.update(other["id"], decision(other, "site_author", text="另一份答复", confirmed=True))
    hold(message_api.detail(other["id"]))
    manual = queue(store)["inbox"]
    assert manual["total"] == 1 and manual["manual"] == 1
    (item,) = manual["items"]
    assert item["id"] == row["id"] and item["platform"] == row["platform"] and item["day"] == "2026-11-04"
    assert item["source"] == "reply" and item["manual"] and item["steps"] == ["reply"]
    assert actions.summary(store, MOMENT)["inbox"]["manual"] == 1
    raw = json.dumps(manual, ensure_ascii=False)
    assert all(
        value not in raw
        for value in (
            origin.REPLY,
            origin.TEXT,
            row["account"],
            row["target"],
            "site_origin",
            "review",
            "proof",
        )
    )
    message_api.update(row["id"], conclusion(previous, "not_sent", "在网站确认没有提交"))
    back = message_api.detail(row["id"])
    message_api.update(row["id"], decision(back, "site_review", text="新答复"))
    hold(message_api.detail(row["id"]))
    assert not queue(store).get("inbox")
    assert attention.listing(store, "carryover", day="2026-11-06")["inbox"]["manual"] == 2


def test_manual_only_notice_is_gated_and_rechecked_after_disconnect(clock, lesson, monkeypatch):
    store, _, row, _ = origin.setup(lesson)
    monkeypatch.setattr(site_reply_checks, "now_iso", lambda: "2026-11-03T07:00:00Z")
    pending = hold(row)
    assert not alerts.poll(store, carryover_inbox=True, takeover=True)
    readiness.takeover(store, lesson[2]["worker"], False)
    clock(seconds=10)
    assert not alerts.poll(store)
    clock(seconds=10)
    (notice,) = alerts.poll(store, carryover_inbox=True)
    assert "跨日待核对 1 条" in notice["message"] and "2026-11-03" in notice["message"]
    assert origin.TEXT not in str(notice) and origin.REPLY not in str(notice) and row["id"] not in str(notice)
    message_api.update(row["id"], conclusion(pending, "stop", "暂未确认，停止处理"))
    clock(seconds=50)
    assert not alerts.poll(store, "restarted", carryover_inbox=True)
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()


def test_inbox_pagination_is_independent_of_actions_and_never_consumes_a_check(lesson, monkeypatch):
    from hermes_cli import web_server

    store, call, login, _ = lesson
    origin.pages.save_pull_platforms({"platforms": [login["platform"]]})
    origin.pages.teach(call, origin.RULE)
    rows = [[f"comment-{n}", f"新收到的评论 {n}"] for n in range(27)]
    ready = call("prepare", rule=origin.RULE, prior=call(rule=origin.RULE))
    permit = call("seal", rule=origin.RULE, prior=ready, fingerprint=origin.stamp(rows))
    assert call("receive", rule=origin.RULE, prior=permit, rows=rows)["added"] == 27
    policy = store.policy()[1]
    today = local_day(policy)
    at = datetime.now(UTC) - timedelta(days=2)
    monkeypatch.setattr(site_reply_checks, "now_iso", lambda: at.isoformat())
    ids = {
        item["id"]
        for page in (1, 2, 3)
        for item in messages.listing(
            store, account_view=True, platform=login["platform"], kind="reply", page=page
        )["items"]
    }
    assert len(ids) == 27
    for ident in ids:
        message_api.update(
            ident, decision(message_api.detail(ident), "site_author", text=origin.REPLY, confirmed=True)
        )
        hold(message_api.detail(ident))
    actions.insert(store, "kept", local_day(policy, at), "comment")
    path = "/api/plugins/operations/attention/carryover"
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"], day=today)
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        first = client.get(path, params=scope).json()
        assert first["inbox"]["total"] == 27 and len(first["inbox"]["items"]) == 25
        more = client.get(path, params={**scope, "inbox_before": first["inbox"]["next"]}).json()
        assert more["next"] is None
        (original,) = first["items"]
        (same,) = more["items"]
        assert original["id"] == same["id"] == "kept"
        assert original["cursor"] == same["cursor"]
        assert original["timing"]["started"] == same["timing"]["started"]
        assert more["inbox"]["next"] is None
        combined = first["inbox"]["items"] + more["inbox"]["items"]
        assert len(combined) == len(ids) and {r["id"] for r in combined} == ids
        assert "新收到的评论" not in json.dumps(combined, ensure_ascii=False)
        assert client.get(path, params={**scope, "inbox_before": -1}).status_code == 400
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_mixed_notice_is_combined_and_reclaimed_with_fresh_count(clock, lesson, monkeypatch):
    store, _, row, _ = origin.setup(lesson)
    monkeypatch.setattr(site_reply_checks, "now_iso", lambda: "2026-11-03T07:00:00Z")
    pending = hold(row)
    actions.insert(store, "attempt", "2026-11-04", "comment", "submitted")
    readiness.takeover(store, lesson[2]["worker"], False)
    clock(seconds=10)
    (notice,) = alerts.poll(store, carryover_inbox=True)
    assert "跨日待核对 2 条" in notice["message"] and "2026-11-03" in notice["message"]
    message_api.update(row["id"], conclusion(pending, "replied", "原评论下已看到本人答复"))
    assert not alerts.poll(store, "other", carryover_inbox=True)
    clock(seconds=46)
    (corrected,) = alerts.poll(store, "other", carryover_inbox=True)
    assert (
        notice["id"] == corrected["id"]
        and "1 条" in corrected["message"]
        and "2026-11-04" in corrected["message"]
    )
    assert not alerts.poll(store, "other", carryover_inbox=True, notice_ack=[corrected["id"]])
    clock(seconds=60)
    assert not alerts.poll(store, "again", carryover_inbox=True)


def test_no_inbox_is_created_by_queries_and_missing_ownership_is_not_guessed(topics, tmp_path, monkeypatch):
    store, _ = topics

    def exists():
        with store.connection() as db:
            return db.execute(
                "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
            ).fetchone()

    assert not exists()
    assert not actions.summary(store, MOMENT)["count"] and not queue(store).get("inbox")
    assert not exists()
    ident, _ = approve(store, tmp_path, monkeypatch)
    command = request(store, ident, "execute")
    store.acknowledge(command["id"], "worker", {"state": "unknown"})
    assert queue(store)["inbox"]["total"] == 1
    with store.connection() as db:
        db.execute(
            "UPDATE commands SET payload=json_set(payload,'$.account_id','unrelated') WHERE id=?",
            (command["id"],),
        )
    assert not queue(store).get("inbox")


def test_heartbeat_work_does_not_grow_with_completed_messages_or_commands(
    topics, tmp_path, monkeypatch, record_property
):
    from plugins.operations.execution import carryover_inbox

    store, _ = topics
    ident, _ = approve(store, tmp_path, monkeypatch)
    command = request(store, ident, "execute")
    store.acknowledge(command["id"], "worker", {"state": "unknown", "submitted": True})
    policy = store.policy()[1]

    with store.connection() as db:

        def measure():
            steps = [0]

            def step():
                steps[0] += 1
                return 0

            db.set_progress_handler(step, 1)
            try:
                result = carryover_inbox.backlog(store, db, policy, "2026-11-05")
            finally:
                db.set_progress_handler(None, 0)
            return result, steps[0]

        expected, small = measure()
        assert expected["total"] == 1
        db.executemany(
            """INSERT INTO directory.inbound_messages
                (id,slot,account,kind,target,topic,status,item,created,updated)
                VALUES (?,?,'me','reply',?,?,'handled','{}',datetime('now'),datetime('now'))""",
            ((f"{n:064x}", store.scope["account"], str(n), store.scope["id"]) for n in range(5000)),
        )
        db.executemany(
            """INSERT INTO commands VALUES (?,NULL,'message_review','{}','completed',NULL,0,'{}')""",
            ((str(n),) for n in range(5000)),
        )
        actual, large = measure()
        assert actual == expected
        db.execute("UPDATE directory.inbound_messages SET status='handled' WHERE id=?", (ident,))
        empty, idle = measure()
        assert not empty
        record_property("sqlite_vm_steps", json.dumps(dict(before=small, after=large, idle=idle)))
        assert max(large, idle) < small * 3


def test_zhihu_notice_requires_the_right_platform_and_excludes_debug(topics, monkeypatch):
    store, peer = topics
    version, policy = store.policy()
    policy.update(enabled=True, notification_platforms=["zhihu"])
    policy["modules"]["dm"] = True
    store.configure(policy, version)
    messages.read_items(
        store,
        "reply",
        "private-actor",
        [{"id": "question-1", "text": "private-question"}],
        auto=False,
        day="2026-11-03",
        platform="zhihu",
    )
    key = messages.listing(store)["items"][0]["id"]
    monkeypatch.setattr(
        "plugins.operations.workflow.generate",
        lambda *_: dict(actions=["reply"], reply="private-answer", reason="private-reason"),
    )
    monkeypatch.setattr("plugins.operations.message_review.local_day", lambda *_: "2026-11-04")
    decide(store, key, "generate")
    decide(store, key, "approve")
    command = request(store, key, "execute")
    store.acknowledge(command["id"], "worker", {"state": "unknown", "submitted": True})
    (notice,) = queue(store)["inbox"]["items"]
    assert notice["platform"] == "zhihu" and notice["steps"] == ["reply"] and notice["id"] == key
    assert "private-" not in str(notice)
    assert not queue(peer).get("inbox")
    with store.connection() as db:
        db.execute(
            "UPDATE commands SET payload=json_set(payload,'$.platform','xiaohongshu') WHERE id=?",
            (command["id"],),
        )
    assert not queue(store).get("inbox")
    with store.connection() as db:
        db.execute(
            "UPDATE commands SET payload=json_set(payload,'$.platform','zhihu') WHERE id=?", (command["id"],)
        )
        db.execute(
            "UPDATE directory.inbound_messages SET item=json_set(item,'$.debug_id','debug:check') WHERE id=?",
            (key,),
        )
    assert not queue(store).get("inbox")
