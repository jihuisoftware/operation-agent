"""The operator may teach a list without giving the site or a model any write permission."""
import hashlib
import json

import pytest

from plugins.operations import login_status, manual_platforms, messages, readiness, site_notifications
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins.test_operations_web_draft_lessons import held_lesson

RULE = dict(path_digest="a"*64, list="ol", marker="comment", body="p")
OTHER = dict(RULE, marker="id", body="marked")
ROWS = [["comment-7", "下期能讲讲采茶吗？"], ["comment-8", "期待后续 🍃"]]


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    with held_lesson(tmp_path, monkeypatch, "notification-lesson", RULE, dm=True) as ctx:
        yield ctx


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def teach(call):
    state = call("adopt", prior=call())
    call("verify", prior=state, code=400)
    for sample in (2, 3):
        state = call("verify", sample, prior=call(sample=sample))
    assert state["state"]["passes"] == 2
    return state


def preview(call, rows=ROWS):
    start = call("prepare", prior=call())
    return call("seal", prior=start, fingerprint=fingerprint(rows))


def test_only_reviewed_comments_reach_manual_inbox_once(lesson):
    store, call, login, _ = lesson
    site = login["platform"]
    save_pull_platforms({"platforms": [site]})
    call("prepare", prior=call(), code=400)
    teach(call)
    view = preview(call)
    assert "permit" not in view
    assert messages.listing(store, account_view=True)["total"] == 0
    call("receive", prior=call(), rows=ROWS, code=400)
    call("receive", prior=view, rows=ROWS[::-1], code=400)
    assert call("receive", prior=view, rows=ROWS) == {"added": 2, "skipped": 0}
    call("receive", prior=view, rows=ROWS, code=400)
    amended = [[ROWS[0][0], "替换旧内容"], ["comment-9", "有推荐的书吗"]]
    assert call("receive", prior=preview(call, amended), rows=amended) == {"added": 1, "skipped": 1}
    items = messages.listing(store, account_view=True, platform=site, kind="reply")["items"]
    assert sorted(x["text"] for x in items) == sorted([r[1] for r in ROWS] + [amended[1][1]])
    assert all(x["state"] == "manual" and x["flow_state"] is None and x["platform_name"] == "演示站" for x in items)
    with store.connection() as db:
        data, = db.execute("SELECT data FROM directory.web_notification_lessons").fetchone()
        assert not any(k in data for k in (ROWS[0][0], ROWS[0][1], login["account_id"]))
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        with pytest.raises(ValueError, match="接管"):
            site_notifications.verify(store, db, site, store.policy()[0], login["account_id"])


def test_learning_and_read_authority_are_independent(lesson):
    store, call, login, _ = lesson
    teach(call)
    call("prepare", prior=call(), code=400)
    save_pull_platforms({"platforms": [login["platform"]]})
    view = preview(call)
    save_pull_platforms({"platforms": []})
    save_pull_platforms({"platforms": [login["platform"]]})
    call("receive", prior=view, rows=ROWS, code=400)
    view = preview(call)
    login_status.observe(store, dict(login, state="unknown", account_id=""))
    call(code=400)
    login_status.observe(store, login)
    call("receive", prior=view, rows=ROWS, code=400)
    view = preview(call)
    readiness.takeover(store, "desk", False)
    call("receive", prior=view, rows=ROWS, code=400)
    assert messages.listing(store, account_view=True)["total"] == 0


def test_explicit_freeze_restore_and_remove_do_not_revive_old_proofs(lesson):
    store, call, login, owner = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call)
    view = preview(call)
    check = call(sample=4, rule=OTHER)
    call("prepare", 4, OTHER, check, code=400)
    frozen = call("verify", 4, OTHER, check)
    assert frozen["state"]["blocked"]
    call("prepare", prior=call(), code=400)
    changed = call("adopt", 4, OTHER, frozen)
    assert changed["state"]["previous"] == RULE
    restored = call("restore", 4, OTHER, changed)
    assert restored["state"]["rule"] == RULE and restored["state"]["passes"] == 0
    call("receive", prior=view, rows=ROWS, code=400)
    assert call("forget", 4, OTHER, restored)["state"] is None
    manual_platforms.change(store.workspace, dict(owner, action="remove_platform", id=login["platform"]))
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM web_notification_lessons").fetchone()


