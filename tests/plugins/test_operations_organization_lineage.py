"""A whole-document reuse may bridge two edits, but it contributes no new authority."""

import json

import pytest

from plugins.operations import organization
from tests.plugins import test_operations_organization_revisions as documents

series = documents.series
ARTICLE = documents.article
MIDDLE = documents.NEXT
LATEST = "2026-12-23"


def test_new_part_revision_survives_a_day_of_identical_content(series):
    store, prior, calls, collect, organize = series
    same = collect(MIDDLE, ARTICLE(-1))
    unchanged = organize(MIDDLE)
    assert not calls and unchanged["reused"] == 1 and unchanged["reused_segments"] == 0
    current = collect(LATEST, ARTICLE())
    assert current["previous_url_source_id"] == same["id"]
    report = organize(LATEST)
    assert report["reused_segments"] == 8 and report["reused_batches"] == 2
    assert [r["task"] for r in calls] == ["organize_sources", "organize_merge"]
    (evidence,) = store.objects("organized_source", LATEST)
    assert evidence["source_id"] == current["id"]
    assert "改订条款" in evidence["summary"]
    assert prior["id"] not in str(calls) and same["id"] not in str(calls)
    _, rows = organization.production_evidence(store, store.policy()[1], LATEST)
    assert [row["id"] for row in rows] == [current["id"]]


@pytest.mark.parametrize("change", ["revoked", "private", "source_deleted", "debug"])
def test_whole_reuse_requires_an_available_authorized_original(series, change):
    store, prior, calls, collect, organize = series
    current = collect(MIDDLE, ARTICLE(-1))
    with store.connection() as db:
        if change == "source_deleted":
            db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (prior["id"],))
        elif change == "private":
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (prior["id"],)
            )
        elif change == "revoked":
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (prior["id"],))
        else:
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.debug_id','debug:old') WHERE id=?", (prior["id"],)
            )
    result = organize(MIDDLE)
    assert result["reused"] == 0 and len(calls) == 4
    (row,) = store.objects("organized_source", MIDDLE)
    assert row["source_id"] == current["id"] and not row.get("reused_from")


def test_cannot_inherit_or_generate_after_current_source_is_withdrawn(series):
    store, _, calls, collect, organize = series
    current = collect(MIDDLE, ARTICLE(-1))
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (current["id"],))
    with pytest.raises(ValueError, match="来源"):
        organize(MIDDLE)
    assert not calls and not store.objects("organized_source", MIDDLE)


def test_last_moment_withdrawal_also_fences_the_whole_copy(series, monkeypatch):
    store, prior, calls, collect, organize = series
    collect(MIDDLE, ARTICLE(-1))
    original = store.put

    def withdraw(kind, *args, **kwargs):
        if kind == "organized_source":
            with store.connection() as db:
                db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (prior["id"],))
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(store, "put", withdraw)
    with pytest.raises(ValueError, match="来源"):
        organize(MIDDLE)
    assert not calls and not store.objects("organized_source", MIDDLE)


@pytest.mark.parametrize("withdrawn", ["original", "middle"])
def test_rechecking_both_sources_of_a_bridge_before_final_save(series, monkeypatch, withdrawn):
    store, prior, calls, collect, organize = series
    middle = collect(MIDDLE, ARTICLE(-1))
    assert organize(MIDDLE)["reused"] == 1
    collect(LATEST, ARTICLE())
    original = store.put

    def withdraw(kind, *args, **kwargs):
        if kind == "organized_source":
            item = prior if withdrawn == "original" else middle
            with store.connection() as db:
                db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (item["id"],))
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(store, "put", withdraw)
    with pytest.raises(ValueError, match="来源"):
        organize(LATEST)
    assert len(calls) == 2
    assert not store.objects("organized_source", LATEST)
    assert not any(row.get("reused") for row in store.objects("organization_part", LATEST))


@pytest.mark.parametrize("change", ["revoked", "cycle", "different_summary", "missing_original"])
def test_untrusted_previous_copy_requires_fresh_processing(series, change):
    store, prior, calls, collect, organize = series
    collect(MIDDLE, ARTICLE(-1))
    assert organize(MIDDLE)["reused"] == 1
    latest = collect(LATEST, ARTICLE())
    (middle,) = store.objects("organized_source", MIDDLE)
    with store.connection() as db:
        if change == "revoked":
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (prior["id"],))
        elif change == "different_summary":
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.summary','已更改') WHERE id=?", (middle["id"],)
            )
        else:
            link = middle["id"] if change == "cycle" else "organized:missing"
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.reused_from',?) WHERE id=?", (link, middle["id"])
            )
    assert organize(LATEST)["reused_segments"] == 0
    assert len(calls) == 4 and store.objects("organized_source", LATEST)[0]["source_id"] == latest["id"]


