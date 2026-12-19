"""T19. The same publication may be observed through different clients."""
import pytest

from plugins.operations import business_strategy, feedback, operator_planning, service
from plugins.operations.planning.brief import measures
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_metric_windows import DAY, metric


def sample(key, value, surface, time, **changes):
    return metric(key, value, surface=surface, observed_at=DAY + "T" + time, publication_id="post-A", **changes)


def results(tmp_path, rows):
    store = Workspaces(tmp_path).store()
    for row in rows:
        service.add_record(store, "metric", row)
    service.add_record(store, "metric", metric("second", 2))
    with store.connection() as db:
        signal, = business_strategy.changes(db, DAY)
    review = feedback.review(store, DAY)
    points = measures(operator_planning.inputs(store, DAY)[2], [])
    return signal, review["suggestions"], points


@pytest.mark.parametrize("reverse", [False, True])
def test_latest_actual_sample_wins_across_surfaces_and_timezones(tmp_path, reverse):
    rows = [sample("phone", 8, "app", "10:01:00+08:00"), sample("browser", 100, "web", "02:00:00Z")]
    signal, suggestions, points = results(tmp_path, rows[::-1] if reverse else rows)
    assert [r["value"] for r in suggestions[0]["evidence"]] == [8, 2]
    assert suggestions[0]["evidence"][0]["surface"] == "app"
    assert signal["value"] == 5 and signal["samples"] == [0, 2]
    assert signal["latest_samples"] == [None, {"surface": "app", "observed_at": DAY + "T02:01:00Z"}]
    assert {m["value"] for m in points} == {2, 8}
    assert all("publication_key" not in m for m in points)
    assert next(m for m in points if m["value"] == 8)["observed_at"] == DAY + "T02:01:00Z"


@pytest.mark.parametrize("shared_draft", [True, False])
def test_same_instant_conflict_is_missing_until_a_later_sample(tmp_path, shared_draft):
    rows = [sample("phone", 7, "app", "10:00:00+08:00"), sample("browser", 9, "web", "02:00:00Z")]
    if shared_draft:
        rows[0]["content_id"] = rows[1]["content_id"]
    signal, suggestions, points = results(tmp_path / "unresolved", rows)
    assert not suggestions
    assert signal["samples"] == [0, 1] and signal["missing"] == [0, 1]
    assert signal["conflicts"] == [0, 1] and signal["value"] == 2
    assert [m["value"] for m in points] == [2]
    rows.append(sample("check", 0, "app", "02:01:00Z"))
    signal, suggestions, points = results(tmp_path / "resolved", rows)
    assert signal["conflicts"] == [0, 0] and signal["value"] == 1
    assert suggestions[0]["sample_size"] == 2 and len(points) == 2


def test_unrelated_posts_are_not_combined_by_value_or_device(tmp_path):
    rows = [sample("phone", 7, "app", "10:00:00+08:00"), sample("browser", 7, "web", "02:00:00Z")]
    for item in rows:
        item.pop("publication_id")
    signal, suggestions, points = results(tmp_path, rows)
    assert signal["samples"] == [0, 3] and len(points) == 3
    assert suggestions[0]["sample_size"] == 3


def test_missing_newer_reading_does_not_resurrect_an_old_value(tmp_path):
    rows = [sample("missing", None, "app", "10:20:00+08:00"), sample("old", 13, "web", "02:01:00Z"),
            metric("legacy", 20, publication_id="post-A")]
    signal, suggestions, points = results(tmp_path, rows)
    assert not suggestions and signal["missing"] == [0, 1] and signal["conflicts"] == [0, 0]
    assert {m["value"] for m in points} == {2, None}


def test_report_keeps_both_readings_and_explains_exclusion(tmp_path):
    from plugins.operations.report import daily_report
    store = Workspaces(tmp_path).store()
    for row in [sample("a", 11, "web", "10:00:00+08:00"), sample("b", 9, "app", "02:00:00Z")]:
        service.add_record(store, "metric", row)
    report = daily_report(store, DAY)
    assert report["effect_review"]["conflicts"] == 1
    detail, = store.objects("report_detail")
    assert all(label in detail["markdown"] for label in (
        "采样端 网页", "采样端 手机", "11次", "9次", DAY + "T02:00:00Z", "同一时刻的读数冲突"))


def test_observations_across_days_remain_separate_in_planning_and_ignore_legacy_device_tags(tmp_path):
    store = Workspaces(tmp_path).store()
    store.put("metric", metric("old", 3, publication_id="post-A", day="2026-12-12",
                                surface="private-device-id", observed_at="untrusted-time"))
    service.add_record(store, "metric", sample("old", 4, "app", "10:00:00+08:00", id="current"))
    sent = measures(operator_planning.inputs(store, DAY)[2], [])
    assert len(sent) == 2 and "private-device-id" not in str(sent) and "untrusted-time" not in str(sent)
    with store.connection() as db:
        signal, = business_strategy.changes(db, DAY)
    assert signal["value"] == 4 and signal["samples"] == [0, 1]


@pytest.mark.parametrize("fields", [
    {"surface": "web"}, {"surface": "phone-123", "observed_at": DAY + "T10:00:00Z"},
    {"observed_at": "yesterday"}, {"observed_at": DAY + "T10:00:00"}, {"observed_at": []},
])
def test_import_rejects_ambiguous_times_or_device_identifiers(tmp_path, fields):
    store = Workspaces(tmp_path).store()
    with pytest.raises(ValueError, match="采样"):
        service.add_record(store, "metric", metric("bad", 1, **fields))
    assert not store.objects("metric")
