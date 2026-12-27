"""A pack boundary may change while a complete previous model request is still valid."""
import json

import pytest

from plugins.operations import organization
from plugins.operations.store import Store
from tests.plugins import test_operations_organization_revisions as revisions

series = revisions.series
OLD, NEXT = revisions.OLD, revisions.NEXT


def wider_header():
    # A configuration example increases the serialized request size without
    # moving any of the following nine section positions.
    parts = revisions.article(-1).split("\n\n")
    parts[0] = '## 第0节 增加配置示例\n' + '["","",""],' * 480
    return "\n\n".join(parts)


def requested(calls):
    return [[int(s["id"].rsplit(":", 1)[1]) for s in call["sources"]]
            for call in calls if call["task"] == "organize_sources"]


def verify_order(store, day, text, calls):
    summaries = [part.splitlines()[0] for part in text.split("\n\n")]
    result, = store.objects("organized_source", day)
    assert result["coverage"]["complete"] and result["coverage"]["segments_completed"] == len(summaries)
    assert result["summary"] == "；".join(summaries)
    assert calls[-1]["task"] == "organize_merge"
    data = json.loads(calls[-1]["sources"][0]["text"])
    assert [p["part"] for p in data] == list(range(1, len(summaries) + 1))
    assert [p["summary"] for p in data] == summaries


def test_an_earlier_capacity_change_does_not_reclassify_intact_groups(series):
    store, prior, calls, collect, organize = series
    text = wider_header()
    collect(NEXT, text)
    result = organize(NEXT)
    assert requested(calls) == [[0, 1, 2], [3]]
    assert result["reused_segments"] == 5 and result["reused_batches"] == 2
    from plugins.operations.organization_catalog import catalog
    current = next(r for r in catalog(store)["items"] if r["source_day"] == NEXT)
    assert current["coverage"]["reused_groups"] == [[5, 6, 7, 8], [9]]
    assert "reused_groups" not in json.dumps(calls)
    assert prior["id"] not in json.dumps(calls)
    verify_order(store, NEXT, text, calls)


def test_append_preserves_the_last_proven_group_across_a_later_edit_and_restart(series):
    store, _, calls, collect, organize = series
    text = revisions.article(-1) + "\n\n## 新增一节\n" + "一" * 5000 + "\n\n## 新增末节\n" + "二" * 5000
    collect(NEXT, text)
    assert organize(NEXT)["reused_segments"] == 9
    assert requested(calls) == [[9, 10]]
    verify_order(store, NEXT, text, calls)

    calls.clear()
    later = "2026-12-23"
    edited = text.replace("第2节 原始条款", "第2节 修改定义")
    collect(later, edited)
    fresh = Store()
    result = organization.organize(fresh, fresh.policy()[1], later, 1)
    assert result["reused_segments"] == 7 and result["reused_batches"] == 3
    assert fresh.objects("organized_source", later)[0]["coverage"]["reused_groups"] == [
        [5, 6, 7, 8], [9], [10, 11],
    ]
    assert requested(calls) == [[0, 1, 2, 3]]
    verify_order(fresh, later, edited, calls)


def test_capacity_change_resumes_only_the_final_merge_when_the_model_budget_runs_out(series):
    store, _, calls, collect, organize = series
    text = wider_header()
    collect(NEXT, text)
    run = store.start_run(NEXT, "organize", "manual:resize", 1)
    store.run_options = {"model_calls": 2}
    missing = organize(NEXT)
    store.finish_run(run, "needs_attention", result=missing)
    assert missing["pending"] == 1 and not store.objects("organized_source", NEXT)
    assert len(store.objects("organization_part", NEXT)) == 4
    assert not any(p.get("reused") for p in store.objects("organization_part", NEXT))
    calls.clear()
    fresh = Store()
    followup = fresh.start_run(NEXT, "organize", "manual:resume", 1)
    fresh.run_options = {"model_calls": 1}
    finished = organization.organize(fresh, fresh.policy()[1], NEXT, 1)
    fresh.finish_run(followup, "completed", result=finished)
    assert finished["pending"] == 0 and finished["reused_segments"] == 5
    assert [item["task"] for item in calls] == ["organize_merge"]
    verify_order(fresh, NEXT, text, calls)


