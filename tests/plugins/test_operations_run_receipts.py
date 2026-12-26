"""Business users can reconcile a stage without seeing private model inputs or mixing runs."""
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import model, model_budget_receipts
from plugins.operations.model_budget_ledger import topic_id
from tests.plugins import test_operations_task_consumption as usage

shop = usage.shop


def charge(shop, role, tokens, cost, unit="CNY", *, followups=0):
    store, policy, day = shop
    key = model.reserve_call(store, policy, day, role=role)
    if followups:
        store.event("agent_followups", {"day": day, "role": role, "budget_id": key, "count": followups,
                                        "quota_exempt": role == "research"})
    model_budget_receipts.apply(store, key, topic_id(store), model_budget_receipts.Receipt(tokens, True), "confirmed",
                                cost=(cost, unit))
    store.event("usage", {"day": day, "budget_id": key, "role": role,
                          "tokens": {"total_tokens": tokens}, "private": "never render this"})
    return key


def scope_of(store):
    return dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])


def test_history_scope_and_on_demand_endpoint_do_not_borrow_another_topic_or_batch(shop, tmp_path):
    store, _, day = shop
    (tmp_path / "config.yaml").write_text("{}")
    work = tmp_path / "profiles" / "work"
    work.mkdir(parents=True)
    (work / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    slot = "manual:batch_a"
    store.put("manual_run", dict(day=day, version=1), slot)
    first = store.start_run(day, "research", slot, 1)
    key = charge(shop, "research", 30, 0.04, followups=2)
    store.finish_run(first, "completed")
    failed = store.start_run(day, "topics", slot, 1)
    charge(shop, "topics", 10, 0.1, "USD")
    store.finish_run(failed, "failed", "secret reason")
    retry = store.start_run(day, "topics", slot + ":retry:" + failed, 1)
    charge(shop, "topics", 20, 0.2, "USD")
    store.finish_run(retry, "completed")
    draft = store.start_run(day, "content", slot, 1)
    charge(shop, "content", 17, 0.01)
    charge(shop, "cover", 5, None, None)
    store.finish_run(draft, "completed")
    for nearby in ("manual:batchXa", slot + ":other", slot + ":retry:not-a-real-run", "daily:10:00"):
        separate = store.start_run(day, "study", nearby, 1)
        charge(shop, "decision", 880, 990)
        store.finish_run(separate, "completed")

    scope = scope_of(store)
    other = store.workspace.create("另一主题", business=scope["business_id"])
    path = f"/api/plugins/operations/runs/{draft}/receipts"
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        history = client.get("/api/plugins/operations/library/history", params=scope)
        assert history.json()["receipt_scope"] == scope
        assert client.get(path).status_code == 404
        assert client.get(path, params={**scope, "profile": "work"}).status_code == 404
        assert client.get(path, params=other).status_code == 404
        response = client.get(path, params=scope)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["scope"] == scope and report["day"] == day and report["version"] == 1
        assert report["group"] == "manual" and report["run"]["id"] == draft
        assert client.get(path, params=scope).json() == report
    for private in ("secret reason", "never render this", slot, key, first):
        assert private not in json.dumps(report)
    assert report["total"]["tokens"] == 82
    assert report["total"]["costs"] == {"CNY": "0.05", "USD": "0.3"}
    assert report["total"]["unpriced"] and not report["total"]["incomplete"]
    assert report["total"]["requests"] == 7 and report["total"]["exempt"] == 3
    assert report["total"]["followups"] == 2
    stages = {row["stage"]: row for row in report["stages"]}
    assert stages["topics"]["states"] == {"completed": 1, "failed": 1}
    assert stages["topics"]["usage"]["tokens"] == 30
    assert stages["research"]["usage"]["exempt"] == 3
    assert report["run"]["usage"]["tokens"] == 22
    assert {r["role"]: r["tokens"] for r in report["run"]["roles"]} == {"content": 17, "cover": 5}


def test_resumed_runs_late_images_and_unknown_receipts_stay_distinct(shop, monkeypatch):
    from plugins.operations import run_receipts

    store, policy, day = shop
    first = store.start_run(day, "content", "manual:batch_a", 1)
    usage.generate(shop, monkeypatch, 0.2)
    store.finish_run(first, "paused")
    run = store.start_run(day, "content", "manual:batch_a:resume:1", 1)
    model.reserve_call(store, policy, day, role="content")
    image = dict(day="2000-01-01", visual_set_id="art", attempt_id="one",
                 tokens={"total_tokens": 11}, cost=0.03, currency="USD")
    store.event("image_call", {k: v for k, v in image.items() if k in ("day", "visual_set_id", "attempt_id")})
    store.event("image_usage", image)
    store.event("image_usage", image)
    store.finish_run(run, "interrupted")
    report = run_receipts.read(store, run)
    assert report["total"]["tokens"] == 23 and report["total"]["incomplete"]
    assert report["total"]["images"] == 1 and report["total"]["pending"] == 1
    assert report["total"]["costs"] == {"USD": "0.03", "CNY": "0.2"}
    assert report["run"]["usage"]["tokens"] == 11
    roles = {item["role"]: item for item in report["run"]["roles"]}
    assert roles["content"]["tokens"] is None and roles["content"]["incomplete"]
    assert roles["image"]["tokens"] == 11 and roles["image"]["requests"] == 1
    prior = run_receipts.read(store, first)["run"]["usage"]
    assert (prior["prompt"], prior["cache_read"], prior["cache_write"], prior["output"]) == (10, 5, 1, 2)


def test_same_plan_only_and_no_charge_inferred_from_unlinked_events(shop):
    from plugins.operations import run_receipts

    store, _, day = shop
    store.manual_run_id = None
    run = store.start_run(day, "study", "operator:study", 1)
    charge(shop, "decision", 0, 0)
    store.finish_run(run, "completed")
    other = store.start_run(day, "research", "daily:research", 1)
    store.event("usage", {"tokens": {"total_tokens": 121}, "role": "untrusted-role"})
    store.finish_run(other, "failed")
    empty = store.start_run(day, "topics", "daily:topics", 1)
    store.finish_run(empty, "skipped")
    third = store.start_run(day, "content", "daily:content", 2)
    charge(shop, "content", 600, 6)
    store.finish_run(third, "completed")
    report = run_receipts.read(store, run)
    assert report["group"] == "scheduled" and len(report["stages"]) == 3
    assert report["run"]["usage"]["tokens"] == 0 and report["run"]["usage"]["costs"] == {"CNY": "0"}
    assert report["total"]["incomplete"] and report["total"]["unpriced"]
    assert report["total"]["costs"] == {"CNY": "0"}
    assert "untrusted-role" not in str(report) and report["total"]["tokens"] is None
    assert run_receipts.read(store, empty)["run"]["usage"] is None
    with pytest.raises(KeyError):
        run_receipts.read(store, "missing")


def test_a_reservation_claimed_by_unrelated_runs_is_not_charged_to_either(shop):
    from plugins.operations import run_receipts, task_consumption

    store, _, day = shop
    run = store.start_run(day, "study", "manual:batch_a", 1)
    budget = charge(shop, "decision", 220, 0.7)
    store.finish_run(run, "completed")
    store.manual_run_id = "batch_b"
    other = store.start_run(day, "topics", "manual:batch_b", 1)
    store.event("model_call", dict(day=day, budget_id=budget, role="topics"))
    store.finish_run(other, "failed")
    for identity in (run, other):
        report = run_receipts.read(store, identity)
        assert report["total"]["tokens"] is None and not report["total"]["costs"]
        assert report["total"]["incomplete"]
    assert all(not item["costs"] and item["incomplete"] for item in task_consumption.by_role(store, day)["items"])
    from plugins.operations.report_summary import consumption
    from plugins.operations.run_scope import ReportScope
    store.manual_run_id = "batch_a"
    assert "220 Token" not in "".join(consumption(ReportScope(store, day)))


def test_independent_and_running_work_is_not_folded_into_the_daily_plan(shop):
    from plugins.operations import run_receipts

    store, policy, day = shop
    store.manual_run_id = None
    previous = store.start_run(day, "content", "daily:10:00", 1)
    charge(shop, "content", 81, 0.5)
    store.finish_run(previous, "completed")
    run = store.start_run(day, "content_repair", "repair:other", 1)
    model.reserve_call(store, policy, day, role="content")
    report = run_receipts.read(store, run)
    assert report["group"] == "single" and report["run"]["state"] == "running"
    assert report["run"]["usage"]["pending"] == 1
    assert report["total"]["tokens"] is None and not report["total"]["costs"]
