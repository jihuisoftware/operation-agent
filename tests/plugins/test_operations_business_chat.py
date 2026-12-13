"""Each profile resolves business conversations by business ID and session lineage."""

import pytest
from fastapi import HTTPException
from state.store import SessionDB
from plugins.operations import assistant_scope
from plugins.operations.workspaces import Workspaces
from plugins.operations.dashboard import assistant_api as api
from plugins.operations.dashboard.topic_chat_api import FirstMessage


def prepare(business, session):
    return api.prepare(
        FirstMessage(session_id=session, submission_id="request-" + session),
        "business",
        [business],
    )


def test_switch_keeps_transcript_but_refuses_new_old_business_submission(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    shop = directory.catalog()["current_business_id"]
    with SessionDB() as db:
        db.create_session("original", source="gui")
        prepare(shop, "original")
        db.append_message("original", "user", "选豆指南")
        db.end_session("original", "compression")
        db.create_session("next", source="gui", parent_session_id="original")
        db.append_message("next", "assistant", "准备好了")
        db.append_message("next", "tool", "内部记录")
        db.create_session("late", source="gui")
        db.create_session("second", source="gui")
    assert api.primary(shop)["session_id"] == "next"
    other = directory.create("新店")["business_id"]
    assert api.primary(shop)["read_only"]
    assert [r["content"] for r in api.business_history(shop, 0)["items"]] == [
        "选豆指南",
        "准备好了",
    ]
    assert api.business_history(other, 0)["items"] == []
    with pytest.raises(HTTPException) as exc:
        prepare(shop, "late")
    assert exc.value.status_code == 409
    prepare(other, "second")
    assert api.primary(other)["session_id"] == "second"
    assert directory.catalog()["current_business_id"] == other
    with directory.connection() as db:
        assert assistant_scope.business_chat(db, shop) == "next"


def test_business_identity_is_per_business_and_does_not_mutate_cached_context(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    catalog = directory.catalog()
    business = catalog["current_business_id"]
    data = dict(
        business=business,
        epoch=catalog["run_epoch"],
        name="小夏",
        avatar="☕",
        style="轻松自然",
        revision=0,
    )
    api.save_assistant(data)
    with SessionDB() as db:
        db.create_session("shop", source="gui")
        db.create_session("duplicate", source="gui")
    initial = prepare(business, "shop")
    assert "小夏" in initial["context"]
    api.save_assistant({**data, "revision": 1, "name": "晓晓"})
    assert prepare(business, "shop") == initial
    assert api.primary(business)["assistant"]["name"] == "晓晓"
    with pytest.raises(HTTPException):
        prepare(business, "duplicate")
    with pytest.raises(HTTPException):
        api.save_assistant(data)
    other = directory.create("其他业务")["business_id"]
    assert not api.primary(other)["assistant"].get("name")
    assert api.primary(other)["session_id"] is None


def test_rename_and_resume_reuse_session_even_after_changing_topics(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    shop = directory.catalog()["current_business_id"]
    with SessionDB() as db:
        db.create_session("main", source="gui")
        prepare(shop, "main")
        db.append_message("main", "user", "今年计划")
    directory.create("咖啡豆", business=shop)
    directory.rename("businesses", shop, "街角咖啡")
    assert api.primary(shop)["name"] == "街角咖啡"
    assert api.primary(shop)["session_id"] == "main"
    directory.create("另一业务")
    assert api.cards("main")["plan"] is None
    directory.update_state(
        "businesses", shop, "resume", expected_epoch=directory.catalog()["run_epoch"]
    )
    assert api.primary(shop)["session_id"] == "main"
    assert api.cards("main")["identity"]["name"] == "街角咖啡"


def test_business_api_uses_the_requested_profile_and_returns_only_public_messages(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    work = tmp_path / "profiles" / "work"
    work.mkdir(parents=True)
    (tmp_path / "config.yaml").write_text("{}")
    (work / "config.yaml").write_text("{}")
    directory = Workspaces()
    shop = directory.catalog()["current_business_id"]
    with SessionDB() as db:
        db.create_session("main", source="desktop")
        prepare(shop, "main")
        db.append_message("main", "system", "不可展示")
        db.append_message("main", "assistant", "已做好计划")
    directory.create("第二个业务")
    base = "/api/plugins/operations/assistant"
    with TestClient(web_server.app) as client:
        path = base + "/business-history"
        assert client.get(path, params={"business": shop}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        result = client.get(path, params={"business": shop})
        assert result.status_code == 200, result.text
        assert result.json()["items"] == [
            {"role": "assistant", "content": "已做好计划"}
        ]
        assert (
            client.get(path, params={"business": shop, "profile": "work"}).status_code
            == 404
        )
        assert (
            client.get(base + "/business-chat", params={"business": shop}).json()[
                "session_id"
            ]
            is None
        )
        assert (
            client.put(
                base + "/business-profile",
                json=dict(
                    business=shop,
                    revision=0,
                    epoch=directory.catalog()["run_epoch"],
                    name="新名字",
                ),
            ).status_code
            == 409
        )
