"""Only complete, unchanged requests within one public document lineage can be reused."""

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from plugins.operations import collection, organization, organization_catalog, run_receipts
from plugins.operations.collection_revisit import snapshot
from plugins.operations.policy import DEFAULT
from plugins.operations.store import Store
from tests.plugins.operations_support import organized_response

URL = "https://example.org/guide"
OLD, NEXT = "2026-12-21", "2026-12-22"


def article(change=8, label="改订条款"):
    return "\n\n".join(
        f"## 第{i}节 {label if i == change else '原始条款'}\n" + str(i) * 5000 for i in range(9)
    )


@pytest.fixture
def series(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="手册", goal="提炼所有条款")
    policy["modules"].update(research=True, organize=True)
    store.configure(policy, 0)
    # Match a worker opened after the initial topic was named, including its prompt context.
    store = Store()
    calls = []

    def transport(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        if "workflow_outputs" in data:
            data = data["input"]
        calls.append(data)
        answer = organized_response(data)
        for request, row in zip(data["sources"], answer["items"]):
            if data["task"] == "organize_merge":
                summaries = json.loads(request["text"])
                row["summary"] = "；".join(r["summary"] for r in summaries)
            else:
                row["summary"] = request["text"].splitlines()[0]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))],
            usage={"total_tokens": 100, "cost": 0.01, "currency": "CNY"},
        )

    monkeypatch.setattr("agent.auxiliary_client.call_llm", transport)

    def collect(day, text, *, title="条款手册", author="资料组", url=URL):
        async def extract(*args, **kwargs):
            return json.dumps(
                {"results": [dict(content=text, title=title, author=author, published_at="2026-01-01")]}
            )

        monkeypatch.setattr("tools.web_tools.web_extract_tool", extract)
        history, previous, footprints = snapshot(store, policy["topic"], day)
        collection.read(store, policy, day, url, {}, 1, previous.get(url), footprints, history.get(url))
        return store.objects("source", day)[0]

    def organize(day, version=1):
        return organization.organize(store, store.policy()[1], day, version)

    prior = collect(OLD, article(-1))
    assert organize(OLD)["organized"] == 1
    assert len(calls) == 4 and calls[-1]["task"] == "organize_merge"
    calls.clear()
    return store, prior, calls, collect, organize


def test_an_updated_tail_reuses_two_whole_groups_and_rebuilds_all_evidence(series):
    store, prior, calls, collect, organize = series
    source = collect(NEXT, article())
    assert source["previous_url_source_id"] == prior["id"]
    run = store.start_run(NEXT, "organize", "manual:revision", 1)
    result = organize(NEXT)
    store.finish_run(run, "completed", result=result)
    assert [c["task"] for c in calls] == ["organize_sources", "organize_merge"]
    assert [s["text"].splitlines()[0] for s in calls[0]["sources"]] == ["## 第8节 改订条款"]
    assert prior["id"] not in json.dumps(calls)
    merged = json.loads(calls[-1]["sources"][0]["text"])
    assert [row["part"] for row in merged] == list(range(1, 10))
    assert "改订条款" in merged[-1]["summary"]
    assert result["reused_segments"] == 8 and result["reused_batches"] == 2
    assert result["reused"] == 0 and result["added"] == 1 and result["pending"] == 0
    (record,) = store.objects("organized_source", NEXT)
    assert record["coverage"]["segments_completed"] == record["coverage"]["segments_total"] == 9
    assert record["coverage"]["reused_segments"] == 8 and record["source_id"] == source["id"]
    assert store.objects("organized_source", OLD)[0]["source_id"] == prior["id"]
    assert record["source_signature"] == organization.material_id(store.policy()[1], source)
    _, evidence = organization.production_evidence(store, store.policy()[1], NEXT)
    assert [row["id"] for row in evidence] == [source["id"]]
    counts = organization_catalog.catalog(store)["latest_counts"]
    assert counts["reused_segments"] == 8 and counts["reused_batches"] == 2
    receipt = run_receipts.read(store, run)["run"]
    assert receipt["usage"]["requests"] == 2 and receipt["usage"]["tokens"] == 200
    assert receipt["output"]["counts"]["reused_segments"] == 8


