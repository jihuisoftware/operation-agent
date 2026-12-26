"""A library selection is a preview of specific editions, not a reusable permission."""
import uuid

import pytest
from starlette.testclient import TestClient

from plugins.operations import article_sources, source_library
from plugins.operations.training import book, service
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_training as training
from tests.plugins.operations_support import approved_image

room = training.room
API = "/api/plugins/operations"
SITE = "xiaohongshu"


def material(store, key="old", **extra):
    data = {"title":"过往记录", "url":"https://library.example/post/" + key,
            "text":"三月周末开放，其他日期请另行核对。" * 115, "day":"2026-03-15",
            "state":"read","scope_topic":store.policy()[1]["topic"]}
    return store.put("source", {**data, **extra}, key)


def prepare(store, ids):
    page = source_library.catalog(store, training=True)
    return [{"id":key,"ticket":page["training"]["tickets"][key]} for key in ids]


def submit_body(catalog, selection):
    return {"action":"generate","platform":SITE,"mode":"自由试写","seed":"春日到店指南",
            "scope":catalog["scope"],"stamp":catalog["stamp"],"request_id":uuid.uuid4().hex,
            "sources":[s["id"] for s in selection], "source_editions":{s["id"]:s["signature"] for s in selection}}


def test_cross_page_pick_from_approved_article_to_independent_review(room):
    from hermes_cli import web_server
    store, calls = room
    version, policy = store.policy()
    policy.update(topic="咖啡", goal="到店咨询", enabled=True)
    policy["modules"].update(research=True)
    store.configure(policy, version)
    scope = {"business_id":store.scope["business_id"],"topic_id":store.scope["id"]}
    old = material(store)
    for i in range(103):
        material(store, str(i), title=f"补充{i}", text="未勾选的文章")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = article_sources.save(store, db, "https://other.example/post/weekend", {
            "path":"/post/weekend", "title":"本周公告","text":"今年周末到店请先预约，营业安排仍以每日公告为准。"}, 3)
    assert old not in {s["id"] for s in book.catalog(store, SITE)["sources"]}
    with TestClient(web_server.app) as client:
        path = API + "/writing-training/selection"
        assert client.post(path, params=scope, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def pick(key, page):
            resp = client.get(API + "/sources", params={**scope,"training":True,"page":page}).json()
            return {"id":key,"ticket":resp["training"]["tickets"][key]}

        selected = [pick(old, 5), pick(current, 1)]
        response = client.post(path, params=scope, json={"platform":SITE,"selection":selected})
        assert response.status_code == 200, response.text
        catalog = response.json()
        sources = catalog["selection"]
        assert [s["id"] for s in sources] == [old, current]
        assert sources[0]["day"] == "2026-03-15" and sources[0]["shortened"]
        assert len(sources[0]["excerpt"]) == 1600 and not sources[1]["shortened"]
        assert {old,current} <= {s["id"] for s in catalog["sources"]}
        assert not calls and not store.objects("writing_training") and not store.objects("source_pin")
        command = submit_body(catalog, sources)
        result = client.post(API + "/writing-training", params=scope, json=command)
        assert result.status_code == 200, result.text
    generated = result.json()
    assert service.mutate(store, command)["selected"] == generated["selected"]
    assert len(calls) == 1
    assert [s["正文节选"] for s in calls[0]["资料"]] == [s["excerpt"] for s in sources]
    assert calls[0]["资料"][0]["采集日"] == "2026-03-15"
    assert all(p["ticket"] not in str(calls) for p in selected)
    assert "未勾选的文章" not in str(calls)
    assert not store.objects("content") and not store.objects("source_pin")
    assert generated["sessions"][0]["links"] == command["source_editions"]
    training.act(store, "submit", version_id=generated["selected"], cover=approved_image(store), confirmed=True)
    manuscript, = store.objects("content")
    assert set(manuscript["source_ids"]) == {old, current}
    assert set(manuscript["organization_ids"]) == set(command["source_editions"].values())
    assert manuscript["state"] == "pending_review" and manuscript["require_operator_release"]
    assert not store.objects("content_release")


@pytest.mark.parametrize("changes", [{"visibility":"private"}, {"revoked":True}, {"debug_id":"lab"},
                                      {"truncated":True}, {"scope_topic":"其他主题"}, {"text":""}])
def test_unusable_sources_cannot_be_picked(room, changes):
    store, _ = room
    key = material(store, **changes)
    assert key not in source_library.catalog(store, training=True)["training"]["tickets"]


def test_same_id_different_topic_and_mixed_revisions_are_rejected_before_issuing_a_model_request(room):
    store, calls = room
    other = store.workspace.create("别的主题", business=store.scope["business_id"])
    peer = store.workspace.store(other["business_id"], other["topic_id"])
    key = material(store)
    material(peer)
    picked = prepare(store, [key])
    with pytest.raises(DraftConflict):
        book.catalog(peer, SITE, selection=picked)
    page = book.catalog(store, SITE, selection=picked)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text','同一标识下的另一份正文') WHERE id=?", (key,))
    with pytest.raises(DraftConflict):
        book.catalog(store, SITE, selection=picked)
    command = submit_body(page, page["selection"])
    with pytest.raises(DraftConflict):
        service.mutate(store, command)
    assert not calls and not store.objects("writing_training")
    fresh = book.catalog(store, SITE, selection=prepare(store,[key]))
    assert fresh["selection"][0]["excerpt"] == "同一标识下的另一份正文"


def test_no_partial_selections_or_client_provided_text(room):
    store, calls = room
    picked = prepare(store, [material(store)])
    for wrong in ([], picked * 2, picked * 11, [*picked, {"id":"missing","ticket":"x"}],
                  [{**picked[0], "excerpt":"自填正文"}], [None], "invalid"):
        with pytest.raises(ValueError):
            book.catalog(store, SITE, selection=wrong)
    assert not calls


def test_changed_source_during_generation_never_enters_the_workbook(room, monkeypatch):
    from plugins.operations.training import coach
    store, _ = room
    key = material(store)
    page = book.catalog(store, SITE, selection=prepare(store, [key]))

    def remove(*args):
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (key,))
        return {"versions":[{"title":"不再可用","body":"不能写入训练室"}]}

    monkeypatch.setattr(coach, "run", remove)
    with pytest.raises(ValueError):
        service.mutate(store, submit_body(page, page["selection"]))
    assert not book.catalog(store, SITE)["sessions"]
    assert not store.objects("content")


