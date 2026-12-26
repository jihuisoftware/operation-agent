"""Compare like stages within one topic. An incomplete bill is never a zero-cost success."""

import json
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from agent import token_ledger
from plugins.operations import model
from tests.plugins import test_operations_task_consumption as usage
from tests.plugins.test_operations_run_receipts import charge, scope_of

shop = usage.shop


def record(shop, slot, *, stage="industry", state="completed", version=1, day=None):
    store, _, today = shop
    store.manual_run_id = slot.removeprefix("manual:") if slot.startswith("manual:") else None
    run = store.start_run(day or today, stage, slot, version)
    assert run
    return run


def measure(shop, monkeypatch, *, tokens=20, amount=0.4, currency="USD", route="model-one", day=None):
    store, policy, today = shop

    def complete(**kwargs):
        token_ledger.Attempt(model=route, provider="private-provider").finish(
            normalized={
                "input_tokens": tokens - 5,
                "cache_read_tokens": 2,
                "cache_write_tokens": 1,
                "prompt_tokens": tokens - 2,
                "output_tokens": 2,
                "total_tokens": tokens,
            }
        )
        return SimpleNamespace(
            usage={"total_tokens": tokens, "cost": amount, "currency": currency},
            choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))],
        )

    monkeypatch.setattr("agent.auxiliary_client.call_llm", complete)
    model.generate(store, policy, day or today, "private-system", {"body": "private-input"})


def measured(shop, monkeypatch, slot, *, tokens=20, amount=0.4, currency="USD", route="model-one", **options):
    store = shop[0]
    run = record(shop, slot, **options)
    measure(
        shop,
        monkeypatch,
        tokens=tokens,
        amount=amount,
        currency=currency,
        route=route,
        day=options.get("day"),
    )
    store.finish_run(run, options.get("state", "completed"), "private-note")
    return run


def test_private_comparison_is_same_topic_stage_and_type_and_counts_recovery_once(
    shop, monkeypatch, tmp_path
):
    store, _, day = shop
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    baseline = measured(shop, monkeypatch, "manual:original", tokens=40, amount=0.8, day="2026-01-01")
    measured(shop, monkeypatch, "manual:quick:testing", tokens=230)
    measured(shop, monkeypatch, "manual:rerun:other", tokens=240)
    measured(shop, monkeypatch, "manual:one", stage="topics", tokens=250)
    failed = measured(shop, monkeypatch, "manual:one", state="failed", tokens=11, amount=0.1)
    current = measured(shop, monkeypatch, "manual:one:retry:" + failed, tokens=13, amount=0.2)
    later = measured(shop, monkeypatch, "manual:later", tokens=260)
    scope = scope_of(store)
    other = store.workspace.create("其他主题", business=scope["business_id"])
    path = f"/api/plugins/operations/runs/{current}/comparison"
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.get(path, params=other).status_code == 404
        for invalid in (failed, current, later, "missing"):
            assert client.get(path, params={**scope, "baseline": invalid}).status_code == 404
        response = client.get(path, params=scope)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["scope"] == scope and result["anchor"] == current
        assert result["stage"] == "industry" and result["family"] == "manual"
        assert [r["id"] for r in result["choices"]] == [baseline]
        assert client.get(path, params={**scope, "baseline": baseline}).json() == result
    for private in ("private-", "model-one", "manual:one", later, "private-input"):
        assert private not in json.dumps(result)
    before, after = result["previous"], result["current"]
    assert before["day"] == "2026-01-01" and after["day"] == day
    assert after["states"] == {"completed": 1, "failed": 1}
    assert after["completed"] == 1 and after["attempts"] == 2 and after["rate"] == "50"
    assert before["rate"] == "100" and after["usage"]["tokens"] == 24
    assert after["usage"]["cache_read"] == 4 and after["costs_each"] == {"USD": "0.3"}
    assert result["change"]["completion_points"] == "-50"
    assert result["change"]["routes"] == "same"
    assert "lower_completion" in result["change"]["flags"]
    assert result["change"]["costs_each"] is None


