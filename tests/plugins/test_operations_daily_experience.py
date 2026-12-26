"""A daily comparison belongs to one topic and basis. Corrections never imply adoption."""
from datetime import UTC, date, datetime, timedelta
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import business_strategy, feedback, operator_memory, service
from plugins.operations.report import daily_report
from tests.plugins import test_operations_plan_undo as support
from tests.plugins.test_operations_metric_windows import metric

plan = support.plan


def point(store, day, key, value, post, *, time="08:00:00Z", **changes):
    data = metric(key, value, day=day, publication_id=post, observed_at=day + "T" + time, surface="web")
    return service.add_record(store, "metric", {**data, **changes})


def entries(store):
    with store.workspace.connection() as db:
        return operator_memory.records(db, store.scope["business_id"], "experience")


def initial(plan):
    store, today, _ = plan
    day = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    point(store, day, "a", 8, "post-a")
    point(store, day, "b", 2, "post-b")
    report = daily_report(store, day)
    row, = entries(store)
    return store, day, report, row


def choose(store, row, action):
    return operator_memory.decide(store, "experience", row["id"], {
        "action": action, "epoch": store.scope["run_epoch"], "revision": row["revision"]})


@pytest.mark.parametrize("decision", ["adopt", "expire", "remove"])
def test_same_post_in_another_export_does_not_relearn_or_revive_a_choice(plan, decision):
    store, day, report, row = initial(plan)
    chosen = choose(store, row, decision)
    point(store, day, "other-copy", 8, "post-a", time="16:00:00+08:00", source="再次导入", surface="app")
    comparison, = feedback.review(store, day)["suggestions"]
    assert comparison["sample_size"] == 2
    assert entries(store) == [chosen]
    assert daily_report(store, day)["effect_review"] == report["effect_review"]


@pytest.mark.parametrize("changes", [
    {"value": 0, "time": "09:00:00Z"}, {"value": None, "time": "09:00:00Z"},
    {"value": 99, "time": "08:00:00Z"}, {"value": 12, "post": "post-c"},
])
def test_backdated_change_stops_using_prior_choice_without_rewriting_the_plan_or_report(plan, changes):
    store, day, report, row = initial(plan)
    choice = choose(store, row, "adopt")
    assert operator_memory.retrieve(store, day, "有效咨询", platform="forum")
    before = support.cards(store)
    policy = store.policy()
    point(store, day, "correction", **{"post": "post-a", **changes})
    fresh = store.workspace.store(store.scope["business_id"], store.scope["id"])
    updated, = entries(fresh)
    assert updated["unverified_metric"] and updated["status"] == "adopted"
    assert updated["revision"] == choice["revision"]+1
    assert updated["statement"] == choice["statement"] and updated["evidence"] == choice["evidence"]
    assert not operator_memory.retrieve(fresh, day, "有效咨询", platform="forum")
    assert daily_report(fresh, day)["effect_review"] == report["effect_review"]
    feedback.review(fresh, day)
    assert entries(fresh) == [updated]
    for action in ("adopt", "trial"):
        with pytest.raises(ValueError):
            choose(fresh, updated, action)
    assert support.cards(fresh) == before and store.policy() == policy
    assert not store.objects("content_release")


def test_correction_invalidates_saved_strategy_before_the_next_coordination(plan):
    store, day, _, _ = initial(plan)
    today = plan[1]
    directory = store.workspace
    catalog = directory.catalog()
    now = datetime.fromisoformat(today + "T08:00:00").replace(tzinfo=UTC)

    def coordinate():
        business_strategy.coordinate(directory, catalog, catalog["topics"], now)
        return business_strategy.context(store, today)["topics"][0]["signals"][0]["value"]

    assert coordinate() == 5
    point(store, day, "same", 8, "post-a")
    assert business_strategy.context(store, today)["topics"][0]["signals"][0]["value"] == 5
    before = support.cards(store)
    point(store, day, "late", 0, "post-a", time="09:00:00Z")
    assert business_strategy.context(store, today) == {}
    assert coordinate() == 1
    point(store, day, "late-again", 4, "post-a", time="10:00:00Z")
    assert business_strategy.context(store, today) == {}
    assert coordinate() == 3
    assert support.cards(store) == before


def test_old_private_and_incomparable_values_leave_the_stored_experiment_alone(plan):
    store, day, _, row = initial(plan)
    chosen = choose(store, row, "adopt")
    for index, changes in enumerate(({"time":"07:00:00Z"}, {"visibility":"private"}, {"debug_id":"test"},
                                     {"window_hours":48}, {"account_id":"other"}, {"unit":"人"})):
        point(store, day, str(index), 0, "post-a", **changes)
    assert entries(store) == [chosen]


def test_cross_topic_same_import_ids_remain_independent(plan):
    store, day, _, row = initial(plan)
    directory = store.workspace
    business = store.scope["business_id"]
    other = directory.store(business, directory.create("第二主题", business=business)["topic_id"])
    point(other, day, "a", 8, "post-a")
    point(other, day, "b", 2, "post-b")
    feedback.review(other, day)
    assert {item["topic_id"] for item in entries(store)} == {row["topic_id"], other.scope["id"]}
    point(other, day, "another", 0, "post-a", time="12:00:00Z")
    assert [item for item in entries(store) if not item.get("unverified_metric")] == [row]


