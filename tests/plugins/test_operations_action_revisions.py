"""Desktop manual decisions belong to exactly the evidence the operator saw."""

import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import service
from tests.plugins import test_operations_carryover as pending

topics = pending.topics


@pytest.fixture
def api():
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def call(store, path, body=None, *, status=200, **params):
            scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
            response = client.request(
                "GET" if body is None else "POST",
                "/api/plugins/operations" + path,
                params={**scope, **params},
                json=body,
            )
            assert response.status_code == status, response.text
            return response.json()

        yield call


def test_manual_note_from_a_stale_window_cannot_discard_new_evidence_or_cross_topics(topics, api):
    first, other = topics
    for store in topics:
        pending.insert(store, "same", "2026-11-02")
    attention = api(first, "/attention/unverified", record="same")["items"][0]
    review = dict(state="confirmed", evidence="原帖只有一次")
    old = {**review, "action_revision": attention.get("action_revision")}
    with first.connection() as db:
        db.execute(
            "UPDATE actions SET result=? WHERE id='same'", (json.dumps({"evidence": "新的只读核对结果"}),)
        )
    path = "/actions/same/resolve"
    assert "刷新" in api(first, path, old, status=400)["detail"]
    assert "刷新" in api(other, path, old, status=400)["detail"]
    for invalid in ("", False, [], None, "bad"):
        api(first, path, {**review, "action_revision": invalid}, status=400)
    assert "data" not in attention
    changed = api(first, "/library/interactions", record="same")["actions"][0]["action_revision"]
    assert changed != old["action_revision"]
    for store in topics:
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM objects WHERE kind='manual_conclusion'").fetchone()
    api(first, path, {**review, "action_revision": changed})
    with first.connection() as db:
        history = json.loads(
            db.execute("SELECT data FROM objects WHERE kind='manual_conclusion'").fetchone()[0]
        )
        assert history["previous_result"]["evidence"] == "新的只读核对结果"
    # Desktops predating the version field can still submit an ordinary conclusion.
    api(other, path, review)


def test_publication_retry_is_bound_to_the_specific_manual_conclusion(topics, api):
    first, _ = topics
    pending.insert(first, "post", "2026-11-02", "publish", "submitted")
    path = "/actions/post/"
    note = dict(state="confirmed_not_published", evidence="核对原稿")
    publication = api(first, "/library/content", filter="published", compact=True)["actions"][0]
    assert "data" not in publication and "result" not in publication
    revision = publication["action_revision"]
    assert revision == api(first, "/content/publications/post")["action"]["action_revision"]
    assert revision == api(first, "/library/content", filter="published")["actions"][0]["action_revision"]
    request = {**note, "action_revision": revision}
    fresh = api(first, path + "resolve", request)["result"]["action_revision"]
    assert fresh != revision
    assert fresh == api(first, "/content/publications/post")["action"]["action_revision"]
    assert "刷新" in api(first, path + "resolve", request, status=400)["detail"]
    service.resolve_action(first, "post", "confirmed_not_published", "其他窗口补充的人工结论")
    assert "变化" in api(first, path + "retry", {"action_revision": fresh}, status=400)["detail"]
    with first.connection() as db:
        assert db.execute("SELECT count(*) FROM objects WHERE kind='manual_conclusion'").fetchone()[0] == 2
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_cancel_uses_the_queued_action_the_operator_reviewed(topics, api):
    first, _ = topics
    pending.insert(first, "one", "2026-11-02", state="queued")

    def current():
        return {"action_revision": api(first, "/library/interactions")["actions"][0]["action_revision"]}

    previous = current()
    with first.connection() as db:
        db.execute("UPDATE actions SET version=version+1 WHERE id='one'")
    assert "变化" in api(first, "/actions/one/cancel", previous, status=400)["detail"]
    api(first, "/actions/one/cancel", current())
    with first.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id='one'").fetchone()[0] == "cancelled"


def test_matching_interaction_revision_queues_only_one_new_attempt(topics, api):
    from tests.plugins.test_operations import action, enable

    first, _ = topics
    version, _ = enable(first)
    identity = first.reserve_action(action(), version)
    first.enqueue("interact", action(), identity)
    command = first.claim("desk")
    first.acknowledge(command["id"], "desk", {"state": "unknown"})
    previous = api(first, "/attention/unverified", record=identity)["items"][0]["action_revision"]
    path = "/actions/" + identity
    response = api(
        first,
        path + "/resolve",
        dict(state="confirmed_not_published", evidence="原帖无该评论", action_revision=previous),
    )
    request = {"action_revision": response["result"]["action_revision"]}
    assert api(first, path + "/retry", request)["result"]
    api(first, path + "/retry", request, status=400)
    with first.connection() as db:
        assert (
            db.execute("SELECT count(*) FROM commands WHERE kind='interact' AND state='queued'").fetchone()[0]
            == 1
        )