def test_matching_models_and_currency_show_per_completion_differences_not_cross_currency(shop, monkeypatch):
    from plugins.operations.run_comparison import compare

    store, _, _ = shop
    earlier = measured(shop, monkeypatch, "manual:earlier", tokens=25, amount=0.05, currency="CNY")
    baseline = measured(shop, monkeypatch, "manual:start", tokens=24, amount=0.3)
    current = measured(shop, monkeypatch, "manual:today", tokens=15, amount=0.1)
    check = compare(store, current)
    assert [r["id"] for r in check["choices"]] == [baseline, earlier]
    assert check["change"]["tokens_each"] == "-9"
    assert check["change"]["costs_each"] == {"USD": "-0.2"}
    assert check["change"]["completion_points"] == "0"
    different = compare(store, current, earlier)
    assert different["change"]["costs_each"] is None and "currencies" in different["change"]["flags"]
    assert different["previous"]["costs_each"] == {"CNY": "0.05"}
    changed = measured(shop, monkeypatch, "manual:new-model", route="private-other-model", version=2)
    result = compare(store, changed)
    assert result["change"]["routes"] == "changed"
    assert "plan_changed" in result["change"]["flags"]
    assert result["change"]["tokens_each"] is None and result["change"]["costs_each"] is None
    assert "private-other-model" not in str(result)


def test_scheduled_groups_are_separate_by_version_and_keep_every_outcome(shop, monkeypatch):
    from plugins.operations.run_comparison import compare

    store, _, day = shop
    one = measured(shop, monkeypatch, "daily:first", tokens=18)
    measured(shop, monkeypatch, "poll:09:00", tokens=14, amount=0.2, state="interrupted")
    measured(shop, monkeypatch, "operator:study", tokens=9, amount=0, state="cancelled")
    measured(shop, monkeypatch, "daily:first", day="2026-02-02", stage="topics")
    current = measured(shop, monkeypatch, "daily:second", version=2)
    skipped = record(shop, "poll:15:00", version=2)
    store.finish_run(skipped, "skipped")
    report = compare(store, current)
    assert report["previous"]["id"] == one and report["previous"]["day"] == day
    assert report["previous"]["attempts"] == 3 and report["previous"]["tokens_each"] == "41"
    assert report["previous"]["rate"] == "33.33" and report["current"]["rate"] == "50"
    assert report["change"]["completion_points"] == "16.67"
    assert report["current"]["states"]["skipped"] == 1 and report["current"]["without_usage"] == 1
    assert report["current"]["tokens_each"] is None and report["change"]["costs_each"] is None


def test_missing_pending_unknown_and_zero_are_distinct_and_no_history_is_explicit(shop):
    from plugins.operations.run_comparison import compare

    store, policy, day = shop
    initial = record(shop, "manual:first")
    charge(shop, "research", 0, 0)
    store.finish_run(initial, "completed")
    result = compare(store, initial)
    assert not result["choices"] and result["previous"] is None and result["change"] is None
    assert result["current"]["costs_each"] == {"CNY": "0"}
    assert result["current"]["tokens_each"] == "0"
    assert result["current"]["usage"]["exempt"] == 1
    second = record(shop, "manual:next")
    model.reserve_call(store, policy, day, role="research")
    pending = compare(store, second)
    assert pending["current"]["rate"] is None and "running" in pending["change"]["flags"]
    assert pending["current"]["usage"]["pending"] == 1
    store.finish_run(second, "needs_attention")
    closed = compare(store, second)
    assert closed["current"]["rate"] == "0" and closed["current"]["costs_each"] is None
    assert closed["change"]["routes"] == "unknown"
    assert "no_completion" in closed["change"]["flags"]
    assert "unconfirmed" in closed["change"]["flags"]


def test_same_batch_resume_and_declared_suffix_are_not_confused(shop, monkeypatch):
    from plugins.operations.run_comparison import compare

    store, _, day = shop
    original = measured(shop, monkeypatch, "manual:day_a")
    measured(shop, monkeypatch, "manual:day_a:resume:1", state="paused")
    slot = "manual:day_a:resume:2"
    store.put("manual_run", dict(day=day, version=1), slot)
    newer = measured(shop, monkeypatch, slot)
    follow = measured(shop, monkeypatch, slot + ":resume:1")
    result = compare(store, follow)
    assert result["current"]["id"] == newer
    assert result["previous"]["id"] == original
    assert result["current"]["attempts"] == result["previous"]["attempts"] == 2
    assert result["previous"]["rate"] == "50"
    with pytest.raises(KeyError):
        compare(store, follow, newer)


