"""Only eligible and independent, previously published works inform a local topic comparison."""
from base64 import b64decode
from datetime import UTC, datetime, timedelta
import json

import pytest

from plugins.operations import topic_feedback as feedback
from plugins.operations.workspace_resources import withdraw_asset
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_site_publications as publication
from tests.plugins.test_operations_site_topic_feedback import choose, history, publish

topic = publication.topic


def first(store):
    return feedback.catalog(store)["items"][0]


def test_withdrawal_and_reauthorization_do_not_reactivate_an_old_edition(topic):
    publish(topic, "douyin")
    row = choose(topic, first(topic), "extend")["items"][0]
    refs, notes = feedback.attach(topic, [], [])
    assert notes == [{"title": "春茶", "platform": "抖音", "next_topic": "继续深挖"}]
    original = topic.objects("site_release")
    image, = original[0]["media"]
    withdraw_asset(topic, image)
    assert feedback.catalog(topic)["items"] == []
    assert feedback.attach(topic, [], []) == ([], [])
    with topic.connection() as db:
        assert not feedback.current(topic, db, refs)
    with pytest.raises(DraftConflict):
        choose(topic, row, "reframe")
    topic.add_asset("茶.png", b64decode(publication.COVER), True)
    assert not feedback.catalog(topic)["items"]
    assert topic.objects("site_release") == original


def test_media_order_is_bound_for_every_site_and_a_stale_request_cannot_restore_feedback(topic):
    from plugins.operations.outcomes import StageSkipped
    from tests.plugins.test_operations_portable_assets import photo

    extra = topic.add_asset("第二张.png", photo("red"), True)
    with topic.connection() as db:
        db.execute("""UPDATE objects SET data=json_insert(data,'$.asset_ids[#]',?) WHERE id='sample'""", (extra,))
    publish(topic, "douyin", "weibo")
    original, other = feedback.catalog(topic)["items"]
    row = next(item for item in choose(topic, original, "extend")["items"] if item["key"] == original["key"])
    refs, _ = feedback.attach(topic, [], [])
    assert len(refs) == 1 and not other["direction"]
    with topic.connection() as db:
        db.execute("""UPDATE objects SET data=json_set(data,'$.asset_ids',
                      json_array(json_extract(data,'$.asset_ids[1]'),json_extract(data,'$.asset_ids[0]')))
                      WHERE id='sample'""")
        with pytest.raises(StageSkipped, match="选题反馈"):
            feedback.check(topic, db, refs)
    assert not feedback.catalog(topic)["items"]
    with pytest.raises(DraftConflict):
        choose(topic, row, "auto_likes")
    assert len(topic.objects("site_release")) == 2


def test_same_text_with_changed_source_is_excluded_but_an_unrelated_plan_save_is_not(topic):
    source = topic.put("source", {"title": "茶室记录", "text": "冲泡前温杯。"})
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.source_ids',json_array(?)) WHERE id='sample'", (source,))
    publish(topic, "weibo")
    choose(topic, first(topic), "avoid")
    original = feedback.attach(topic, [], [])
    assert original[0]
    version, policy = topic.policy()
    topic.configure({**policy, "goal": "另一组采访"}, version)
    assert feedback.attach(topic, [], []) == original
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text','不再预热茶杯。') WHERE id=?", (source,))
        assert not feedback.current(topic, db, original[0])
    assert not feedback.catalog(topic)["items"]


def test_three_comparators_are_distinct_and_explainable_without_sending_peer_titles(topic):
    publish(topic, "douyin")
    history(topic, [9, 0, 80, 50, 4], roots={1: "shared", 2: "shared"})
    current = choose(topic, first(topic), "auto_likes")["items"][0]
    comparison = current["comparison"]
    assert comparison["median"] == 4 and comparison["direction"] == "extend"
    assert [(p["title"], p["value"]) for p in comparison["peers"]] == [
        ("旧茶1", 0), ("旧茶3", 50), ("旧茶4", 4)
    ]
    assert all(set(p) == {"day", "title", "value"} for p in comparison["peers"])
    refs, notes = feedback.attach(topic, [], [])
    assert notes == [{"title": "春茶", "platform": "抖音", "next_topic": "继续深挖"}]
    assert len(refs) == 1
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='prior-1'")
        assert not feedback.current(topic, db, refs)
    assert first(topic)["comparison"]["direction"] == "reframe"


