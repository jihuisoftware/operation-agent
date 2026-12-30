"""Verified web releases can guide planning without giving a model page data or authority."""

from datetime import UTC, datetime, timedelta
import json

import pytest

from plugins.operations import topic_feedback as feedback, topics, workflow
from plugins.operations.policy import local_day
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_site_publications as publication
from tests.plugins.operations_support import prepare_materials, record_agent_requests
from tests.plugins.test_operations_scheduled_inboxes import observe
from tests.plugins.test_operations_site_publications import (
    claim,
    permit,
    prepare,
    report,
    schedule,
)
from tests.plugins.test_operations_topic_agent import TOOLS
from tests.plugins.test_operations_topics import source

topic = publication.topic


def publish(store, *sites):
    schedule(store, *sites)
    for _ in sites:
        cmd = claim(store)
        prepare(store, cmd)
        permit(store, cmd)
        store.acknowledge(
            cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"]
        )


def choose(store, row, direction):
    return feedback.change(
        store, {"key": row["key"], "revision": row["revision"], "direction": direction}
    )


def prepare_topics(topic, monkeypatch):
    version, policy = topic.policy()
    policy["modules"].update(research=True, organize=True, topics=True)
    topic.configure(policy, version)
    version, policy = topic.policy()
    day = local_day(policy)
    source(topic, day)
    prepare_materials(topic, policy, day, monkeypatch)
    return version, policy, day


def test_distributed_title_is_opt_in_and_direction_follows_the_right_account(
    topic, monkeypatch
):
    version, policy, day = prepare_topics(topic, monkeypatch)
    publish(topic, "weibo", "douyin")
    items = {post["origin"]["site"]: post for post in feedback.catalog(topic)["items"]}
    assert set(items) == {"weibo", "douyin"}
    assert not any(
        post["metrics"] for post in items.values()
    )  # unscheduled totals have no observation window
    seen = []

    def answer(data):
        seen.append(data.get("site_feedback"))
        return {
            "topics": [
                {"title": "冷泡茶的茶水比例", "source_ids": ["source"]},
                {"title": "旧稿不能当来源", "source_ids": ["sample"]},
            ]
        }

    record_agent_requests(monkeypatch, answer, expected_tools=TOOLS)
    workflow.topics(topic, policy, day, version)
    assert seen == [None]
    choose(topic, items["weibo"], "reframe")
    workflow.topics(topic, policy, day, version)
    assert seen[-1] == [{"title": "春茶", "platform": "微博", "next_topic": "换个角度"}]
    assert [r["title"] for r in topics.catalog(topic)["candidates"]] == [
        "冷泡茶的茶水比例"
    ]
    # The two planning runs can outlast the window's initial heartbeat.
    topic.claim("desk", busy=True, web_protocol=1)
    observe(topic, "weibo", "other")
    assert topics.catalog(topic)["feedback_stale"]
    assert not topics.catalog(topic)["candidates"]
    with pytest.raises(DraftConflict):
        choose(topic, items["weibo"], "avoid")
    assert [r["origin"]["site"] for r in feedback.catalog(topic)["items"]] == ["douyin"]


def history(store, values):
    from plugins.operations import site_publications, site_publication_receipts
    from unittest.mock import patch

    policy = store.policy()[1]
    with store.connection() as db:
        row = json.loads(
            db.execute("SELECT data FROM objects WHERE kind='site_release'").fetchone()[
                0
            ]
        )
        content = json.loads(
            db.execute("SELECT data FROM objects WHERE id='sample'").fetchone()[0]
        )
        for i, value in enumerate(values):
            at = datetime.now(UTC) - timedelta(days=i + 2)
            key = "sample" if not i else f"prior-{i}"
            name = "春茶" if not i else f"旧茶{i}"
            if i:
                db.execute(
                    "INSERT INTO objects VALUES (?,'content',?,?)",
                    (key, json.dumps(dict(content, title=name)), at.isoformat()),
                )
            post = dict(
                row,
                id=row["id"] if not i else f"site-release:{i:032x}",
                content_id=key,
                title=name,
                first_seen=at.isoformat(),
                created=at.isoformat(),
            )
            measured = at + timedelta(hours=24)
            proof = dict(
                id=f"p{i}",
                url=post["origin"] + f"/article/p{i}",
                counts={"likes": value},
            )
            with (
                patch.object(
                    site_publication_receipts,
                    "now_iso",
                    return_value=measured.isoformat(),
                ),
                patch.object(
                    site_publication_receipts,
                    "local_day",
                    return_value=local_day(policy, measured),
                ),
            ):
                site_publication_receipts._sample(store, db, post, proof, 24)
            site_publications.save(db, post)


