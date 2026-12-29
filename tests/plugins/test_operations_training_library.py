"""Uploaded style examples never become source evidence or publishable work."""
import pytest

from plugins.operations import writing_preferences
from plugins.operations.store import Store
from plugins.operations.training import book, service
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_training as training
from tests.plugins.test_operations_training import act, request

room = training.room


def example(text="从窗边的一株薄荷说起。", scene="日常记录"):
    return {"title": "阳台日记", "body": text, "scene": scene}


def test_library_import_persists_without_creating_drafts_and_replays_once(room):
    store, calls = room
    command = request(store, "library_add", entries=[example(), example("从窗边的 一株薄荷说起。")])
    result = service.mutate(store, command)
    assert "重复" in result["notice"]
    row, = result["library"]
    assert row["kind"] == "file" and row["enabled"] and "body" not in row
    assert service.mutate(store, command)["library"] == [row]
    assert book.catalog(Store(), "xiaohongshu")["library"] == [row]
    assert not book.catalog(store, "zhihu")["library"]
    assert not calls and not result["sessions"] and result["stats"]["versions"] == 0
    for kind in ("source", "content", "writing_draft", "content_release"):
        assert not store.objects(kind)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()


def test_scoped_library_selection_removal_and_exam(room):
    store, calls = room
    items = [example("开头特别的日常" + "文" * 450), example("完整讲解", "知识科普"), example("测评", "产品介绍")]
    result = act(store, "library_add", entries=items)
    target = next(r for r in result["library"] if r["scene"] == "日常记录")
    from plugins.operations.training.library import detail
    body = {**request(store, "library_read"), "example_id": target["id"]}
    assert detail(store, body)["body"] == items[0]["body"]
    skill = writing_preferences.snapshot(store, store.policy()[1], text="今天的日常")
    assert len(skill["examples"]) == 2 and skill["examples"][0]["body"] == items[0]["body"][:220]
    act(store, "generate", seed="日常", scene="日常记录")
    assert calls[-1]["writing_skill"]["examples"][0]["body"] == items[0]["body"][:220]
    assert not calls[-1]["资料"]
    act(store, "generate", mode="独立考试")
    assert "examples" not in calls[-1]["writing_skill"]
    act(store, "library_toggle", example_id=target["id"])
    assert "开头特别的日常" not in str(writing_preferences.snapshot(store, store.policy()[1]))
    with pytest.raises(DraftConflict):
        detail(store, body)
    imported = act(store, "library_train", example_id=target["id"])
    version = book.locate(imported, imported["selected"])[1]
    assert version["body"] == items[0]["body"]
    act(store, "library_remove", example_id=target["id"])
    assert len(book.catalog(store, "xiaohongshu")["library"]) == 2
    assert not store.objects("content") and not store.objects("writing_draft")


def test_library_checks_invalid_batch_and_account_change(room):
    store, _ = room
    for bad in [example("  "), example("文"*10001), example(scene="错误"), {"body": "正文"}]:
        with pytest.raises((ValueError, KeyError)):
            act(store, "library_add", entries=[example(), bad])
        assert not store.objects("training_example")
    result = act(store, "library_add", entries=[example()], enabled=False)
    assert not writing_preferences.snapshot(store, store.policy()[1]).get("examples")
    key = result["library"][0]["id"]
    stale = request(store, "library_remove", example_id=key)
    with store.connection() as db:
        db.execute("UPDATE directory.accounts SET identity='switched' WHERE id=?", (store.scope["account"],))
    with pytest.raises(DraftConflict):
        service.mutate(store, stale)
    assert not book.catalog(store, "xiaohongshu")["library"]
    with pytest.raises(DraftConflict):
        act(store, "library_toggle", example_id=key)



def test_existing_reference_is_linked_not_copied_and_can_be_unmarked(room):
    store, _ = room
    key = store.put("content", {"title": "作品范文", "body": "正式文章"})
    prefs = writing_preferences.catalog(store, "xiaohongshu")
    item = prefs["articles"][0]
    writing_preferences.update(store, {**prefs, "action": "feedback", "article": key,
                                       "text_key": item["text_key"], "rating": "reference"})
    row, = book.catalog(store, "xiaohongshu")["library"]
    assert row["kind"] == "work"
    assert not store.objects("training_example")
    result = act(store, "library_remove_work", example_id=key, revision=row["revision"])
    assert not result["library"] and store.objects("content")[0]["body"] == "正式文章"
    assert not writing_preferences.catalog(store, "xiaohongshu")["feedback"]


def test_example_detail_is_scoped_and_never_returns_the_filename(room):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    store, calls = room
    path = "/api/plugins/operations/writing-training"
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    with TestClient(web_server.app) as client:
        assert client.post(path+"/example", params=scope, json={}).status_code == 401
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        save = request(store, "library_add", entries=[dict(example(), filename="private-path")])
        result = client.post(path, params=scope, json=save)
        assert result.status_code == 200, result.text
        row, = result.json()["library"]
        lookup = dict(platform="xiaohongshu", scope=save["scope"], stamp=result.json()["stamp"], example_id=row["id"])
        read = client.post(path+"/example", params=scope, json=lookup)
        assert read.json() == dict(example(), enabled=True)
        assert "private-path" not in result.text and not calls
        assert client.post(path+"/example", params=scope, json={**lookup, "scope": "other"}).status_code == 409
