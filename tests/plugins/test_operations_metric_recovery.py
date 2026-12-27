"""Reopen a topic after imports by a client which did not retire the old advice."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest

from plugins.operations import business_strategy, metric_basis, operator_experiments, operator_memory
from plugins.operations.learning import daily_comparisons
from plugins.operations.policy import now_iso
from plugins.operations.store import encoded
from tests.plugins import test_operations_daily_experience as daily
from tests.plugins.test_operations_metric_windows import metric

plan = daily.plan


def earlier_client(store, day, key="corrected", **changes):
    value = metric(key, 0, day=day, publication_id="post-a", observed_at=day + "T10:00:00Z")
    data = metric_basis.normalized({**value, **changes})
    with store.connection() as db:
        db.execute(
            "INSERT INTO objects VALUES (?,'metric',?,?)",
            ("metric:" + key, encoded(store._record(data)), now_iso()),
        )


def reopen(store):
    return store.workspace.store(store.scope["business_id"], store.scope["id"])


def test_corrections_in_a_downgrade_suspend_recall_once_and_leave_the_saved_choice(plan):
    store, day, report, row = daily.initial(plan)
    chosen = daily.choose(store, row, "adopt")
    before = daily.support.cards(store)
    earlier_client(store, day)
    earlier_client(store, day, "dupe")
    fresh = reopen(store)
    (changed,) = daily.entries(fresh)
    assert changed.get("unverified_metric") and changed["status"] == "adopted"
    assert changed["statement"] == chosen["statement"] and changed["evidence"] == chosen["evidence"]
    assert changed["revision"] == chosen["revision"] + 1
    assert not operator_memory.retrieve(fresh, day, "有效咨询", platform="forum")
    assert daily.daily_report(fresh, day)["effect_review"] == report["effect_review"]
    assert daily.entries(reopen(store)) == [changed] and daily.support.cards(store) == before
    preview = daily_comparisons.preview(fresh, changed["id"], changed["revision"])
    assert preview["sample_size"] == 2 and "2次" in preview["text"]


@pytest.mark.parametrize(
    "fields",
    [
        {"value": 8, "observed_at": "16:00:00+08:00"},
        {"observed_at": "07:00:00Z"},
        {"debug_id": "other"},
        {"visibility": "private"},
        {"window_hours": 12},
        {"account_id": "other"},
    ],
)
def test_recovery_separates_comparison_from_a_new_strategy_dimension(plan, fields):
    store, day, _, row = daily.initial(plan)
    today = plan[1]
    directory = store.workspace
    catalog = directory.catalog()
    now = datetime.fromisoformat(today + "T10:00:00").replace(tzinfo=UTC)
    business_strategy.coordinate(directory, catalog, catalog["topics"], now)
    prior = business_strategy.context(store, today)
    assert prior
    if "observed_at" in fields:
        fields = {**fields, "observed_at": day + "T" + fields["observed_at"]}
    earlier_client(store, day, **fields)
    assert daily.entries(reopen(store)) == [row]
    if "window_hours" in fields or "account_id" in fields:
        # A valid second series affects the topic strategy, not the original experience.
        assert business_strategy.context(store, today) == {}
        business_strategy.coordinate(directory, catalog, catalog["topics"], now)
        signals = business_strategy.context(store, today)["topics"][0]["signals"]
        assert sorted(v["value"] for v in signals) == [0, 5]
    else:
        assert business_strategy.context(store, today) == prior
    earlier_client(store, day, "real")
    assert business_strategy.context(reopen(store), today) == {}


def test_unverified_retry_rolls_back_with_the_original_work_and_only_updates_its_topic(plan, monkeypatch):
    store, day, _, row = daily.initial(plan)
    business = store.scope["business_id"]
    second = store.workspace.store(
        business, store.workspace.create("另一个门店", business=business)["topic_id"]
    )
    daily.point(second, day, "a", 8, "post-a")
    daily.point(second, day, "b", 2, "post-b")
    daily.feedback.review(second, day)
    (other,) = [item for item in daily.entries(second) if item["topic_id"] == second.scope["id"]]
    earlier_client(store, day)
    save = operator_memory.save

    def interrupt(db, business, kind, entry):
        save(db, business, kind, entry)
        if kind == "experience":
            raise RuntimeError("模拟中断")

    with monkeypatch.context() as change:
        change.setattr(operator_memory, "save", interrupt)
        with pytest.raises(RuntimeError, match="模拟中断"):
            reopen(store)
    assert row in daily.entries(store)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(reopen, [store, store]))
    rows = daily.entries(store)
    assert other in rows
    (changed,) = [v for v in rows if v["id"] == row["id"]]
    assert changed["revision"] == row["revision"] + 1 and changed["unverified_metric"]


def sample_trial(store, day):
    business = store.scope["business_id"]
    row = operator_memory.observation(store, "受众反馈", "用地铁路线说明门店位置", [], "forum", (), "repeat")
    row.update(
        status="adopted",
        experiment=dict(variable="路线", metric="有效咨询", direction="higher", start=day),
        guidance="prefer",
        last_review=day,
        observations=[],
        conclusion="多期表现较高",
    )
    for index in range(3):
        observed = (date.fromisoformat(day) - timedelta(days=2 - index)).isoformat()
        a = daily.point(store, observed, f"new{index}", 8, "post-a")
        b = daily.point(store, observed, f"base{index}", 2, "post-b")
        row["observations"].append(
            dict(
                day=observed,
                metric_ids=[a, b],
                result="higher",
                platform="forum",
                account_id="store",
                sample_times=None,
                unit="次",
                definition="有效新客咨询",
                window_hours=24,
            )
        )
    with store.connection() as db:
        operator_memory.save(db, business, "experience", row)
        operator_experiments.weekly(
            store,
            db,
            day,
            store.objects("metric"),
            dict(
                judgment="继续做",
                next_action="跟进",
                reconsider_if="样本变化",
                metric_ids=[row["observations"][1]["metric_ids"][0]],
            ),
        )
    return row


@pytest.mark.parametrize("period", [0, 1, 2])
def test_only_changed_period_and_its_own_citations_are_retired(plan, period):
    store, day, _ = plan
    later = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    prior = sample_trial(store, day)
    assert operator_experiments.lessons(store, later)
    earlier_client(store, prior["observations"][period]["day"])
    fresh = reopen(store)
    (revised,) = daily.entries(fresh)
    assert revised["status"] == "adopted" and revised["revision"] == prior["revision"] + 1
    assert [i for i, s in enumerate(revised["observations"]) if s.get("superseded")] == [period]
    assert bool(operator_experiments.lessons(fresh, later)) == (period == 0)
    with fresh.workspace.connection() as db:
        (week,) = operator_memory.records(db, fresh.scope["business_id"], "weekly")
    assert bool(week.get("superseded")) == (period == 1)
    assert week["judgment"] == "继续做"
    assert daily.entries(reopen(store)) == [revised]