@pytest.mark.parametrize("moment", ["before", "saving"])
def test_short_sources_must_remain_available_at_both_boundaries(series, monkeypatch, moment):
    store, _, calls, collect, organize = series
    current = collect(MIDDLE, "## 本次修改\n本条仅适用于试用账户。")
    original = store.put

    def withdraw():
        with store.connection() as db:
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE id=?", (current["id"],)
            )

    def save(kind, *args, **kwargs):
        if kind == "organized_source":
            withdraw()
        return original(kind, *args, **kwargs)

    if moment == "before":
        withdraw()
    monkeypatch.setattr(store, "put", save)
    with pytest.raises(ValueError, match="来源"):
        organize(MIDDLE)
    assert len(calls) == (0 if moment == "before" else 1)
    assert not store.objects("organized_source", MIDDLE)


def test_withdrawing_source_on_first_part_insert_does_not_leave_a_checkpoint(series, monkeypatch):
    store, _, calls, collect, organize = series
    current = collect(MIDDLE, ARTICLE())
    original = store.put

    def withdraw(kind, *args, **kwargs):
        if kind == "organization_part":
            with store.connection() as db:
                db.execute(
                    "UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (current["id"],)
                )
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(store, "put", withdraw)
    with pytest.raises(ValueError, match="来源"):
        organize(MIDDLE)
    assert len(calls) == 1
    assert not store.objects("organization_part", MIDDLE)
    assert not store.objects("organized_source", MIDDLE)


def test_mixed_debug_batch_skips_private_repair_and_only_sends_authorized_sources(series, monkeypatch):
    store, _, calls, _, organize = series
    store.debug_id = "debug:today"

    async def reject(*args, **kwargs):
        pytest.fail("不应补读私有或已撤回的资料")

    monkeypatch.setattr("tools.web_tools.web_extract_tool", reject)
    for key, fields in (
        ("private", {"visibility": "private", "truncated": True}),
        ("withdrawn", {"revoked": True}),
        ("old-debug", {"debug_id": "debug:yesterday"}),
        ("current", {}),
    ):
        store.put(
            "source",
            {
                "day": MIDDLE,
                "scope_topic": store.policy()[1]["topic"],
                "text": "条款" + key,
                "url": "https://docs.invalid/" + key,
                **fields,
            },
            key,
        )
    result = organize(MIDDLE)
    assert result["added"] == 1 and result["pending"] == 0
    assert [r["expected_source_ids"] for r in calls] == [["current"]]
    assert [row["source_id"] for row in store.objects("organized_source", MIDDLE)] == ["current"]
    assert not store.objects("source_revision", MIDDLE)


@pytest.mark.parametrize("target", ["first", "second"])
def test_repair_rechecks_access_before_each_document_and_its_images(series, monkeypatch, target):
    store, _, _, _, organize = series
    for key in ("first", "second"):
        store.put(
            "source",
            {
                "day": MIDDLE,
                "scope_topic": store.policy()[1]["topic"],
                "state": "read",
                "text": "未完整读取" + key,
                "url": "https://docs.invalid/" + key,
                "truncated": True,
            },
            key,
        )
    reads, images = [], []

    async def read(urls, **kwargs):
        reads.extend(urls)
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (target,))
        return json.dumps(
            {"results": [{"content": "更新后的完整内容" + urls[0], "images": [{"url": "/banner.png"}]}]}
        )

    def capture(store, urls, url, **kwargs):
        images.append(url)
        return []

    monkeypatch.setattr("tools.web_tools.web_extract_tool", read)
    monkeypatch.setattr("plugins.operations.source_media.capture", capture)
    organize(MIDDLE)
    hidden = "https://docs.invalid/" + target
    assert hidden not in images
    kept = "first" if target == "second" else "second"
    assert reads == ["https://docs.invalid/first"] + (
        ["https://docs.invalid/second"] if target == "first" else []
    )
    assert [r["source_id"] for r in store.objects("organized_source", MIDDLE)] == [kept]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM collection_read_claims").fetchone()
