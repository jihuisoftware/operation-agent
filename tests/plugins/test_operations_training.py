"""The training room never publishes or mutates its source manuscript."""
import uuid

import pytest

from plugins.operations import model, writing_preferences
from plugins.operations.store import Store
from plugins.operations.training import book, service
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.operations_support import approved_image


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    calls = []

    def generate(_store, policy, day, instruction, data, **kw):
        assert kw["manual"] and kw["evidence_only"]
        calls.append(data)
        return {"summary": "直接说第一件事", "signals": ["直入主题"],
                "versions": [{"title": f"新题{len(calls)}", "body": f"第{len(calls)}篇的细节。"}
                             for _ in range(data["生成篇数"])]}

    monkeypatch.setattr(model, "generate", generate)
    return store, calls


def request(store, action, **kwargs):
    now = book.catalog(store, "xiaohongshu")
    return {"action": action, "platform": now["platform"], "scope": now["scope"],
            "stamp": now["stamp"], "request_id": uuid.uuid4().hex, **kwargs}


def act(store, action, **kwargs):
    return service.mutate(store, request(store, action, **kwargs))


def test_training_loop_and_handoff(room):
    store, calls = room
    source = store.put("source", {"text": "可以核实的资料", "title": "文章依据"})
    asset = approved_image(store)
    original = store.put("content", {"title": "旧标题", "body": "原文。", "asset_ids": [asset], "source_ids": [source]})
    work = book.catalog(store, "xiaohongshu")["works"][0]
    first = act(store, "import", article=original, content_revision=work["revision"])["selected"]
    command = request(store, "rewrite", version_id=first, score=2, tags=["slow"], note="不超过100字",
                      edited={"title": "新标题", "body": "修改后。"},
                      annotations=[{"field": "body", "start": 0, "end": 2, "quote": "原文", "note": "改掉套话"}])
    result = service.mutate(store, command)
    assert result["selected"] == service.mutate(store, command)["selected"]
    assert len(calls) == 1 and calls[0]["人工改文"]["正文"] == "修改后。"
    versions = result["sessions"][0]["versions"]
    assert len(versions) == 3 and versions[0]["review"]["learned"]
    assert versions[-1]["tests"] and result["rules"][0]["state"] == "候选"
    assert len(store.objects("content")) == 1 and not store.objects("writing_draft")
    saved = act(store, "submit", version_id=result["selected"], cover=asset, confirmed=True)
    act(store, "submit", version_id=result["selected"], cover=asset, confirmed=True)
    assert saved["sessions"][0]["versions"][-1]["handoff"]
    assert len(store.objects("content")) == 2
    created = next(c for c in store.objects("content") if c["id"] != original)
    assert created["require_operator_release"] and created["state"] == "pending_review"
    assert not store.objects("writing_draft") and not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()


def test_three_independent_samples_and_reversal(room):
    store, calls = room
    keys = []
    for title in ("书桌", "书架", "书包"):
        key = act(store, "generate", seed=title)["selected"]
        keys.append(key)
        act(store, "learn", version_id=key, score=4, note="起笔简洁")
    snapshot = lambda: writing_preferences.snapshot(store, store.policy()[1])
    assert snapshot()["training_rules"][0]["状态"] == "稳定"
    assert not writing_preferences.snapshot(store, store.policy()[1], "zhihu").get("training_rules")
    act(store, "generate", mode="独立考试")
    assert calls[-1]["训练记忆"] and "原文" not in calls[-1] and "article_scores" not in calls[-1]
    act(store, "withdraw", version_id=keys[0])
    assert not snapshot().get("training_rules")
    assert not store.objects("content") and not store.objects("writing_draft")


def test_failure_retains_correction_and_stale_requests_cannot_overwrite(room, monkeypatch):
    store, _ = room
    key = act(store, "paste", title="我的标题", body="一段原文", scene="日常记录")["selected"]
    stale = request(store, "edit", version_id=key, title="新", body="旧")
    monkeypatch.setattr(model, "generate", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("超时")))
    result = act(store, "rewrite", version_id=key, score=3, note="删掉铺垫")
    assert "批改已保留" in result["notice"]
    row = book.locate(book.catalog(Store(), "xiaohongshu"), key)[1]
    assert row["review"]["note"] == "删掉铺垫" and not row["review"]["learned"]
    with pytest.raises(DraftConflict):
        service.mutate(store, stale)
    with pytest.raises(ValueError):
        act(store, "submit", version_id=key, confirmed=True)



def test_private_http_and_multiple_versions(room):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    store, calls = room
    path = "/api/plugins/operations/writing-training"
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code == 401
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        data = client.get(path, params=scope).json()
        body = dict(action="generate", request_id=uuid.uuid4().hex, mode="专项训练", focus="开头", count=3,
                    scope=data["scope"], platform=data["platform"], stamp=data["stamp"])
        saved = client.post(path, params=scope, json=body)
        assert saved.status_code == 200, saved.text
        versions = saved.json()["sessions"][0]["versions"]
        assert len(versions) == 3
        assert client.post(path, params=scope, json=body).status_code == 200
        assert client.post(path, params=scope, json={**body, "count": 1}).status_code == 409
        assert len(calls) == 1
    assert not store.objects("writing_draft")


def test_hundred_practice_pieces_never_enter_production(room):
    from plugins.operations.daily_tasks import manuscripts
    from plugins.operations.policy import local_day
    store, _ = room
    day = local_day(store.policy()[1])
    for n in range(34):
        act(store, "generate", count=3, seed=f"自由训练 {n}")
    assert book.catalog(store, "xiaohongshu")["stats"]["versions"] == 102
    assert not store.objects("writing_draft") and not store.objects("content")
    assert not manuscripts(store, day)[0]


