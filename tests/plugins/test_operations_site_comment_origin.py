"""Reconcile a single original website comment, without importing a list or sending a reply."""

import json
import time

from plugins.operations import login_status, messages, readiness
from plugins.operations.dashboard import message_api as api
from tests.plugins import test_operations_web_notification_sections as pages
from tests.plugins.test_operations_site_reply import decision

lesson = pages.lesson
RULE = pages.ARTICLE
TEXT = "这个周末可以参观吗？"
ROWS = [["abc-13", TEXT], ["another", TEXT]]
REPLY = "欢迎周六提前预约。"
stamp = pages.inbox.fingerprint


def receive(call, rule=RULE):
    preview = call("prepare", rule=rule, prior=call(rule=rule))
    review = call("seal", rule=rule, prior=preview, fingerprint=stamp(ROWS))
    return call("receive", rule=rule, prior=review, rows=ROWS)


def setup(lesson):
    store, call, login, _ = lesson
    pages.save_pull_platforms({"platforms": [login["platform"]]})
    pages.teach(call, RULE)
    assert receive(call)["added"] == 2
    inbox = api.listing(source="reply", platform=login["platform"])["items"]
    assert all("site_reply" not in item for item in inbox)
    first = api.detail(inbox[0]["id"])
    api.update(first["id"], decision(first, "site_author", text=REPLY, confirmed=True))
    approved = api.detail(first["id"])
    return store, call, approved, api.detail(inbox[1]["id"])


def target(row, purpose="locate"):
    ref = row["site_reply"]["origin"]
    return dict(message=row["id"], match=ref["match"], purpose=purpose)


def begin(call, row, purpose="locate", rule=RULE):
    args = dict(rule=rule, prior=call(rule=rule), **target(row, purpose))
    ready = call("comment_begin", **args)
    assert set(ready) == {"ticket", "challenge", "selector", "expires"}
    assert time.time() < ready["expires"] <= time.time() + 5
    assert all(
        value not in json.dumps(ready, ensure_ascii=False)
        for value in (REPLY, TEXT, row["id"], row["target"], row["account"])
    )
    (raw,) = [ident for ident, _ in ROWS if stamp([ready["challenge"], stamp(ident)]) == ready["selector"]]
    return {**args, "ticket": ready["ticket"], "proof": stamp([ready["challenge"], stamp(raw), TEXT])}, raw


def test_reconcile_never_selects_by_text_and_only_releases_the_approved_reply_on_copy(lesson):
    store, call, row, other = setup(lesson)
    assert row["site_reply"]["origin"]["channel"] == "articles:comments"
    assert row["site_reply"]["origin"]["reviewed"] and not other["site_reply"]["origin"]["reviewed"]
    call("comment_begin", rule=RULE, prior=call(rule=RULE), code=400, **target(other, "copy"))
    first, raw = begin(call, row)
    assert call("comment_finish", **first) == {"matched": True}
    call("comment_finish", code=400, **first)
    second, other_raw = begin(call, other)
    assert other_raw != raw
    assert call("comment_finish", **second) == {"matched": True}
    confirmation, _ = begin(call, row, "copy")
    call("comment_finish", code=400, **dict(confirmation, purpose="locate"))
    assert call("comment_finish", **confirmation) == {"matched": True, "text": REPLY}
    call("comment_finish", code=400, **confirmation)
    assert api.detail(row["id"]) == row
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()
        assert not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone()
        assert not db.execute("SELECT 1 FROM directory.web_draft_previews").fetchone()
        stored = json.dumps([tuple(r) for r in db.execute("SELECT item FROM directory.inbound_messages")])
        assert not any(ident in stored for ident, _ in ROWS)


def test_a_new_confirmation_replaces_the_previous_one_and_mismatches_spend_the_permit(lesson, monkeypatch):
    _, call, row, other = setup(lesson)
    stale, _ = begin(call, row, "copy")
    current, _ = begin(call, other)
    call("comment_finish", code=400, **stale)
    assert call("comment_finish", **dict(current, proof=stamp(["changed"]))) == {"matched": False}
    call("comment_finish", code=400, **current)
    late, _ = begin(call, row, "copy")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 6)
    call("comment_finish", code=400, **late)


def test_editor_changes_source_freeze_and_account_switch_disable_an_open_request(lesson):
    store, call, row, other = setup(lesson)
    pages.teach(call, pages.VIDEO)
    call("comment_begin", rule=pages.VIDEO, prior=call(rule=pages.VIDEO), code=400, **target(row))
    shot, _ = begin(call, row, "copy")
    api.update(row["id"], decision(row, "site_review", text="周日暂不接待。"))
    call("comment_finish", code=400, **shot)
    call("comment_begin", rule=RULE, prior=call(rule=RULE), code=400, **target(row))
    shot, _ = begin(call, other)
    changed = {**RULE, "marker": "notification"}
    call("verify", sample=9, rule=changed, prior=call(sample=9, rule=changed))
    call("comment_finish", code=400, **shot)
    call("comment_begin", rule=RULE, prior=call(rule=RULE), code=400, **target(other))
    login_status.observe(store, dict(lesson[2], account_id="elsewhere"))
    assert api.detail(row["id"])["site_reply"]["state"] == "unavailable"


def test_local_handling_wins_and_old_receipts_without_channel_cannot_offer_a_link(lesson):
    store, call, row, other = setup(lesson)
    shot, _ = begin(call, row, "copy")
    api.update(row["id"], dict(operation="handle", revision=row["revision"]))
    call("comment_finish", code=400, **shot)
    with store.connection() as db:
        db.execute(
            "UPDATE directory.inbound_messages SET item=json_remove(item,'$.site_origin') WHERE id=?",
            (other["id"],),
        )
    assert "origin" not in api.detail(other["id"])["site_reply"]
    assert receive(call) == {"added": 0, "skipped": 2}
    call("comment_begin", rule=RULE, prior=call(rule=RULE), code=400, **target(other))
    assert messages.detail(store, row["id"])["state"] == "handled"
    readiness.takeover(store, lesson[2]["worker"], False)
