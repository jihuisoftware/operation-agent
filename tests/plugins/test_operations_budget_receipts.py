"""T14. A reservation is charged once and may acquire better local evidence later."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
from types import SimpleNamespace

import pytest

from agent import token_ledger
from plugins.operations import model, model_budget_ledger as ledger, model_budget_recovery as recovery
from plugins.operations import model_budget_review as review
from plugins.operations.model_budget_settings import read
from plugins.operations.policy import local_day
from plugins.operations.usage_context import begin
from tests.plugins.test_operations_model_budget import configured as prepared


@pytest.fixture
def shop(tmp_path, monkeypatch):
    return prepared.__wrapped__(tmp_path, monkeypatch)


def reserve(store):
    policy = store.policy()[1]
    identity = model.reserve_call(store, policy, local_day(policy))
    context = begin(store, identity, task_id=identity)
    recovery.attach(store, identity, context, 0)
    return identity, context


def response(tokens, **values):
    return SimpleNamespace(usage={"total_tokens": tokens, **values})


def test_duplicate_or_weaker_receipts_cannot_erase_a_settled_charge(shop):
    identity, context = reserve(shop)
    ledger.settle(shop, identity, response(45), context, 0)
    for later in (None, response(0), response(450), response(45)):
        ledger.settle(shop, identity, later, context, 0)
        usage = read(shop)["usage"]
        assert (usage["tokens"], usage["unknown"], usage["calls"]) == (45, 0, 1)


def test_partial_receipt_is_not_replaced_by_a_different_request(shop):
    first, original = reserve(shop)
    token_ledger.Attempt(context=original).finish(normalized={"total_tokens": 14})
    token_ledger.Attempt(context=original).finish(error=TimeoutError())
    ledger.settle(shop, first, None, original, 0)
    _, unrelated = reserve(shop)
    token_ledger.Attempt(context=unrelated).finish(normalized={"total_tokens": 600})
    with pytest.raises(ValueError):
        ledger.settle(shop, first, None, unrelated, 0)
    usage = read(shop)["usage"]
    assert (usage["tokens"], usage["unknown"]) == (14, 1)


def test_other_topic_cannot_attach_or_settle_a_shared_reservation(shop):
    identity, context = reserve(shop)
    scope = shop.workspace.create("第二主题", business=shop.scope["business_id"])
    other = shop.workspace.store(scope["business_id"], scope["topic_id"])
    with pytest.raises(ValueError):
        recovery.attach(other, identity, context, 0)
    with pytest.raises(ValueError):
        ledger.settle(other, identity, response(55), context, 0)
    assert read(shop)["usage"]["pending"] == 1


def test_concurrent_settlement_counts_each_provider_attempt_once(shop):
    identity, context = reserve(shop)
    for amount in (7, 11):
        token_ledger.Attempt(context=context).finish(normalized={"total_tokens": amount})
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(lambda _: ledger.settle(shop, identity, response(11), context, 0), range(8)))
    usage = read(shop)["usage"]
    assert (usage["tokens"], usage["pending"], usage["calls"]) == (18, 0, 1)


def test_partial_tokens_count_towards_draft_costs_even_when_an_attempt_fails(shop):
    from plugins.operations.draft_costs import summary

    shop.current_run_id = "writing"
    draft = shop.put("content", {"title": "测试", "run_id": "writing"})
    identity, context = reserve(shop)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 14})
    token_ledger.Attempt(context=context).finish(error=TimeoutError())
    ledger.settle(shop, identity, None, context, 0)
    group = summary(shop, draft)["groups"]["unknown"]
    assert (group["tokens"], group["unknown"], group["missing_price"]) == (14, 1, 1)


def test_live_overdue_reservation_waits_for_final_attempt_and_recovers_once(shop):
    identity, context = reserve(shop)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 9})
    last = token_ledger.Attempt(context=context)
    row, = review.report(shop)["items"]
    assert row["deadline"] - row["reserved"] == model.REQUEST_TIMEOUT
    recovery.recover(shop, now=row["deadline"] - 1)
    assert read(shop)["usage"]["pending"] == 1
    recovery.recover(shop, now=row["deadline"])
    report = review.report(shop)
    assert report["items"][0]["reason"] == "timeout"
    assert report["summary"]["unknown"] == 1 and report["summary"]["tokens"] == 9
    assert not report["summary"]["pending"]
    last.finish(normalized={"total_tokens": 12})
    token_ledger.finish_task(context)
    recovery.recover(shop, now=row["deadline"] + 61)
    usage = read(shop)["usage"]
    assert (usage["tokens"], usage["calls"], usage["unknown"]) == (21, 1, 0)
    assert review.report(shop)["items"][0]["reason"] == "recovered"
    for _ in range(2):
        ledger.settle(shop, identity, response(12, cost=0.04, currency="USD"), context, 0)
    summary = review.report(shop)["summary"]
    assert summary["tokens"] == 21 and summary["amounts"] == {"USD": "0.04"}
    assert summary["missing_price"] == 1


def test_recheck_uses_current_profile_not_the_path_in_a_migrated_context(shop, tmp_path):
    identity, context = reserve(shop)
    ledger.settle(shop, identity, None, context, 0)
    other = {**context, "path": str(tmp_path / "another.db")}
    token_ledger.start_task(identity, **{k: v for k, v in other.items() if k != "task_id"})
    token_ledger.Attempt(context=other).finish(normalized={"total_tokens": 800})
    token_ledger.finish_task(other)
    with shop.connection() as db:
        db.execute("UPDATE directory.model_budget_owners SET context=? WHERE id=?", (json.dumps(other), identity))
    day = local_day(shop.policy()[1])
    assert review.recheck(shop, {"id": identity, "day": day}) == {"state": "unknown", "tokens": 0}
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 8})
    token_ledger.finish_task(context)
    assert review.recheck(shop, {"id": identity, "day": day}) == {"state": "confirmed", "tokens": 8}
    assert read(shop)["usage"]["calls"] == 1


def test_price_and_usage_are_separate_facts_and_different_currencies_never_merge(shop):
    for tokens, cost, unit in ((5, 0.05, "usd"), (None, 0.1, "CNY"), (8, None, "USD"),
                               (1, 0, "USD"), (7, -1, "CNY"), (2, float("nan"), "USD")):
        identity, context = reserve(shop)
        ledger.settle(shop, identity, response(tokens, cost=cost, currency=unit), context, 0)
    result = review.report(shop)
    assert result["summary"] == {"reservations": 6, "unknown": 1, "pending": 0, "tokens": 23,
                                 "missing_price": 3, "amounts": {"USD": "0.05", "CNY": "0.1"}}
    assert result["items"][0]["state"] == "unknown"
    assert "path" not in json.dumps(result) and "pid" not in json.dumps(result)


def test_legacy_live_reservation_receives_a_finite_window_on_upgrade(shop):
    identity, context = reserve(shop)
    with shop.connection() as db:
        db.execute("DROP TABLE directory.model_budget_checks")
    current = shop.workspace.store(shop.scope["business_id"], shop.scope["id"])
    item, = review.report(current)["items"]
    assert item["state"] == "pending" and item["deadline"] > time.time()
    recovery.recover(current, now=item["deadline"] + 1)
    assert review.report(current)["items"][0]["reason"] == "timeout"
    ledger.settle(current, identity, response(14), context, 0)
    assert read(current)["usage"]["tokens"] == 14


def test_legacy_shared_task_ranges_stay_unknown_instead_of_charging_another_reservation(shop):
    first, context = reserve(shop)
    second, _ = reserve(shop)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 21})
    token_ledger.finish_task(context)
    with shop.connection() as db:
        db.execute("UPDATE directory.model_budget_owners SET context=? WHERE id=?", (json.dumps(context), second))
    ledger.settle(shop, first, None, context, 0)
    recovery.recover(shop, now=time.time() + model.REQUEST_TIMEOUT + 1)
    report = review.report(shop)
    assert report["summary"]["tokens"] == 21
    assert report["items"][0]["id"] == second and report["items"][0]["reason"] == "unmatched"


def test_late_callbacks_keep_the_profile_that_created_the_store(shop, tmp_path):
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    identity, context = reserve(shop)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 9})
    token_ledger.finish_task(context)
    different = tmp_path / "other-home"
    token = set_hermes_home_override(different)
    try:
        ledger.settle(shop, identity, None, context, 0)
        assert read(shop)["usage"]["tokens"] == 9
    finally:
        reset_hermes_home_override(token)
    assert not (different / "state.db").exists()


def test_late_receipt_is_credited_only_to_the_original_billing_day(shop):
    from datetime import datetime, timedelta, UTC

    shop.execution_now = datetime(2026, 12, 20, 12, tzinfo=UTC)
    identity, context = reserve(shop)
    ledger.settle(shop, identity, None, context, 0)
    first = review.report(shop)["day"]
    shop.execution_now += timedelta(days=1)
    assert review.report(shop)["other_days"] == [{"day": first, "unknown": 1}]
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 81})
    token_ledger.finish_task(context)
    review.recheck(shop, {"day": first, "id": identity})
    assert review.report(shop, first)["summary"]["tokens"] == 81
    assert review.report(shop)["summary"]["tokens"] == 0
    assert not review.report(shop)["other_days"]


def test_unfinished_usage_is_preserved_when_budget_checks_overlap(shop):
    identity, context = reserve(shop)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 16})
    late = token_ledger.Attempt(context=context)
    now = time.time() + model.REQUEST_TIMEOUT + 1
    recovery.recover(shop, now=now)
    assert review.report(shop)["summary"]["tokens"] == 16
    late.finish(normalized={"total_tokens": 34})
    token_ledger.finish_task(context)
    params = {"id": identity, "day": local_day(shop.policy()[1])}
    with ThreadPoolExecutor(max_workers=4) as workers:
        calls = [workers.submit(review.recheck, shop, params) for _ in range(3)]
        ledger.settle(shop, identity, response(34, cost=0.15, currency="USD"), context, 0)
        assert all(f.result(timeout=10)["tokens"] == 50 for f in calls)
    summary = review.report(shop)["summary"]
    assert summary["amounts"] == {"USD": "0.15"} and summary["tokens"] == 50
    assert summary["reservations"] == 1 and not summary["unknown"]


def test_private_reconciliation_cannot_override_totals_or_reissue_requests(shop, monkeypatch):
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    monkeypatch.setattr("agent.auxiliary_client.call_llm", lambda **kw: pytest.fail("unexpected model request"))
    identity, context = reserve(shop)
    ledger.settle(shop, identity, None, context, 0)
    day = local_day(shop.policy()[1])
    scope = {"business_id": shop.scope["business_id"], "topic_id": shop.scope["id"]}
    peer = shop.workspace.create("另一个主题", business=scope["business_id"])
    url = "/api/plugins/operations/model-budget/receipts"
    body = {"id": identity, "day": day}
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.get(url).status_code >= 400
        assert client.get(url, params=peer).json()["items"] == []
        assert client.post(url, params=peer, json=body).status_code == 400
        for patch in ({"tokens": 0}, {"cost": 0.5}, {"day": "1990-01-01"}, {"path": "foreign"}):
            assert client.post(url, params=scope, json={**body, **patch}).status_code == 400
        assert client.get(url, params=scope).json()["items"][0]["reason"] == "missing"
        token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 26})
        token_ledger.finish_task(context)
        for _ in range(2):
            assert client.post(url, params=scope, json=body).json() == {"state": "confirmed", "tokens": 26}
        summary = client.get(url, params=scope).json()["summary"]
        assert summary["tokens"] == 26 and summary["unknown"] == 0 and summary["missing_price"] == 1
    assert read(shop)["usage"]["calls"] == 1