def test_another_edition_of_this_work_is_not_its_own_comparator(topic):
    publish(topic, "weibo")
    history(topic, [9, 0, 4, 50], roots={1: "sample"})
    result = choose(topic, first(topic), "auto_likes")["items"][0]["comparison"]
    assert not result["direction"] and "不足三篇" in result["reason"]
    assert feedback.attach(topic, [], []) == ([], [])


@pytest.mark.parametrize("edit", [{"editorial_hold": {"at": "now"}}, {"revoked": True}, {"asset_ids": []}])
def test_unchanged_caption_alone_is_not_an_eligible_edition(topic, edit):
    publish(topic, "weibo")
    choose(topic, first(topic), "extend")
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_patch(data,?) WHERE id='sample'", (json.dumps(edit),))
    assert not feedback.catalog(topic)["items"]
    assert feedback.attach(topic, [], []) == ([], [])


def test_future_publication_cannot_guide_the_current_planning_turn(topic):
    publish(topic, "douyin")
    choose(topic, first(topic), "extend")
    with topic.connection() as db:
        tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        db.execute("UPDATE objects SET data=json_set(data,'$.first_seen',?) WHERE kind='site_release'", (tomorrow,))
    assert not feedback.catalog(topic)["items"]
    assert feedback.attach(topic, [], []) == ([], [])


def test_same_external_post_at_another_address_cannot_count_twice(topic):
    from plugins.operations.metric_basis import publication_key

    publish(topic, "douyin")
    history(topic, [9, 0, 4, 50])
    with topic.connection() as db:
        url = "https://www.douyin.com/another/p1"
        db.execute("""UPDATE objects SET data=json_set(data,'$.post_id','p1','$.url',?)
                    WHERE kind='site_release' AND json_extract(data,'$.content_id')='prior-2'""", (url,))
        db.execute("""UPDATE objects SET data=json_set(data,'$.publication_key',?,'$.source',?)
                    WHERE kind='metric' AND json_extract(data,'$.content_id')='prior-2'""",
                   (publication_key(url), url))
    current = choose(topic, first(topic), "auto_likes")["items"]
    assert len(current) == 3 and not current[0]["comparison"]["direction"]
    assert feedback.attach(topic, [], []) == ([], [])


@pytest.mark.parametrize("withdrawal", [{"revoked": True}, {"visibility": "private"}])
def test_late_earlier_reading_cannot_replace_the_latest_valid_measurement(topic, withdrawal):
    publish(topic, "weibo")
    history(topic, [9, 0, 4, 50])
    with topic.connection() as db:
        record, = db.execute("""SELECT data FROM objects WHERE kind='metric'
                              AND json_extract(data,'$.content_id')='sample'
                              AND json_extract(data,'$.window_hours')=24""").fetchall()
        metric = json.loads(record[0])
        stamp = datetime.fromisoformat(metric["observed_at"])
        for name, minutes, value in [("new", 20, 1), ("older", 10, 120), ("outside", 31, 310)]:
            incoming = dict(metric, value=value, observed_at=(stamp + timedelta(minutes=minutes)).isoformat())
            db.execute("INSERT INTO objects VALUES (?,'metric',?,?)", (name, json.dumps(incoming), stamp.isoformat()))
    result = choose(topic, first(topic), "auto_likes")["items"][0]["comparison"]
    assert result["value"] == 1 and result["direction"] == "reframe"
    refs, _ = feedback.attach(topic, [], [])
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_patch(data,?) WHERE id='new'", (json.dumps(withdrawal),))
        assert not feedback.current(topic, db, refs)
    assert first(topic)["comparison"]["value"] == 120