def test_earlier_pages_do_not_repeat_a_resume_or_include_other_modes(shop):
    from plugins.operations.run_comparison import compare

    store, _, day = shop
    history = []
    for i in range(12):
        slot = f"manual:quick:batch-{i}"
        run = record(shop, slot)
        history.append(run)
        store.finish_run(run, "completed")
        store.finish_run(record(shop, slot + ":resume:1"), "skipped")
    separate = record(shop, "manual:rerun:request")
    store.finish_run(separate, "completed")
    first = compare(store, history[-1])
    assert first["family"] == "quick" and first["more"]
    ids = [item["id"] for item in first["choices"]]
    later = compare(store, history[-1], before=ids[-1])
    assert not later["more"]
    assert ids + [item["id"] for item in later["choices"]] == history[:-1][::-1]
    with pytest.raises(KeyError):
        compare(store, history[-1], before=separate)
    with pytest.raises(KeyError):
        compare(store, history[-1], baseline=separate)
    independent = record(shop, "analysis:check", day=day)
    assert compare(store, independent)["previous"] is None


def test_output_errors_and_missing_prices_guard_different_dimensions(shop, monkeypatch):
    from plugins.operations.run_comparison import compare

    store, _, _ = shop
    earlier = measured(shop, monkeypatch, "manual:first", tokens=50)
    current = measured(shop, monkeypatch, "manual:second", tokens=20, amount=None, currency=None)
    missing = compare(store, current)["change"]
    assert missing["tokens_each"] == "-30" and missing["costs_each"] is None
    assert "unpriced" in missing["flags"]
    for _ in range(2):
        store.event(
            "writing_output_error",
            {"budget_id": "same", "run_id": current, "raw_response": "sensitive-value"},
        )
    changed = compare(store, current, earlier)
    assert changed["current"]["output_errors"] == 1
    assert "sensitive-value" not in str(changed)
    assert "more_output_errors" in changed["change"]["flags"]
    assert changed["change"]["tokens_each"] is None


def test_unresolved_outcomes_block_differences_without_inventing_missing_prices(shop, monkeypatch):
    from plugins.operations.run_comparison import compare

    measured(shop, monkeypatch, "manual:start", state="needs_attention")
    current = measured(shop, monkeypatch, "manual:today", state="needs_attention")
    diff = compare(shop[0], current)["change"]
    assert "unresolved" in diff["flags"] and "unpriced" not in diff["flags"]
    assert diff["costs_each"] is None and diff["tokens_each"] is None


def test_lease_recovery_without_end_time_still_counts_the_interruption_and_its_cost(shop, monkeypatch):
    from plugins.operations.store import Store
    from plugins.operations.run_comparison import compare

    measured(shop, monkeypatch, "manual:earlier")
    original = record(shop, "manual:interrupted")
    measure(shop, monkeypatch, tokens=14)
    recovered = Store()
    assert recovered.lease("new-worker")
    try:
        with recovered.connection() as db:
            state, ended = db.execute("SELECT state,ended FROM runs WHERE id=?", (original,)).fetchone()
            assert state == "interrupted" and ended is None
        latest = measured((recovered, *shop[1:]), monkeypatch, "manual:interrupted:resume:1", tokens=8)
        result = compare(recovered, latest)
        assert result["current"]["states"] == {"interrupted": 1, "completed": 1}
        assert result["current"]["rate"] == "50" and result["current"]["tokens_each"] == "22"
        from plugins.operations.report_summary import consumption
        from plugins.operations.run_scope import ReportScope

        recovered.manual_run_id = "interrupted"
        assert "每次完成平均 22 Token" in "".join(consumption(ReportScope(recovered, shop[2])))
        assert "running" not in result["change"]["flags"] and "lower_completion" in result["change"]["flags"]
    finally:
        recovered.release("new-worker")