def test_auto_feedback_uses_prior_peers_and_invalidates_on_conflict(topic):
    publish(topic, "douyin")
    history(topic, [9, 0, 4, 50])
    first = feedback.catalog(topic)["items"][0]
    assert first["metrics"][0]["value"] == 9
    chosen = choose(topic, first, "auto_likes")["items"][0]
    assert chosen["comparison"]["median"] == 4
    assert chosen["comparison"]["direction"] == "extend"
    refs, notes = feedback.attach(topic, [], [])
    assert notes == [{"title": "春茶", "platform": "抖音", "next_topic": "继续深挖"}]
    with topic.connection() as db:
        assert feedback.current(topic, db, refs)
        measured = json.loads(
            db.execute("""SELECT data FROM objects WHERE kind='metric'
            AND json_extract(data,'$.content_id')='prior-1'""").fetchone()[0]
        )
        db.execute(
            "INSERT INTO objects VALUES ('conflict','metric',?,?)",
            (json.dumps(dict(measured, value=51)), measured["observed_at"]),
        )
        assert not feedback.current(topic, db, refs)
    assert feedback.attach(topic, [], []) == ([], [])
    assert not choose(topic, chosen, "")["items"][0]["direction"]


def test_baseline_change_during_topic_turn_drops_the_answer_before_saving(topic, monkeypatch):
    from plugins.operations.outcomes import StageSkipped

    version, policy, day = prepare_topics(topic, monkeypatch)
    publish(topic, "douyin")
    history(topic, [9, 0, 4, 50])
    choose(topic, feedback.catalog(topic)["items"][0], "auto_likes")

    def answer(data):
        assert data["site_feedback"] == [{"title": "春茶", "platform": "抖音", "next_topic": "继续深挖"}]
        with topic.connection() as db:
            db.execute("""UPDATE objects SET data=json_set(data,'$.value',23)
                        WHERE kind='metric' AND json_extract(data,'$.content_id')='prior-1'""")
        return {"topics": [{"title": "旧依据", "source_ids": ["source"]}]}

    requests = record_agent_requests(monkeypatch, answer, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="选题反馈"):
        workflow.topics(topic, policy, day, version)
    assert len(requests) == 1 and not topic.objects("brief")
    assert feedback.attach(topic, [], [])[1][0]["next_topic"] == "换个角度"


@pytest.mark.parametrize(("value", "direction"), [(3, "reframe"), (4, "")])
def test_automatic_direction_uses_like_for_like_samples_only(topic, value, direction):
    publish(topic, "weibo")
    history(topic, [value, 0, 4, 19])
    chosen = choose(topic, feedback.catalog(topic)["items"][0], "auto_likes")["items"][
        0
    ]
    assert chosen["comparison"]["direction"] == direction
    assert bool(feedback.attach(topic, [], [])[0]) == bool(direction)
    with topic.connection() as db:
        db.execute("""UPDATE objects SET data=json_set(data,'$.platform','douyin') WHERE kind='metric'
                   AND json_extract(data,'$.content_id')='prior-3'""")
    assert "不足三篇" in feedback.catalog(topic)["items"][0]["comparison"]["reason"]
    assert feedback.attach(topic, [], []) == ([], [])


def test_unverified_release_and_withdrawn_manuscript_never_guide_planning(topic):
    schedule(topic, "weibo")
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    topic.acknowledge(
        cmd["id"],
        "web",
        {"state": "unknown", "submitted": True},
        write_attempt=cmd["write_attempt"],
    )
    assert feedback.catalog(topic)["items"] == []
    publish(topic, "douyin")
    chosen = choose(topic, feedback.catalog(topic)["items"][0], "extend")["items"][0]
    refs, _ = feedback.attach(topic, [], [])
    assert len(refs) == 1
    with topic.connection() as db:
        db.execute(
            "UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id='sample'"
        )
        assert not feedback.current(topic, db, refs)
    with pytest.raises(DraftConflict):
        choose(topic, chosen, "reframe")
