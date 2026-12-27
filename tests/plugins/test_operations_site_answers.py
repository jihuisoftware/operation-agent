"""Reviewed answers on a manual site can be reused, never sent or adopted implicitly."""

from datetime import date, timedelta
import json
from zipfile import ZipFile

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, manual_platforms, messages, portable
from plugins.operations.policy import local_day
from tests.plugins import test_operations_web_notification_lessons as intake
from tests.plugins.test_operations_site_reply import decision

lesson = intake.lesson
QUESTION = "春茶什么时候开始采摘？"
ANSWER = "本次采摘安排在四月，请以当日公告为准。"
EDITED = "春茶采摘会在四月开始。"


@pytest.fixture
def comments(lesson):
    from hermes_cli import web_server

    store, call, login, _ = lesson
    site = login["platform"]
    intake.save_pull_platforms({"platforms": [site]})
    intake.teach(call)
    rows = [[str(i), QUESTION] for i in range(4)] + [["other", QUESTION + "！"]]
    assert call("receive", prior=intake.preview(call, rows), rows=rows)["added"] == 5
    items = messages.listing(store, account_view=True, platform=site, kind="reply")["items"]
    keys = [r["id"] for r in items if r["text"] == QUESTION]
    keys.append(next(r["id"] for r in items if r["text"] != QUESTION))
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    with TestClient(web_server.app) as client:
        base = "/api/plugins/operations/messages/"
        assert client.get(base + "site-answers", params={**scope, "platform": site}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def api(index, body=None, status=200, **params):
            where = keys[index] if type(index) is int else index
            if where == "site-answers" and body is None:
                params.setdefault("platform", site)
            result = client.request(
                "GET" if body is None else "POST", base + where, params={**scope, **params}, json=body
            )
            assert result.status_code == status, result.text
            return result.json()

        yield api, store, login


def write(api, index, text=ANSWER):
    api(index, decision(api(index), "site_author", text=text, confirmed=True))
    row = api(index)
    assert row["site_reply"]["state"] == "reviewed" and not row["reply"]
    return row


def remember(row, until=""):
    return decision(
        row,
        "site_remember",
        answer_review=row["site_reply"]["answer"]["review"],
        valid_until=until,
        confirmed=True,
    )


def reuse(row, text=ANSWER):
    return decision(
        row, "site_reuse", answer_review=row["site_reply"]["answer"]["review"], text=text, confirmed=True
    )


def withdraw(item, site):
    return dict(platform=site, revision=item["revision"], withdraw=item["withdraw"], confirmed=True)


def closed(store):
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()
        assert not db.execute(
            "SELECT 1 FROM events WHERE kind IN ('model_call','agent_turn','image_call')"
        ).fetchone()
        assert not db.execute("SELECT 1 FROM directory.resources WHERE kind='experience'").fetchone()


def test_save_is_a_separate_decision_and_reuse_counts_only_confirmed_comments(comments, tmp_path):
    api, store, login = comments
    initial = write(api, 0)
    assert not api("site-answers")["items"]
    assert "text" not in api(1)["site_reply"]["answer"]
    api(0, {**remember(initial), "confirmed": False}, 400)
    api(0, {**remember(initial), "text": "客户端替换的示例"}, 400)
    api(0, remember(initial))
    api(0, remember(api(0)))
    (template,) = api("site-answers")["items"]
    assert template["question"] == QUESTION and template["text"] == ANSWER and template["uses"] == 0
    api(0, dict(operation="handle", revision=initial["revision"]))
    assert "text" not in api(-1)["site_reply"]["answer"]
    same = api(1)
    assert same["site_reply"]["answer"]["text"] == ANSWER
    assert same["site_reply"]["state"] == "available" and same["state"] == "manual"
    api(1, decision(same, "site_copy"), 409)
    api(1, {**reuse(same), "confirmed": False}, 400)
    api(1, reuse(same, "验证码 623408"), 400)
    api(1, reuse(same, EDITED))
    api(1, reuse(same, EDITED), 409)
    assert api(1, decision(api(1), "site_copy")) == {"text": EDITED}
    api(2, reuse(api(2)))
    (current,) = api("site-answers")["items"]
    assert current["revision"] == template["revision"] and current["uses"] == 2 and current["edited"] == 1
    assert api(3)["site_reply"]["answer"]["text"] == ANSWER
    assert all(
        not item["reply"] and not item["flow_state"]
        for item in messages.listing(store, account_view=True)["items"]
    )
    closed(store)
    package = tmp_path / "isolated.zip"
    portable.export_business(store.workspace, store.scope["business_id"], package)
    with ZipFile(package) as z:
        manifest = json.dumps(json.loads(z.read("manifest.json")), ensure_ascii=False)
        assert all(
            v not in manifest for v in (QUESTION, ANSWER, EDITED, template["withdraw"], login["account_id"])
        )


def test_old_windows_cannot_overwrite_revoke_or_resurrect_a_saved_answer(comments):
    api, store, login = comments
    original = write(api, 0)
    stale_save = remember(original)
    api(0, stale_save)
    (old,) = api("site-answers")["items"]
    previous = reuse(api(1))
    replacement = write(api, 2, EDITED)
    api(2, remember(replacement))
    api(1, previous, 409)
    api("site-answers", withdraw(old, login["platform"]), 409)
    (updated,) = api("site-answers")["items"]
    assert updated["text"] == EDITED
    pending = reuse(api(1), EDITED)
    api("site-answers", withdraw(updated, login["platform"]))
    api(1, pending, 409)
    api(0, stale_save, 409)
    assert not api("site-answers")["items"] and "text" not in api(1)["site_reply"]["answer"]
    assert api(2, decision(api(2), "site_copy")) == {"text": EDITED}
    closed(store)


def test_expiry_uses_the_topic_day_and_revocation_survives_unselected_inbox(comments, monkeypatch):
    api, store, login = comments
    today = local_day(store.policy()[1])
    initial = write(api, 0)
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    api(0, remember(initial, yesterday), 400)
    api(0, remember(initial, today))
    request = reuse(api(1))
    assert api("site-answers")["items"][0]["expired"] is False
    with monkeypatch.context() as clock:
        clock.setattr(
            "plugins.operations.site_answers.local_day",
            lambda policy: (date.fromisoformat(today) + timedelta(days=1)).isoformat(),
        )
        api(1, request, 409)
        assert "text" not in api(1)["site_reply"]["answer"]
        assert api("site-answers")["items"][0]["expired"]
    intake.save_pull_platforms({"platforms": []})
    assert ANSWER not in str(api(1))
    (item,) = api("site-answers")["items"]
    api("site-answers", withdraw(item, login["platform"]))
    assert api("site-answers")["total"] == 0
    closed(store)


def test_book_isolated_from_other_topics_and_removed_with_site(comments):
    api, store, login = comments
    api(0, remember(write(api, 0)))
    (item,) = api("site-answers")["items"]
    request = reuse(api(1))
    other = store.workspace.create("其他主题", business=store.scope["business_id"])
    assert "site_reply" not in api(1, topic_id=other["topic_id"])
    api("site-answers", status=400, topic_id=other["topic_id"])
    login_status.observe(store, dict(login, account_id="different"))
    assert api("site-answers")["total"] == 0
    assert ANSWER not in str(api(1))
    login_status.observe(store, login)
    api(1, request, 409)
    api("site-answers", withdraw(item, login["platform"]), 409)
    manual_platforms.change(
        store.workspace,
        dict(
            action="remove_platform",
            account_id=store.scope["account"],
            business_id=store.scope["business_id"],
            id=login["platform"],
        ),
    )
    api("site-answers", status=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.site_answers").fetchone()
    closed(store)


def test_count_per_comment_survives_discard_and_is_reset_only_on_a_new_answer_version(comments):
    api, store, login = comments
    api(0, remember(write(api, 0)))
    for text in (EDITED, ANSWER):
        api(1, reuse(api(1), text))
        api(1, decision(api(1), "site_discard"))
    (first,) = api("site-answers")["items"]
    assert first["uses"] == first["edited"] == 1
    api(0, remember(api(0)))
    assert api("site-answers")["items"] == [first]
    api(2, remember(write(api, 2, EDITED)))
    (second,) = api("site-answers")["items"]
    assert second["uses"] == second["edited"] == 0
    api(3, reuse(api(3), EDITED))
    api("site-answers", withdraw(second, login["platform"]))
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.site_answer_uses").fetchone()
        retired = db.execute("SELECT * FROM directory.site_answers").fetchone()
        assert not retired["answer"] and not retired["source"]
    closed(store)


def test_book_paging_roundtrip_after_original_comments_are_closed(lesson):
    from plugins.operations.dashboard import message_api
    from plugins.operations import site_answer_book

    store, call, login, _ = lesson
    site = login["platform"]
    intake.save_pull_platforms({"platforms": [site]})
    intake.teach(call)
    rows = [[f"page-{number}", f"第 {number} 期有春茶吗？"] for number in range(site_answer_book.SIZE + 1)]
    call("receive", prior=intake.preview(call, rows), rows=rows)
    inbox = message_api.listing(platform=site, source="reply")
    assert inbox["site_answers"] == 1
    for item in inbox["items"]:
        row = message_api.detail(item["id"])
        message_api.update(row["id"], decision(row, "site_author", text=ANSWER, confirmed=True))
        message_api.update(row["id"], remember(message_api.detail(row["id"])))
        message_api.update(row["id"], dict(operation="handle", revision=row["revision"]))
    first = message_api.answer_book(site)
    last = message_api.answer_book(site, page=2)
    assert first["total"] == len(rows) and first["pages"] == 2 and len(last["items"]) == 1
    assert {i["question"] for i in first["items"] + last["items"]} == {r[1] for r in rows}
    message_api.withdraw_answer(withdraw(last["items"][0], site))
    assert message_api.answer_book(site, page=2)["page"] == 1
    closed(store)


def test_takeover_allows_only_operator_writing_and_reuse_even_without_model_budget(comments):
    api, store, _ = comments
    version, policy = store.policy()
    store.configure(dict(policy, model_tokens=0), version)
    for index in (0, 1):
        row = api(index)
        assert "Token" in row["site_reply"]["reason"]
        api(index, dict(operation="take", revision=row["revision"]))
        current = api(index)
        assert current["state"] == "working" and current["site_reply"]["state"] == "available"
        api(index, decision(current, "site_suggest", fact="", confirmed=True), 409)
        if index == 0:
            api(index, remember(write(api, index)))
        else:
            api(index, reuse(current))
            assert api(index, decision(api(index), "site_copy")) == {"text": ANSWER}
    closed(store)