@pytest.mark.parametrize("change", ["old-format", "missing", "disagree", "all-forged", "boolean", "no-proof", "scope", "coverage"])
def test_a_layout_never_substitutes_for_live_evidence_and_the_whole_request(series, change):
    store, _, calls, collect, organize = series
    text = wider_header()
    collect(NEXT, text)
    updates = {
        "old-format": "UPDATE objects SET data=json_remove(data,'$.batch_positions') WHERE kind='organization_part'",
        "missing": "DELETE FROM objects WHERE kind='organization_part' AND json_extract(data,'$.segment_id') LIKE '%:5'",
        "no-proof": "UPDATE objects SET data=json_remove(data,'$.batch_proof') WHERE kind='organization_part'",
        "coverage": """UPDATE objects SET data=json_set(data,'$.coverage.segments_total',5,
                       '$.coverage.segments_completed',5) WHERE kind='organized_source'""",
    }
    with store.connection() as db:
        if change in updates:
            db.execute(updates[change])
        elif change == "scope":
            store.plan_instruction = "这次只核对金额"
        else:
            layouts = {
                "boolean": {5: [4, 5, 6, True]},
                "disagree": {5: [4, 5, 6]},
                "all-forged": {i: [i] for i in range(4, 8)},
            }
            db.executemany("""UPDATE objects SET data=json_set(data,'$.batch_positions',json(?))
                              WHERE kind='organization_part' AND json_extract(data,'$.segment_id') LIKE ?""",
                           [(json.dumps(hint), f"%:{pos}") for pos, hint in layouts[change].items()])
    result = organize(NEXT)
    if change == "old-format":
        assert result["reused_segments"] == 5
    elif change in {"no-proof", "scope", "coverage"}:
        assert result["reused_segments"] == 0
    else:
        assert result["reused_segments"] == 1
        assert set(range(4, 8)).issubset({pos for group in requested(calls) for pos in group})
    verify_order(store, NEXT, text, calls)


def test_a_new_leading_section_cannot_move_an_old_result_to_another_position(series):
    store, _, calls, collect, organize = series
    text = "## 新前言\n" + "新" * 5000 + "\n\n" + revisions.article(-1)
    collect(NEXT, text)
    assert organize(NEXT)["reused_segments"] == 0
    assert [pos for group in requested(calls) for pos in group] == list(range(10))
    verify_order(store, NEXT, text, calls)


@pytest.mark.parametrize("change, inherited", [(2, 3), (5, 0)])
def test_a_repacked_retry_is_one_proven_request_even_if_the_positions_are_not_adjacent(series, monkeypatch, change, inherited):
    from agent import auxiliary_client

    store, _, calls, collect, organize = series
    collect(NEXT, revisions.article(-1), title="分批版手册")
    transport = auxiliary_client.call_llm

    def partial(**options):
        response = transport(**options)
        message = response.choices[0].message
        rows = json.loads(message.content)["items"]
        message.content = json.dumps({"items": [row for row in rows
                                                if int(row["source_id"].rsplit(":", 1)[1]) not in (0, 5, 8)]})
        return response

    with monkeypatch.context() as patch:
        patch.setattr(auxiliary_client, "call_llm", partial)
        assert organize(NEXT)["pending"] == 1
    calls.clear()
    assert organize(NEXT)["pending"] == 0
    assert requested(calls) == [[0, 5, 8]]
    later = "2026-12-23"
    text = revisions.article(change)
    collect(later, text, title="分批版手册")
    calls.clear()
    result = organize(later)
    assert result["reused_segments"] == inherited
    row, = store.objects("organized_source", later)
    assert row["coverage"].get("reused_groups", []) == ([[1, 6, 9]] if inherited else [])
    verify_order(store, later, text, calls)


def test_an_old_layout_change_at_commit_rejects_the_entire_copy(series, monkeypatch):
    store, prior, calls, collect, organize = series
    collect(NEXT, wider_header())
    save = store.put

    def change_prior(kind, *args, **kwargs):
        if kind == "organized_source":
            with store.connection() as db:
                db.execute("""UPDATE objects SET data=json_set(data,'$.batch_positions',json_array(5))
                              WHERE kind='organization_part' AND json_extract(data,'$.source_id')=?
                              AND json_extract(data,'$.segment_id') LIKE '%:5'""", (prior["id"],))
        return save(kind, *args, **kwargs)

    monkeypatch.setattr(store, "put", change_prior)
    with pytest.raises(ValueError, match="整理依据"):
        organize(NEXT)
    assert requested(calls) == [[0, 1, 2], [3]]
    assert not store.objects("organized_source", NEXT)
    assert not any(part.get("reused") for part in store.objects("organization_part", NEXT))
