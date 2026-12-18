"""Compare like-for-like evidence without converting missing samples into measured zeroes."""
from plugins.operations import analytics, analysis_views, industry
from plugins.operations.organization import material_id
from tests.plugins.operations_support import industry_response
from tests.plugins.test_operations_incremental_cache import configured


def add(store, policy, day, name, keywords, *, site="one.test", category="教程", body=None, relevant=True):
    source = {"id": name, "scope_topic": policy["topic"], "day": day, "title": name, "text": body or name,
              "url": f"https://{site}/{name}"}
    store.put("source", source, name)
    if keywords is not None:
        store.put("organized_source", {"category": category, "relevant": relevant, "keywords": keywords,
                  "summary": name, "facts": [], "opinions": [], "uncertainties": [], "text_truncated": False},
                  material_id(policy, source))


def test_shares_growth_period_dedup_and_source_yield(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch, count=0)
    add(store, policy, "2026-10-28", "old", ["通关", "旧版"], body="相同正文")
    add(store, policy, "2026-10-27", "other", [], category="测评")
    add(store, policy, day, "a", ["通关", "通关", "新手"], body="相同正文")
    add(store, policy, day, "dup", ["通关"], body="相同正文")
    add(store, policy, "2026-11-03", "b", ["通关"], site="two.test")
    add(store, policy, day, "c", ["新手"], category="测评")
    add(store, policy, day, "d", [], category="测评")
    add(store, policy, day, "skipped", ["错误"], relevant=False)
    add(store, policy, day, "waiting", None)
    result = analytics.analyze(store, policy, day, 1)
    report = store.objects("analytics_report")[0]
    assert report["model_calls"] == 0 and len(report["evidence"]) == 4
    sample = report["sources"]["sample"]
    current = sample["current"]
    assert (current["effective"], current["sites"], current["days"], current["period_days"]) == (4, 2, 2, 7)
    assert current["duplicate_pct"] == 14.29 and current["effective_pct"] == 57.14
    assert current["warnings"] and sample["previous"]["effective"] == 2
    terms = {row["name"]: row for row in sample["keywords"]}
    assert set(terms) == {"通关", "旧版", "新手"}
    row = terms["通关"]
    assert row["small_sample"]
    assert (row["count"], row["previous"], row["growth_pct"], row["days"]) == (2, 1, 100, 2)
    assert row["share_pct"] == row["previous_share_pct"] == 50 and row["change_pp"] == 0
    assert terms["新手"]["status"] == "new" and terms["新手"]["growth_pct"] is None
    assert terms["旧版"]["growth_pct"] == -100 and terms["旧版"]["change_pp"] == -50
    assert all(row["change_pp"] == 0 for row in sample["categories"])
    site = next(row for row in sample["sites"] if row["name"] == "one.test")
    assert not site["small_sample"] and sample["sites"][1]["small_sample"]
    assert (site["collected"], site["read"], site["organized"], site["effective"], site["effective_pct"]) == (6, 5, 4, 3, 50)
    for fmt in ("markdown", "csv"):
        exported = analysis_views.export(store, result["report_id"], fmt)["content"]
        assert "通关" in exported and "one.test" in exported and "新手" in exported


def test_no_baseline_and_public_agent_context_does_not_change_evidence_cache(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch, count=0)
    add(store, policy, day, "one", ["入门"])
    analytics.analyze(store, policy, day, 1)
    sample = store.objects("analytics_report")[0]["sources"]["sample"]
    term, = sample["keywords"]
    assert term["status"] == "unavailable" and term["previous_share_pct"] is None
    assert term["growth_pct"] is None and term["change_pp"] is None
    calls = []
    monkeypatch.setattr(industry, "generate", lambda *args, **kwargs: calls.append(args[-1]) or industry_response(args[-1]))
    industry.analyze(store, policy, day, 1)
    context = calls[0]["sample_context"]
    assert context["current"]["effective"] == 1 and context["current"]["warnings"]
    assert context["keywords"][0]["name"] == "入门" and context["sites"][0]["effective_pct"] == 100
    assert len(calls[0]["evidence"]) == 1
    add(store, policy, "2026-10-28", "before", ["入门"])
    analytics.analyze(store, policy, day, 1)
    industry.analyze(store, policy, day, 1)
    assert len(calls) == 1 and store.objects("industry_report")[0]["model_calls"] == 0
    assert store.objects("analytics_report")[0]["sources"]["sample"]["keywords"][0]["change_pp"] == 0