def test_strict_shape_and_review_even_with_a_valid_worker(lesson):
    store, call, login, _ = lesson
    call(rule={**RULE, "selector": ".dm"}, code=400)
    call(rule={**RULE, "list": "nav"}, code=400)
    call(sample="text", code=400)
    call(principal="a"*64, code=400)
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call)
    for rows in ([["a", "私信"]], [["a", "验证码 123456"]], ROWS * 2, [], [["url?key", "正文"]]):
        call("receive", prior=preview(call, rows), rows=rows, code=400)
    call("seal", prior=call(), fingerprint=fingerprint(ROWS), code=400)
    call("send", prior=call(), code=400)
    assert messages.listing(store, account_view=True)["total"] == 0


def test_reselecting_the_original_topic_cannot_import_an_old_preview(lesson):
    from plugins.operations.dashboard.workspace_api import selection

    store, call, login, owner = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call)
    view = preview(call)
    business = owner["business_id"]
    other = store.workspace.create("第二主题", business=business)
    selection(other)
    call(code=400)
    selection({"business_id": business, "topic_id": store.scope["id"]})
    call("receive", prior=view, rows=ROWS, code=400)
    assert messages.listing(store, account_view=True)["total"] == 0
    assert call("receive", prior=preview(call), rows=ROWS)["added"] == 2
    sibling = store.workspace.store(business, other["topic_id"])
    assert messages.listing(sibling)["total"] == 0
    assert all(row["read_only"] for row in messages.listing(sibling, account_view=True)["items"])


@pytest.mark.parametrize("change", [{"receive": {"reply": False, "dm": True}}, {"paused": True}])
def test_read_checks_the_live_plan_in_addition_to_lessons_and_selection(lesson, change):
    store, call, login, _ = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call)
    view = preview(call)
    version, policy = store.policy()
    version = store.configure({**policy, **change}, version)
    call("receive", prior=view, rows=ROWS, code=400)
    new = call(version=version)
    call("prepare", prior=new, version=version, code=400)
    assert messages.listing(store, account_view=True)["total"] == 0


def test_business_transfer_contains_no_inbox_login_or_learning_authority(lesson, tmp_path):
    from zipfile import ZipFile
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces

    store, call, login, owner = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call)
    view = preview(call)
    assert call("receive", prior=view, rows=ROWS)["added"] == 2
    path = tmp_path / "isolated.zip"
    portable.export_business(store.workspace, owner["business_id"], path)
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for value in (view["review"], login["account_id"], ROWS[0][1], RULE["path_digest"]):
            assert value not in json.dumps(manifest, ensure_ascii=False)
    directory = Workspaces(tmp_path / "restored")
    portable.restore(directory, path)
    other = directory.store(owner["business_id"], store.scope["id"])
    with other.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_notification_lessons").fetchone()
    assert messages.listing(other, account_view=True)["total"] == 0


def test_local_processing_is_revision_checked_and_never_becomes_a_reply(lesson):
    from fastapi import HTTPException
    from plugins.operations.dashboard import message_api

    store, call, login, _ = lesson
    site = login["platform"]
    save_pull_platforms({"platforms": [site]})
    teach(call)
    call("receive", prior=preview(call), rows=ROWS)
    page = message_api.listing(source="reply", platform=site, state="manual")
    current = page["items"][0]
    ident, revision = current["id"], current["revision"]
    with pytest.raises(HTTPException) as blocked:
        message_api.update(ident, {"operation": "generate", "revision": revision})
    assert blocked.value.status_code == 400
    assert message_api.update(ident, {"operation": "take", "revision": revision})["ok"]
    working, = message_api.listing(source="reply", platform=site, state="working")["items"]
    with pytest.raises(HTTPException) as stale:
        message_api.update(ident, {"operation": "handle", "revision": revision})
    assert stale.value.status_code == 409
    for _ in range(2):
        assert message_api.update(ident, {"operation": "handle", "revision": working["revision"]})["ok"]
    assert call("receive", prior=preview(call), rows=ROWS)["added"] == 0
    done, = message_api.listing(source="reply", platform=site, state="handled")["items"]
    detail = message_api.detail(ident)
    assert done["id"] == ident and not detail["reply"] and not detail["action_id"]
    assert [h["event"] for h in detail["history"]] == ["take", "handle"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