def test_changing_one_member_requires_its_entire_original_group(series):
    _, _, calls, collect, organize = series
    collect(NEXT, article(2))
    saved = organize(NEXT)
    assert [len(c["sources"]) for c in calls] == [4, 1]
    assert saved["reused_segments"] == 5
    assert "改订条款" in calls[-1]["sources"][0]["text"]


@pytest.mark.parametrize(
    "change",
    [
        "author",
        "title",
        "origin",
        "rule",
        "route",
        "context",
        "revoked",
        "no-proof",
        "recycled",
        "tamper",
        "debug",
        "workflow",
        "hidden-classification",
        "partial",
    ],
)
def test_other_input_or_untrusted_provenance_never_inherits_a_classification(series, monkeypatch, change):
    store, prior, calls, collect, organize = series
    fields = {
        "author": {"author": "不同作者"},
        "title": {"title": "不同标题"},
        "origin": {"url": "https://other.example/guide"},
    }
    source = collect(NEXT, article(), **fields.get(change, {}))
    if change == "rule":
        monkeypatch.setattr(organization, "INSTRUCTION", organization.INSTRUCTION + "新规则")
    if change == "route":
        monkeypatch.setattr("plugins.operations.model_fingerprint.fingerprint", lambda _: "other-route")
    if change == "context":
        store.plan_instruction = "本次只比较价格"
    if change == "debug":
        store.debug_id = "debug:other"
    if change == "workflow":
        store.flow_inputs = [{"value": "临时流程输入"}]
    with store.connection() as db:
        if change == "partial":
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.format_incomplete',1) WHERE kind='organized_source'"
            )
        if change == "hidden-classification":
            db.execute("UPDATE objects SET kind='recycled_organized_source' WHERE kind='organized_source'")
        if change == "revoked":
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (prior["id"],))
        if change == "recycled":
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (prior["id"],))
        if change == "no-proof":
            db.execute(
                "UPDATE objects SET data=json_remove(data,'$.batch_proof') WHERE kind='organization_part'"
            )
        if change == "tamper":
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.summary','过期秘密') WHERE kind='organization_part'"
            )
    result = organize(NEXT)
    assert result["reused_segments"] == 0 and len(calls) == 4
    assert "过期秘密" not in json.dumps(calls, ensure_ascii=False)
    assert store.objects("organized_source", NEXT)[0]["source_id"] == source["id"]


def test_only_an_independent_complete_merge_can_commit_inherited_parts(series, monkeypatch):
    store, prior, calls, collect, organize = series
    current = collect(NEXT, article())
    from agent import auxiliary_client

    original = auxiliary_client.call_llm

    def withdraw(**kwargs):
        response = original(**kwargs)
        if calls[-1]["task"] == "organize_merge":
            with store.connection() as db:
                db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (prior["id"],))
        return response

    monkeypatch.setattr(auxiliary_client, "call_llm", withdraw)
    with pytest.raises(ValueError, match="来源|整理"):
        organize(NEXT)
    assert not store.objects("organized_source", NEXT)
    assert not store.objects("organization_merge", NEXT)
    assert not any(row.get("reused") for row in store.objects("organization_part", NEXT))
    monkeypatch.setattr(auxiliary_client, "call_llm", original)
    calls.clear()
    assert organize(NEXT)["organized"] == 1
    assert sum(len(row["sources"]) for row in calls if row["task"] == "organize_sources") == 8
    assert store.objects("organized_source", NEXT)[0]["source_id"] == current["id"]


def test_tight_budget_retains_only_fresh_work_and_resumes_the_merge(series):
    store, _, calls, collect, organize = series
    collect(NEXT, article())
    store.run_options = {"model_calls": 1}
    first = organize(NEXT)
    assert first["pending"] == 1 and not store.objects("organized_source", NEXT)
    assert len(calls) == 1 and len(calls[0]["sources"]) == 1
    calls.clear()
    resumed = Store()
    result = organization.organize(resumed, resumed.policy()[1], NEXT, 1)
    assert result["reused_segments"] == 8 and [c["task"] for c in calls] == ["organize_merge"]
    assert len(resumed.objects("organization_part", NEXT)) == 9
    calls.clear()
    collect("2026-12-23", article(8, "第三版条款"))
    again = Store()
    assert (
        organization.organize(again, again.policy()[1], "2026-12-23", 1)["reused_segments"] == 8
        and len(calls) == 2
    )
    assert "第三版条款" in calls[-1]["sources"][0]["text"]


