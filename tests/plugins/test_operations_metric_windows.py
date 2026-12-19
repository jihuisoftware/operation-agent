"""Comparable operating results require an explicit window and independent subjects."""
from datetime import date, timedelta

import pytest
from starlette.testclient import TestClient

from plugins.operations import business_strategy, feedback, operator_experiments, service
from plugins.operations.store import Store

DAY = "2026-12-13"


def metric(key, value, **changes):
    return dict({"id": "import-" + key, "day": DAY, "name": "有效咨询", "value": value, "unit": "次",
                 "definition": "有效新客咨询", "source": "平台后台", "platform": "forum", "account_id": "store",
                 "window_hours": 24, "content_id": key}, **changes)


def test_import_validates_hours_and_preserves_unknowns(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        path = "/api/plugins/operations/records/metric"
        for bad in (True, 0, -1, 1.5, "1.5", "一天", "24h", []):
            assert client.post(path, json=metric("bad", 1, window_hours=bad)).status_code == 400
        for value in ({"publication_id": ["a"]}, {"publication_id": " "}, {"account_id": ["a"]}):
            assert client.post(path, json=metric("bad", 1, **value)).status_code == 400
        assert client.post(path, json=metric("unmeasured", None, window_hours=None)).status_code == 200
        assert client.post(path, json=metric("zero", 0, window_hours="24")).status_code == 200
        rows = {r["content_id"]: r for r in Store().objects("metric")}
        assert set(rows) == {"zero", "unmeasured"}
        assert rows["zero"]["value"] == 0 and rows["zero"]["window_hours"] == 24
        assert rows["unmeasured"]["value"] is None and rows["unmeasured"].get("window_hours") is None


@pytest.mark.parametrize("change", [
    {"window_hours": 168}, {"window_hours": None}, {"platform": "another"}, {"account_id": "another"},
    {"unit": "人"}, {"definition": "所有咨询"}, {"name": "收藏"}, {"visibility": "private"},
    {"publication_id": "post-A"}, {"value": None},
])
def test_daily_review_cannot_rank_incomparable_or_duplicate_publications(change):
    store = Store()
    service.add_record(store, "metric", metric("a", 0, publication_id="post-A"))
    service.add_record(store, "metric", {**metric("b", 7), **change})
    assert not feedback.review(store, DAY)["suggestions"]


@pytest.mark.parametrize("field", ["account_id", "window_hours", "platform"])
def test_two_missing_dimensions_never_establish_comparability(field):
    store = Store()
    for key in ("a", "b"):
        row = metric(key, 2)
        row.pop(field)
        service.add_record(store, "metric", row)
    assert not feedback.review(store, DAY)["suggestions"]
    with store.connection() as db:
        assert not business_strategy.changes(db, DAY)


def test_daily_and_weekly_views_keep_distinct_windows_missing_samples_and_zeroes():
    store = Store()
    for hours, values in ((24, [0, 4]), (168, [11, 9])):
        for key, value in zip(("left", "right"), values, strict=True):
            service.add_record(store, "metric", metric(key, value, window_hours=hours,
                                                      id=f"{key}-{hours}", publication_id=key))
    service.add_record(store, "metric", metric("alias", 4, publication_id="right"))
    service.add_record(store, "metric", metric("missing", None))
    service.add_record(store, "metric", metric("old", 50, day="2026-12-04", window_hours=168))
    review = feedback.review(store, DAY)
    by_window = {s["window_hours"]: s for s in review["suggestions"]}
    assert set(by_window) == {24, 168}
    assert by_window[24]["sample_size"] == 2 and by_window[24]["missing"] == 1
    assert [r["value"] for r in by_window[24]["evidence"]] == [4, 0]
    assert by_window[168]["missing"] == 0
    with store.connection() as db:
        trends = {s["window_hours"]: s for s in business_strategy.changes(db, DAY)}
    assert trends[24]["samples"] == [0, 2] and trends[24]["missing"] == [0, 1]
    assert trends[24]["value"] == 2 and trends[24]["previous"] is None
    assert trends[168]["samples"] == [1, 2] and trends[168]["previous"] == 50
    assert trends[168]["value"] == 10


def test_experiment_requires_disjoint_periods_and_consistent_durations_before_guidance():
    row = {"observations": []}
    trial = {"metric": "有效咨询", "direction": "higher", "start": DAY}

    def compare(after, hours):
        day = (date.fromisoformat(DAY) + timedelta(days=after)).isoformat()
        rows = [metric(k, v, id=f"{k}{after}", day=day, window_hours=hours) for k, v in (("a", 6), ("b", 1))]
        points = {m["id"]: m for m in rows}
        group = {"observed": [rows[0]["id"]], "controls": [rows[1]["id"]], "platform": "forum",
                 "unit": "次", "account_id": "store", "definition": "有效新客咨询", "window_hours": hours}
        prior = {"experiment": trial, "comparisons": [group]}
        return operator_experiments.record_outcome(row, prior, points, day)

    assert compare(7, 168)
    assert not compare(8, 168)
    assert len(row["observations"]) == 1 and row["guidance"] == "observe"
    assert compare(14, 24)
    assert row["guidance"] == "observe"
    assert compare(15, 24)
    assert row["guidance"] == "prefer"
    assert row["observations"][-1]["window_hours"] == 24
    assert row["observations"][-1]["samples"] == [1, 1]


def test_two_public_links_to_the_same_post_are_one_subject():
    store = Store()
    post = "a" * 24
    urls = ["https://www.xiaohongshu.com/search_result/" + post + "?xsec_token=private",
            "https://www.xiaohongshu.com/explore/" + post]
    for key, url in zip(("first", "second"), urls, strict=True):
        service.add_record(store, "metric", metric(key, 1, platform="xiaohongshu", publication_id=url))
    assert not feedback.review(store, DAY)["suggestions"]
    with store.connection() as db:
        assert business_strategy.changes(db, DAY)[0]["samples"] == [0, 1]
    assert all("private" not in str(row) for row in store.objects("metric"))


def test_rolling_direction_never_combines_unrelated_accounts_or_windows():
    reach = dict(platform="xhs", account_id="shop", window_hours=24, dimension="触达",
                 previous=10, value=15, samples=[3, 3])
    repeat = {**reach, "dimension": "持续关注", "previous": 3, "value": 2}
    for other in ({"platform": "forum"}, {"account_id": "other"}, {"window_hours": 168}):
        assert "触达上升" not in business_strategy.direction([reach, {**repeat, **other}])


def test_planner_filters_incomplete_metrics_and_keeps_identity_local():
    from plugins.operations.planning.brief import measures

    points = [metric("a", 0, publication_key="local_digest"), metric("b", None),
              metric("c", 45, window_hours=None), metric("d", 100, account_id="人工发布")]
    sent = measures(points, [])
    assert [row["content_id"] for row in sent] == ["a", "b"]
    assert sent[0]["window_hours"] == 24 and "publication_key" not in sent[0]
    assert sent[1]["value"] is None


def test_legacy_advice_missing_verifiable_duration_is_not_reactivated():
    from plugins.operations.operator_memory import save

    store = Store()
    old = {"id": "legacy", "status": "observing", "guidance": "prefer", "topic_id": store.scope["id"],
           "last_review": "2026-12-12", "experiment": {"variable": "标题", "metric": "咨询"},
           "observations": [{"day": "2026-12-01", "result": "higher"}, {"day": "2026-12-12", "result": "higher"}]}
    with store.workspace.connection() as db:
        save(db, store.scope["business_id"], "experience", old)
    assert operator_experiments.lessons(store, DAY) == []


def test_manually_reported_candidate_refs_must_have_one_account_and_basis():
    prior = {"trial_task": "检验", "platform": "forum", "started": DAY,
             "trial_subjects": ["a", "b"], "trial_accounts": {"a": "store", "b": "store"}}
    base = metric("a", 1)
    assert operator_experiments.comparable_refs(prior, ["import-a"], {"import-a": base}) == ["import-a"]
    for fields in ({"account_id": "elsewhere"}, {"window_hours": 168}, {"definition": "全部咨询"},
                   {"name": "阅读"}, {"unit": "元"}, {"value": None}):
        other = {**metric("b", 0), **fields}
        measures = {point["id"]: point for point in (base, other)}
        assert not operator_experiments.comparable_refs(prior, list(measures), measures)


def test_daily_report_exports_basis_and_missing_counts_without_changing_older_receipts():
    from plugins.operations.report import daily_report

    store = Store()
    for key, value in (("a", 0), ("b", 3), ("missing", None)):
        service.add_record(store, "metric", metric(key, value))
    service.add_record(store, "metric", metric("unscoped", 400, window_hours=None))
    report = daily_report(store, DAY)
    suggestion, = report["effect_review"]["suggestions"]
    assert suggestion["sample_size"] == 2 and suggestion["missing"] == 1
    assert set(suggestion["metric_ids"]) == {"metric:import-a", "metric:import-b"}
    detail, = store.objects("report_detail")
    assert "观察 24 小时 · 有效 2 篇，缺失 1 篇" in detail["markdown"]
    assert "观察时长未记录" in detail["markdown"]
    assert "None" not in detail["markdown"]
    service.add_record(store, "metric", metric("late", 999))
    assert daily_report(store, DAY)["effect_review"] == report["effect_review"]