def test_comparison_recomputed_on_confirm_returns_to_observation_only(plan):
    from hermes_cli import web_server
    store, day, report, row = initial(plan)
    adopted = choose(store, row, "adopt")
    point(store, day, "revised", 0, "post-a", time="09:00:00Z")
    stale, = entries(store)
    base = "/api/plugins/operations/operator/experiences/" + row["id"]
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    tasks, policy = support.cards(store), store.policy()
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def preview(revision):
            return client.get(base + "/comparison", params={**scope, "revision":revision})

        def apply(token, **extra):
            body = dict(action="refresh_metrics", epoch=store.scope["run_epoch"], revision=stale["revision"],
                        comparison=token)
            return client.post(base, params=scope, json={**body, **extra})

        assert preview(adopted["revision"]).status_code == 400
        result = preview(stale["revision"])
        assert result.status_code == 200, result.text
        proposal = result.json()
        assert proposal["sample_size"] == 2 and proposal["missing"] == 0
        assert "2次" in proposal["text"] and "0次" not in proposal["text"]
        assert entries(store) == [stale]
        assert apply(proposal["comparison"], statement="伪造结论").status_code == 400
        point(store, day, "latest", 12, "post-b", time="10:00:00Z")
        assert apply(proposal["comparison"]).status_code == 400
        fresh = preview(stale["revision"]).json()
        assert "12次" in fresh["text"]
        saved = apply(fresh["comparison"])
        assert saved.status_code == 200, saved.text
        assert apply(fresh["comparison"]).status_code == 400
        history = client.get(base + "/history", params=scope).json()
    current, = entries(store)
    assert current["id"] == row["id"] and current["status"] == "observing"
    assert "12次" in current["statement"] and not current.get("unverified_metric")
    assert any(v["statement"] == row["statement"] and v["status"] == "adopted" for v in history)
    assert not operator_memory.retrieve(store, day, "有效咨询", platform="forum")
    assert daily_report(store, day)["effect_review"] == report["effect_review"]
    assert support.cards(store) == tasks and store.policy() == policy
    assert not current.get("trial_task_id") and not store.objects("content_release")
    choose(store,current,"adopt")
    assert len(operator_memory.retrieve(store, day, "有效咨询", platform="forum")) == 1


def test_conflict_leaves_only_one_valid_post_and_no_automatic_substitute(plan):
    from plugins.operations.learning import daily_comparisons

    store, day, _, _ = initial(plan)
    point(store, day, "conflicting", 4, "post-b")
    stale, = entries(store)
    view = daily_comparisons.preview(store, stale["id"], stale["revision"])
    assert view["sample_size"] == view["missing"] == view["conflicts"] == 1
    assert "comparison" not in view and "text" not in view
    assert entries(store) == [stale]


@pytest.mark.parametrize("missing_window", [False, True])
def test_original_legacy_decision_survives_reimport_under_different_identifiers(plan, missing_window):
    store, day, report, row = initial(plan)
    item, = report["effect_review"]["suggestions"]
    evidence = [{key:r.get(key) for key in ("id","content_id","value","source","title")} for r in item["evidence"]]
    legacy = operator_memory.identity("内容实验", item["text"], evidence)
    original = {**row, "id":legacy, "status":"adopted"}
    original.pop("daily_comparison")
    with store.connection() as db:
        if missing_window:
            db.execute("""UPDATE objects SET data=json_remove(data,
                       '$.suggestions[0].evidence[0].window_hours', '$.suggestions[0].evidence[1].window_hours')
                       WHERE kind='review'""")
        db.execute("DELETE FROM directory.resources WHERE kind='experience' AND id=?", (row["id"],))
        operator_memory.save(db, store.scope["business_id"], "experience", original)
    point(store, day, "duplicate", 8, "post-a")
    feedback.review(store, day)
    assert entries(store) == [original]
    choose(store,original,"remove")
    feedback.review(store, day)
    gone, = entries(store)
    assert gone["status"] == "removed" and "statement" not in gone


def test_partial_manual_report_cannot_teach_its_ranking_to_the_whole_topic(plan):
    from plugins.operations.run_scope import ReportScope

    store, today, _ = plan
    day = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    point(store, day, "other", 25, "post-c")
    store.manual_run_id = "only-two"
    point(store, day, "a", 8, "post-a")
    point(store, day, "b", 2, "post-b")
    manual, = feedback.review(store, day, scope=ReportScope(store, day))["suggestions"]
    assert manual["sample_size"] == 2 and "8次" in manual["text"]
    assert not entries(store)
    store.manual_run_id = None
    feedback.review(store, day)
    row, = entries(store)
    assert row["daily_comparison"]["sample_size"] == 3 and "25次" in row["statement"]
