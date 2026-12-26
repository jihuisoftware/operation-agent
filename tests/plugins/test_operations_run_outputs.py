"""The end of a stage and the quality of its output are independent facts."""

import json

import pytest

from plugins.operations import run_receipts
from plugins.operations.run_comparison import compare
from plugins.operations.review_scores import VERSION
from tests.plugins import test_operations_task_consumption as usage
from tests.plugins.test_operations_run_comparison import measure, record

shop = usage.shop


def article(
    shop,
    slot,
    *,
    ready=True,
    approved=True,
    score=90,
    source="f" * 64,
    mode="generated",
    revision=0,
    metering=None,
):
    store, _, day = shop
    run = record(shop, slot, stage="content")
    review = dict(
        approved=approved,
        mode="score",
        rubric=VERSION,
        policy_revision=revision,
        scores={"text": score, "visual": 92},
        reason="private-review",
    )
    item = store.put(
        "content",
        dict(
            day=day,
            version=1,
            production_input=source,
            ready=ready,
            review_policy_revision=revision,
            title="private-title",
            body="private-manuscript",
            automatic_review=review,
        ),
    )
    result = dict(content_id=item, writing_state=mode, ready=ready, automatic_review=review)
    if metering:
        metering()
    store.finish_run(run, "completed", "private-detail", result=result)
    return run, item


def test_only_matched_inputs_and_maintained_scores_show_a_cost_difference(shop, monkeypatch):
    def batch(name, tokens, score):
        run, _ = article(
            shop,
            "manual:" + name,
            score=score,
            metering=lambda: measure(shop, monkeypatch, tokens=tokens, amount=tokens / 100),
        )
        return run

    first = batch("initial", 40, 90)
    matched = compare(shop[0], batch("next", 32, 91), first)
    assert matched["change"]["tokens_each"] == "-8"
    assert matched["change"]["costs_each"] == {"USD": "-0.08"}
    assert matched["change"]["flags"] == []
    worse = compare(shop[0], batch("low", 24, 80), first)
    assert worse["change"]["flags"] == ["quality_lower"]
    assert worse["change"]["costs_each"] is None and worse["change"]["tokens_each"] is None
    assert worse["current"]["costs_each"] == {"USD": "0.24"}


def test_later_draft_edits_do_not_change_the_original_check_or_expose_the_manuscript(shop):
    store, _, _ = shop
    first, item = article(shop, "manual:first", ready=False, approved=False)
    report = run_receipts.read(store, first)
    assert report["run"]["state"] == "completed"
    check = report["run"]["output"]
    assert check["counts"]["generated"] == 1 and check["counts"]["ready"] == 0
    assert check["counts"]["approved"] == 0 and check["counts"]["reviewed"] == 1
    assert check["scores"] == {"text": "90", "visual": "92"}
    with store.connection() as db:
        db.execute(
            "UPDATE objects SET data=json_set(data,'$.ready',json('true'),'$.body','replaced') WHERE id=?",
            (item,),
        )
    assert run_receipts.read(store, first)["run"]["output"] == check
    newer, _ = article(shop, "manual:second", mode="reused")
    result = compare(store, newer)
    assert result["current"]["output"]["counts"]["reused"] == 1
    assert result["change"]["inputs"] == "same"
    assert "reuse_changed" in result["change"]["flags"]
    for private in ("private-", item, "f" * 64, "replaced"):
        assert private not in json.dumps([result, report])


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        (dict(score=89), "quality_lower"),
        (dict(score=None), "scores_missing"),
        (dict(ready=False, approved=False), "not_ready"),
        (dict(approved=False), "quality_lower"),
        (dict(source="b" * 64), "inputs_changed"),
        (dict(revision=1), "review_changed"),
    ],
)
def test_a_completed_draft_alone_is_insufficient_for_a_favorable_comparison(shop, updates, reason):
    article(shop, "manual:first")
    newer, _ = article(shop, "manual:second", **updates)
    result = compare(shop[0], newer)
    assert result["current"]["rate"] == result["previous"]["rate"] == "100"
    assert reason in result["change"]["flags"]
    assert result["change"]["costs_each"] is None and result["change"]["tokens_each"] is None


def test_no_inference_from_human_detail_or_another_run_and_cancelled_work_is_not_output(shop):
    store = shop[0]
    previous, item = article(shop, "manual:first")
    next_run = record(shop, "manual:legacy", stage="content")
    store.finish_run(next_run, "completed", "已通过检查，可供发布")
    after = record(shop, "manual:other", stage="content")
    store.finish_run(
        after, "completed", result={"content_id": item, "ready": True, "writing_state": "generated"}
    )
    for current in (next_run, after):
        assert run_receipts.read(store, current)["run"]["output"] is None
        assert "output_unknown" in compare(store, current, previous)["change"]["flags"]
    cancelled = record(shop, "manual:cancelled", stage="research")
    with store.connection() as db:
        db.execute("UPDATE runs SET state='cancelled' WHERE id=?", (cancelled,))
    store.finish_run(
        cancelled,
        "completed",
        result={"attempted": 1, "succeeded": 1, "new": 1, "failed": 0, "duplicate_content": 0},
    )
    assert run_receipts.read(store, cancelled)["run"]["output"] is None


def test_stage_volume_and_new_work_survive_source_reuse_without_copying_urls(shop):
    store, _, _ = shop
    for stage, earlier, latest in (
        (
            "research",
            dict(attempted=3, succeeded=3, new=3, failed=0, duplicate_content=0),
            dict(attempted=3, succeeded=2, new=1, failed=1, duplicate_content=1),
        ),
        (
            "organize",
            dict(total=6, added=3, organized=6, usable=5, reused=0, format_incomplete=0, pending=0),
            dict(total=6, added=1, organized=6, usable=4, reused=2, format_incomplete=1, pending=0),
        ),
    ):
        for slot, summary in (("manual:first", earlier), ("manual:second", latest)):
            run = record(shop, slot, stage=stage)
            store.finish_run(
                run,
                "completed",
                result={**summary, "url": "https://private.invalid", "query": "private-query"},
            )
        response = compare(store, run)
        assert (
            "output_lower" in response["change"]["flags"] and "reuse_changed" in response["change"]["flags"]
        )
        assert "private" not in json.dumps(response)
        assert response["previous"]["output"]["observations"] == 1
        assert response["current"]["output"]["counts"] == latest


def test_incomplete_batch_preserves_measured_counts_but_never_extrapolates_a_score(shop):
    store = shop[0]
    article(shop, "manual:base")
    current, _ = article(shop, "manual:work")
    second = record(shop, "manual:work:resume:1", stage="content")
    store.finish_run(second, "completed")
    comparison = compare(store, current)
    output = comparison["current"]["output"]
    assert output["scores"] == {} and output["observations"] == 1 and output["expected"] == 2
    assert output["counts"]["generated"] == 1 and "output_unknown" in comparison["change"]["flags"]
