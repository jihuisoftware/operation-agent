"""The checked foreground area is part of each review and each learned rule."""
from plugins.operations import manual_platforms, messages, readiness
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins import test_operations_web_notification_lessons as inbox

lesson = inbox.lesson
ARTICLE = dict(inbox.RULE, channel="articles:comments")
VIDEO = dict(inbox.RULE, channel="videos:comments")
REPLY = dict(inbox.RULE, channel="main:replies")


def teach(call, rule):
    current = call("adopt", rule=rule, prior=call(rule=rule))
    assert current["state"]["passes"] == 0
    for i in (2, 3):
        current = call("verify", i, rule, call(sample=i, rule=rule))
    return current


def test_choices_require_a_fresh_scope_and_never_import_text_or_change_lessons(lesson):
    store, call, login, _ = lesson
    articles, videos, replies = call("choices", rule=[ARTICLE, VIDEO, REPLY])["choices"]
    assert articles["state"] is videos["state"] is replies["state"] is None
    assert len({r["review"] for r in (articles, videos, replies)}) == 3
    call("locate", rule=ARTICLE, prior=videos, code=400)
    call("locate", rule=VIDEO, prior=videos, sample=2, code=400)
    assert call("locate", rule=ARTICLE, prior=articles) == {"ok": True}
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_notification_sections").fetchone()
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert not messages.listing(store, account_view=True)["total"]
    readiness.takeover(store, login["worker"], False)
    call("locate", rule=ARTICLE, prior=articles, code=400)


def test_channel_correction_keeps_independent_verification_freeze_restore_and_receipts(lesson):
    store, call, login, owner = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    teach(call, ARTICLE)
    video, article = call("choices", rule=[VIDEO, ARTICLE])["choices"]
    assert video["state"] is None and article["state"]["passes"] == 2
    call("prepare", rule=VIDEO, prior=video, code=400)
    teach(call, VIDEO)
    call("locate", rule=VIDEO, prior=video, code=400)
    start = call("prepare", rule=ARTICLE, prior=article)
    rows = inbox.ROWS
    view = call("seal", rule=ARTICLE, prior=start, fingerprint=inbox.fingerprint(rows))
    call("receive", rule=VIDEO, prior=view, rows=rows, code=400)
    changed = dict(VIDEO, list="ul")
    frozen = call("verify", 4, changed, call(rule=changed, sample=4))
    assert frozen["state"]["blocked"]
    new = call("adopt", 4, changed, frozen)
    restored = call("restore", 4, changed, new)
    assert restored["state"]["passes"] == 0 and restored["state"]["rule"] == VIDEO
    assert call("receive", rule=ARTICLE, prior=view, rows=rows)["added"] == 2
    call("forget", 4, changed, restored)
    a, b = call("choices", rule=[ARTICLE, VIDEO])["choices"]
    assert a["state"]["passes"] == 2 and b["state"] is None
    sites = manual_platforms.change(store.workspace, dict(owner, action="add_platform", name="其他站",
                                   url="https://elsewhere.invalid/"))["manual_platforms"]
    other, = [row["id"] for row in sites if row["id"] != login["platform"]]
    manual_platforms.change(store.workspace, dict(owner, action="remove_platform", id=other))
    assert call(rule=ARTICLE)["state"] == a["state"]
    manual_platforms.change(store.workspace, dict(owner, action="remove_platform", id=login["platform"]))
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM web_notification_sections").fetchone()


def test_previous_single_list_must_be_taught_explicitly_and_old_review_is_revoked(lesson):
    store, call, login, _ = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    inbox.teach(call)
    view = inbox.preview(call)
    current = call(rule=REPLY)
    assert current["legacy"] and not current["state"]
    call("prepare", rule=REPLY, prior=current, code=400)
    call("locate", rule=REPLY, prior=current)
    assert call()["state"]["passes"] == 2
    learned = call("adopt", rule=REPLY, prior=current)
    assert learned["state"]["passes"] == 0
    call("receive", prior=view, rows=inbox.ROWS, code=400)
    call(code=400)
    with store.connection() as db:
        assert db.execute("SELECT json_extract(data,'$.blocked') FROM directory.web_notification_lessons").fetchone()[0]
    assert messages.listing(store, account_view=True)["total"] == 0


def test_choices_are_distinct_and_only_use_supported_public_semantics(lesson):
    _, call, _, _ = lesson
    for rules in ([], [ARTICLE], [ARTICLE, ARTICLE], [ARTICLE, dict(ARTICLE, body="marked")],
                  [ARTICLE, VIDEO, REPLY, dict(REPLY, channel="posts:combined")],
                  [ARTICLE, inbox.RULE], [REPLY, "a"]):
        call("choices", rule=rules, code=400)
    for value in ("main:private", "posts:send", "#comments", 1, ["videos:comments"], None):
        call(rule=dict(VIDEO, channel=value), code=400)
    call("locate", rule=inbox.RULE, prior=call(), code=400)
    call("choices", rule=[ARTICLE, VIDEO], rows=inbox.ROWS, code=400)