def test_reopen_training_evidence_outside_the_recent_window_and_never_substitute_an_updated_body(room):
    from hermes_cli import web_server
    store, calls = room
    key = material(store)
    initial = training.act(store, "generate", sources=[key])
    for i in range(101):
        material(store, "other-" + str(i), text="别的资料", title="其他公开来源")
    reopened = book.catalog(store, SITE)
    assert key not in {s["id"] for s in reopened["sources"]}
    body = {"platform":SITE, "scope":reopened["scope"], "stamp":reopened["stamp"],"version_id":initial["selected"]}
    path = API + "/writing-training/evidence"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        result = client.post(path, json=body)
        assert result.status_code == 200, result.text
        row, = result.json()["items"]
        assert row["id"] == key and row["title"] == "过往记录" and row["site"] == "library.example"
        assert row["excerpt"] == calls[0]["资料"][0]["正文节选"]
        assert client.post(path, json={**body,"sources":["other-1"]}).status_code == 400
        assert client.post(path, json={**body,"stamp":"old"}).status_code == 409
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.text','变化后的文字') WHERE id=?",(key,))
        missing = client.post(path, json=body)
        assert missing.status_code == 409
        assert "变化后的文字" not in missing.text
    assert len(calls) == 1 and not store.objects("content")
    with pytest.raises(ValueError):
        training.act(store, "submit", version_id=initial["selected"], cover=approved_image(store), confirmed=True)