@pytest.mark.parametrize("change", ["direction", "current", "document", "owner", "checkpoint"])
def test_changed_scope_or_checkpoint_during_merge_does_not_commit_a_mixed_article(
    series, monkeypatch, change
):
    store, prior, calls, collect, organize = series
    current = collect(NEXT, article())
    from agent import auxiliary_client

    original = auxiliary_client.call_llm

    def redirect(**kwargs):
        response = original(**kwargs)
        if calls[-1]["task"] == "organize_merge":
            with store.connection() as db:
                if change == "direction":
                    store.plan_instruction = "改为重点调查另一类证据"
                if change == "current":
                    db.execute(
                        "UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?",
                        (current["id"],),
                    )
                if change == "document":
                    db.execute(
                        "UPDATE objects SET data=json_set(data,'$.text','改写了原文') WHERE id=?",
                        (prior["id"],),
                    )
                if change == "owner":
                    db.execute(
                        "UPDATE directory.businesses SET paused=1 WHERE id=?", (store.scope["business_id"],)
                    )
                if change == "checkpoint":
                    db.execute(
                        "UPDATE objects SET data=json_set(data,'$.summary','后来改过') WHERE kind='organization_part' AND json_extract(data,'$.source_id')=?",
                        (prior["id"],),
                    )
        return response

    monkeypatch.setattr(auxiliary_client, "call_llm", redirect)
    with pytest.raises(ValueError):
        organize(NEXT)
    assert not store.objects("organized_source", NEXT)
    assert not any(row.get("reused") for row in store.objects("organization_part", NEXT))


def test_unavailable_current_revision_never_reaches_the_transport(series):
    store, _, calls, collect, organize = series
    current = collect(NEXT, article())
    with store.connection() as db:
        db.execute(
            "UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (current["id"],)
        )
    with pytest.raises(ValueError, match="来源"):
        organize(NEXT)
    assert not calls and not store.objects("organized_source", NEXT)


def test_missing_pieces_from_multiple_batches_still_pack_into_one_retry(series, monkeypatch):
    store, _, _, collect, organize = series
    collect(NEXT, article(), title="不同版本的标题")
    requests = []
    missing = {0, 5, 8}

    def interrupted(*args):
        data = args[-1]
        requests.append(data)
        answer = organized_response(data)
        if data["task"] == "organize_sources":
            answer["items"] = [
                row for row in answer["items"] if int(row["source_id"].rsplit(":", 1)[1]) not in missing
            ]
        return answer

    monkeypatch.setattr(organization, "generate", interrupted)
    assert organize(NEXT)["pending"] == 1
    assert len(store.objects("organization_part", NEXT)) == 6
    requests.clear()
    missing.clear()
    store.run_options = {"model_calls": 2}
    assert organize(NEXT)["pending"] == 0
    assert [row["task"] for row in requests] == ["organize_sources", "organize_merge"]
    assert [int(row["id"].rsplit(":", 1)[1]) for row in requests[0]["sources"]] == [0, 5, 8]


def test_recycled_parent_between_final_check_and_insert_rolls_back_all_inherited_rows(series, monkeypatch):
    store, prior, _, collect, organize = series
    collect(NEXT, article())
    original = store.put

    def withdraw(kind, *args, **kwargs):
        if kind == "organized_source":
            with store.connection() as db:
                db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (prior["id"],))
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(store, "put", withdraw)
    with pytest.raises(ValueError, match="来源"):
        organize(NEXT)
    assert not store.objects("organized_source", NEXT)
    parts = store.objects("organization_part", NEXT)
    assert len(parts) == 1 and not parts[0].get("reused")
