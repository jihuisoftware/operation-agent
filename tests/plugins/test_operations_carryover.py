"""Earlier operating days can carry unresolved actions into another topic's workday."""

from datetime import UTC, date, datetime, timedelta
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import attention, service, topic_summary
from plugins.operations.policy import local_day
from plugins.operations.store import encoded
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def topics(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    directory = Workspaces()
    first = directory.store()
    business = first.scope["business_id"]
    second = directory.store(business, directory.create("第二个主题", business=business)["topic_id"])
    for store, zone in ((first, "Asia/Shanghai"), (second, "America/Los_Angeles")):
        version, policy = store.policy()
        policy.update(
            enabled=True,
            topic=store.scope["name"],
            goal="核对跨日动作",
            timezone=zone,
            work_start="08:00",
            work_end="20:00",
        )
        policy["modules"]["research"] = True
        store.configure(policy, version)
    return first, second


def insert(store, key, day, kind="comment", state="unknown", *, result=None, debug=False):
    private = "仅限原记录的文字"
    data = {"target": private, "item": {"text": private}, "account_id": "internal-user"}
    if debug:
        data["debug_id"] = "debug:older"
    with store.connection() as db:
        db.execute(
            "INSERT INTO actions VALUES (?,?,1,?,?,'queued',?,'{}',?)",
            (key, day, kind, private + key, encoded(data), day + "T10:00:00Z"),
        )
        db.execute(
            "UPDATE actions SET state=?,result=? WHERE id=?",
            (state, encoded(result or {"evidence": private}), key),
        )


def summary(store, moment):
    return topic_summary.topic_row(store.workspace, store.scope, moment)["carryover"]


def test_day_is_local_and_summary_retains_the_separate_publication_badge(topics):
    moment = datetime(2026, 11, 5, 1, 30, tzinfo=UTC)
    for store in topics:
        insert(store, "same", "2026-11-04")
        insert(store, "publish", "2026-11-04", "publish", "submitted")
        insert(store, "today", "2026-11-05", "reply")
        insert(store, "old", "2026-11-03", "follow")
        insert(store, "manual", "2026-11-02", state="confirmed")
        insert(store, "preview", "2026-11-03", debug=True)
        insert(store, "held", "2026-11-03", state="blocked")
        insert(
            store,
            "visible",
            "2026-11-03",
            "publish",
            "submitted",
            result={
                "publication": {"execution": "verified", "platform": "published", "content": "incomplete"},
                "evidence": "known",
            },
        )
        insert(
            store,
            "missing",
            "2026-11-03",
            "publish",
            "unknown",
            result={
                "last_check": {
                    "error_code": "PUBLICATION_NOT_VISIBLE",
                    "candidate_count": 0,
                    "manager_filters": ["已发布", "审核中", "未通过"],
                }
            },
        )
        assert topic_summary.topic_row(store.workspace, store.scope, moment)["unverified"] == {
            "count": 1,
            "oldest_day": "2026-11-04",
        }
    assert summary(topics[0], moment) == dict(
        day="2026-11-05", count=3, publications=1, interactions=2, oldest_day="2026-11-03"
    )
    assert summary(topics[1], moment) == dict(
        day="2026-11-04", count=1, publications=0, interactions=1, oldest_day="2026-11-03"
    )


def test_paged_history_is_scoped_and_read_only_until_the_original_action_is_checked(topics):
    from hermes_cli import web_server

    first, other = topics
    day = min(local_day(store.policy()[1]) for store in topics)
    yesterday = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    for i in range(27):
        insert(first, f"old{i}", yesterday)
    insert(first, "private", yesterday, "dm", "submitted")
    insert(first, "today", day)
    insert(other, "old1", yesterday)
    path = "/api/plugins/operations/attention/carryover"

    def scope(store):
        return dict(business_id=store.scope["business_id"], topic_id=store.scope["id"], day=day)

    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope(first)).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def read(store, **params):
            response = client.get(path, params={**scope(store), **params})
            assert response.status_code == 200, response.text
            return response.json()

        page = read(first)
        assert page["day"] == day and page["total"] == 28 and len(page["items"]) == 25
        assert page["scope"] == {"business_id": first.scope["business_id"], "topic_id": first.scope["id"]}
        assert page["items"][0]["kind"] == "dm" and "id" not in page["items"][0]
        assert page["items"][1]["timing"]["first_check_seconds"] is None
        more = read(first, before=page["next"])
        assert more["next"] is None and more["total"] == 28
        rows = page["items"] + more["items"]
        assert {r["id"] for r in rows if "id" in r} == {f"old{i}" for i in range(27)}
        assert all(
            token not in json.dumps(rows, ensure_ascii=False)
            for token in ("private", "internal-user", "仅限原记录的文字")
        )
        with first.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        with pytest.raises(ValueError, match="未知结果"):
            service.retry_action(first, "old1")
        service.resolve_action(first, "old1", "confirmed", "人工查到原评论")
        assert read(first)["total"] == 27 and read(other)["total"] == 1
        assert not attention.listing(first, "unverified", record="old1")["items"]
        with first.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        for invalid in ({"day": "2999-01-01"}, {"day": "x"}, {"before": -1}, {"record": "other"}):
            assert client.get(path, params={**scope(first), **invalid}).status_code == 400
