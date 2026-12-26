"""Multiple windows may finish a search or a failed read in a different order."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from plugins.operations import collection_agent, workflow
from plugins.operations.collection_ledger import budget, load, save
from plugins.operations.store import Store
from tests.plugins.test_operations_collection_agent import scenario


@pytest.fixture
def environment(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    monkeypatch.setattr(collection_agent, "text_model_settings", lambda: {"default": "local-test"})
    return store, policy, day, queries, reads


def new_window(store, policy, day):
    stats = dict(limit=5, read_limit=1, query_limit=1, searches=0, queries=[], search_errors=0,
                 duplicate_links=0, invalid_urls=0, attempted=0, rechecks=0)
    return collection_agent.CollectionAgent(Store(store.path), policy, day, stats, {}, {}, 0, 0)


def test_concurrent_windows_share_one_model_decision_but_another_topic_is_independent(environment, monkeypatch, tmp_path):
    store, policy, day, *_ = environment
    windows = [new_window(store, policy, day) for _ in range(2)]
    start = Barrier(2, timeout=10)
    calls = []

    def generate(*args, completion, **kwargs):
        scout = completion.access.research
        calls.append(scout.store.path)
        scout.discover(1)
        return {"plan": "这批无合适来源", "scores": [[1, 30]]}

    def collect(scout):
        start.wait()
        return scout.select()

    monkeypatch.setattr(collection_agent.model, "generate", generate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(collect, windows)) == [[], []]
    assert calls == [store.path]
    assert sum(bool(row.lease) for row in windows) == 1
    other = Store(tmp_path / "peer.db")
    other.configure(policy, 0)
    assert not new_window(other, policy, day).select()
    assert calls == [store.path, other.path]


def test_delayed_window_reuses_a_plan_saved_after_it_started(environment, monkeypatch):
    store, policy, day, _, _ = environment
    waiting = new_window(store, policy, day)
    calls = []

    def generate(*args, completion, **kwargs):
        calls.append(completion)
        completion.access.research.discover(1)
        return {"plan": "选定方向", "scores": [[1, 50]]}

    monkeypatch.setattr(collection_agent.model, "generate", generate)
    workflow.research(store, policy, day, 2)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.expires',0) WHERE kind='collection_strategy_lease'")
    assert not waiting.select()
    assert len(calls) == 1
    assert waiting.stats["plan_reused"] and waiting.stats["plan"] == "选定方向"


@pytest.mark.parametrize("replaced", [False, True])
def test_expired_model_cannot_replace_a_newer_plan_or_spend_a_read(environment, monkeypatch, replaced):
    store, policy, day, _, reads = environment
    peer = Store(store.path)

    def generate(*args, completion, **kwargs):
        scout = completion.access.research
        scout.discover(1)
        with peer.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.expires',0) WHERE kind='collection_strategy_lease'")
        if replaced:
            from plugins.operations.collection_strategy import acquire
            _, ticket = acquire(peer, policy, scout.key, collection_agent.digest(collection_agent.INSTRUCTION),
                                300, allow_model=True)
            assert ticket and ticket != scout.lease
        peer.put("collection_strategy", {"plan": "新窗口的结论", "rubric": collection_agent.digest(collection_agent.INSTRUCTION),
                                        "scores": {}, "until": time.time() + 3600}, scout.key)
        return {"plan": "迟到的结论", "scores": [[1, 92]]}

    monkeypatch.setattr(collection_agent.model, "generate", generate)
    result = workflow.research(store, policy, day, 2)
    assert not reads and not budget(store, day)
    assert store.objects("collection_strategy")[0]["plan"] == "新窗口的结论"
    assert "失效" in result["reason"] and "迟到的结论" not in str(result)


def test_late_cooldowns_merge_without_losing_new_scores_or_shortening_a_404(environment):
    store, policy, day, *_ = environment
    one, two = (new_window(store, policy, day) for _ in range(2))
    digest = collection_agent.digest
    now = time.time()
    scores = {"sample": [84, now + 600]}
    store.put("collection_strategy", {"plan": "保留已有评分", "rubric": digest(collection_agent.INSTRUCTION),
                                     "scores": scores, "until": now + 600}, one.key)
    a, b = "https://example.org/a", "https://example.org/b"
    for owner, address, error in [(one, a, "404"), (two, b, "504"), (two, a, "timeout")]:
        with owner.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            owner.observe(db, address, {"error": error})
    record, = store.objects("collection_strategy")
    assert record["plan"] == "保留已有评分" and record["scores"] == scores
    assert record["cooldown"][digest(a)] >= now + 7 * 86400
    assert record["cooldown"][digest(b)] >= now + 3600


def test_a_score_is_bound_to_the_offered_metadata_even_if_a_later_search_reuses_the_url(environment, monkeypatch):
    from tools import web_tools

    store, policy, day, _, reads = environment
    current = ["公开评测"]
    url = "https://example.org/page"

    def search(query, limit):
        return json.dumps({"data": {"web": [{"url": url, "title": current[0], "description": "同一链接"}]}})

    def generate(*args, completion, **kwargs):
        scout = completion.access.research
        first = scout.discover(1)
        current[0] = "另一个主题"
        scout.discover(2)
        assert scout.pool[url]["title"] == current[0]
        return {"plan": "仅评价第一版", "scores": [[first["items"][0][0], 95]]}

    monkeypatch.setattr(web_tools, "web_search_tool", search)
    monkeypatch.setattr(collection_agent.model, "generate", generate)
    result = workflow.research(store, policy, day, 2)
    assert not reads and result["qualified"] == 0
    assert not store.objects("collection_strategy")[0]["scores"]
    assert result["changed_candidates"] == 1 and "候选" in result["reason"]


@pytest.mark.parametrize("change", ["cooldown", "score", "expiry"])
def test_reservation_rechecks_reviewed_version_before_charging(environment, monkeypatch, change):
    from plugins.operations.collection_ledger import reserve

    store, policy, day, _, reads = environment
    first = new_window(store, policy, day)

    def generate(*args, completion, **kwargs):
        completion.access.research.discover(1)
        return {"plan": "核对原链接", "scores": [[1, 92]]}

    monkeypatch.setattr(collection_agent.model, "generate", generate)
    (url, _), = first.select()
    peer = Store(store.path)
    record = load(peer, first.key)
    if change == "expiry":
        record["until"] = 0
    elif change == "score":
        record["scores"][first.ids[url]][0] = 20
    else:
        record["cooldown"][collection_agent.digest(url)] = time.time() + 3600
    save(peer, "collection_strategy", first.key, record)
    assert load(store, first.key) == record
    assert reserve(store, policy, day, url, claim="old", scout=first) is None
    assert not budget(store, day) and not reads
    assert not store.objects("collection_attempt")