def test_no_false_memory_for_one_piece_or_stars_alone_and_reversible_decision(room):
    store, _ = room
    key = act(store, "generate", seed="阳台")["selected"]
    assert act(store, "learn", version_id=key, score=1)["rules"] == []
    for _ in range(3):
        value = act(store, "rewrite", version_id=key, score=3, note="开头直接一点")
        key = value["selected"]
    rule, = value["rules"]
    assert rule["count"] == 1 and rule["state"] == "候选"
    act(store, "rule", decision="on", rule=rule["id"])
    assert writing_preferences.snapshot(store, store.policy()[1])["training_rules"]
    act(store, "rule", decision="undo")
    assert not writing_preferences.snapshot(store, store.policy()[1]).get("training_rules")
    assert not act(store, "delete", version_id=key, confirm=True)["rules"]


def test_removed_material_blocks_the_model_and_submission(room):
    store, calls = room
    key = store.put("source", {"title": "资料", "text": "保留文本"})
    page = act(store, "generate", sources=[key])
    with store.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (key,))
    with pytest.raises(ValueError):
        act(store, "rewrite", version_id=page["selected"], score=3)
    with pytest.raises(ValueError):
        act(store, "submit", version_id=page["selected"], confirmed=True)
    assert len(calls) == 1 and not store.objects("content")


def test_backup_migrates_rules_disabled_without_workbook(tmp_path, room):
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces
    from zipfile import ZipFile

    store, _ = room
    act(store, "paste", title="仅在源电脑", body="不带走的训练内容", scene="日常记录")
    act(store, "rule", decision="add", text="结尾用具体动作收住")
    archive = tmp_path / "training.zip"
    portable.export_business(store.workspace, store.scope["business_id"], archive)
    with ZipFile(archive) as bundle:
        exported = portable.inspect(bundle)
        assert "不带走的训练内容" not in str(exported["topics"])
    restored = Workspaces(tmp_path / "restored")
    portable.restore(restored, archive)
    recovered = restored.store(store.scope["business_id"], store.scope["id"])
    catalog = book.catalog(recovered, "xiaohongshu")
    assert catalog["sessions"] == []
    rule, = catalog["rules"]
    assert rule["text"] == "结尾用具体动作收住" and rule["state"] == "已停用"
    assert not writing_preferences.snapshot(recovered, recovered.policy()[1]).get("training_rules")


def test_changing_binding_while_learning_never_attaches_result_to_new_account(room, monkeypatch):
    store, _ = room
    item = act(store, "generate", seed="锻炼")["selected"]

    def switched(*args, **kwargs):
        with store.connection() as db:
            db.execute("UPDATE directory.accounts SET identity='different' WHERE id=?", (store.scope["account"],))
        return {"summary": "不要使用套话", "signals": ["口语"]}

    monkeypatch.setattr(model, "generate", switched)
    with pytest.raises(DraftConflict):
        act(store, "learn", version_id=item, note="自然一点", score=4)
    assert not book.catalog(store, "xiaohongshu")["sessions"]
    assert not store.objects("content")


def test_partial_learning_and_rewrite_retry(room, monkeypatch):
    store, _ = room
    key = act(store, "generate", seed="旅行")["selected"]
    attempts = iter([{"summary": "适当分段", "signals": ["分点"]},
                     {"versions": [{"title": "一次旅行", "body": "正文"}]}])
    monkeypatch.setattr(model, "generate", lambda *args, **kwargs: next(attempts))
    updated = act(store, "rewrite", version_id=key, note="写清步骤", score=3)
    assert "批改已学习" in updated["notice"]
    retry = act(store, "retry", version_id=key)
    assert retry["rules"][0]["count"] == 1
    assert len(retry["sessions"][0]["versions"]) == 2


def test_reference_and_training_rules_reach_only_intended_scene(room):
    store, _ = room
    active = act(store, "paste", scene="日常记录", title="小事", body="窗外的花开了。")
    key = active["selected"]
    act(store, "reference", version_id=key)
    act(store, "rule", decision="add", scene="日常记录", text="先交代一个小变化")
    skill = writing_preferences.snapshot(store, store.policy()[1], text="今天的日常")
    assert skill["examples"][0]["body"] == "窗外的花开了。"
    assert skill["training_rules"][0]["写法"] == "先交代一个小变化"
    assert "training_rules" not in writing_preferences.snapshot(store, store.policy()[1], text="知识科普")
    act(store, "reference", version_id=key)
    assert not writing_preferences.snapshot(store, store.policy()[1]).get("examples")


def test_user_instruction_is_immediate_traceable_and_withdrawable(room):
    store, _ = room
    key = act(store, "paste", scene="日常记录", title="小事", body="细节")["selected"]
    body = dict(version_id=key, note="不使用家人们开头", score=3, explicit=True)
    with pytest.raises(ValueError, match="长期要求"):
        act(store, "learn", **body, range="本篇")
    learned = act(store, "learn", **body)
    explicit = next(rule for rule in learned["rules"] if rule["state"] == "明确要求")
    assert explicit["sources"] == [key]
    assert writing_preferences.snapshot(store, store.policy()[1])["training_rules"][0]["写法"] == body["note"]
    act(store, "withdraw", version_id=key)
    assert not writing_preferences.snapshot(store, store.policy()[1]).get("training_rules")
