"""Read-only search stays bound to the account and topic that requested it."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from plugins.operations import login_status, workspace_broker
from plugins.operations.policy import DEFAULT
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def reader(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    policy = deepcopy(DEFAULT)
    policy.update(topic="采集主题", goal="查找资料", account_id="me", enabled=True)
    policy["modules"]["research"] = True
    store.configure(policy, 0)
    workspace_broker.poll(directory, store.scope["account"], "web", True)
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web",
                                 "state": "logged_in", "account_id": "me"})
    return store


def search(**overrides):
    return {"readonly_inventory": "xiaohongshu_collection", "operation": "search",
            "account_id": "me", **({"keyword": "手冲", "limit": 2} if "operation" not in overrides else {}),
            **overrides}


@pytest.mark.parametrize("fields", [
    {"operation": "publish"}, {"limit": True}, {"limit": 6}, {"keyword": " "},
    {"kind": "publish"}, {"action": "comment"}, {"url": "https://example.org/"},
    {"account_id": "other"}, {"topic_id": "other"}, {"business_id": "other"},
    {"operation": "read", "url": "https://example.org/other"},
    {"operation": "read", "url": "https://www.xiaohongshu.com/explore/" + "1" * 24,
     "fallback_url": "https://example.org"},
])
def test_bad_collection_never_enters_the_legacy_queue(reader, fields):
    with pytest.raises(ValueError):
        reader.enqueue("account", search(**fields))
    with reader.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()


def test_recheck_login_before_claim_and_refuse_without_a_lease(reader):
    identity = reader.enqueue("account", search())
    login_status.observe(reader, {"platform": "xiaohongshu", "worker": "web",
                                  "state": "verification", "account_id": ""})
    assert reader.claim("web") is None
    row = reader.command(identity)
    assert row["result"]["state"] == "blocked"
    assert row["result"]["submitted"] is False
    with reader.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()


def test_live_search_is_pinned_to_its_request_policy(reader):
    identity = reader.enqueue("account", search())
    version, policy = reader.policy()
    reader.configure({**policy, "goal": "目标已改变"}, version)
    assert reader.claim("web") is None
    assert reader.command(identity)["state"] in ("cancelled", "done")


def test_one_note_observation_keeps_the_private_navigation_url_for_its_web_reader():
    from plugins.operations.execution.search import SearchRequest
    from plugins.operations.execution.xhs_read import search_results

    identity = "123456abcdef" * 2
    site = "https://www.xiaohongshu.com"
    signed = f"{site}/search_result/{identity}?xsec_token=fixture"
    response = {"urls": [signed, f"{site}/explore/{identity}"],
                "observation": {"platform": "xiaohongshu", "intent": "content.search", "ids": [identity]}}
    assert search_results(SearchRequest("手冲", 2), response) == [signed]
    response["observation"]["ids"] = ["a" * 24]
    with pytest.raises(ValueError, match="标识"):
        search_results(SearchRequest("手冲", 2), response)


def test_valid_search_binds_scope_before_dispatch(reader):
    identity = reader.enqueue("account", search())
    queued = json.loads(reader.command(identity)["payload"])
    assert (queued["business_id"], queued["topic_id"], queued["account_slot"], queued["run_epoch"]) == (
        reader.scope["business_id"], reader.scope["id"], reader.scope["account"], reader.scope["run_epoch"])
    assert reader.claim("web")["id"] == identity


def test_common_search_samples_reproduce_the_bound_web_command_and_result():
    from plugins.operations.execution.search import SearchRequest
    from plugins.operations.execution.xhs_read import search_payload, search_results

    path = Path(__file__).parents[2] / "apps/desktop/src/plugins/operations/fixtures/content-search.json"
    sample = json.loads(path.read_bytes())
    request = SearchRequest(**sample["request"])
    assert search_payload(request) == {"operation": "search", **sample["request"]}
    assert search_results(request, {"urls": sample["web"], "observation": sample["observation"]}) == [
        sample["web"][0], sample["web"][2]]
    assert search_results(request, {"urls": []}) == []
    for invalid in sample["invalid"]:
        with pytest.raises((ValueError, TypeError)):
            SearchRequest(**invalid)
