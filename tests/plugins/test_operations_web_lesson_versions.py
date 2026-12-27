"""A held, safe page may select a verified historical layout, never restore its permissions."""
import json

import pytest

from plugins.operations import login_status, messages, readiness, web_automation
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins import test_operations_web_draft_lessons as drafts
from tests.plugins import test_operations_web_notification_lessons as notices
from tests.plugins import test_operations_web_notification_sections as sections

lesson = drafts.lesson
inbox = notices.lesson
DOCUMENT = web_automation.digest(41)


def library(call, **extra):
    return call("library", sample=40, rule=None, document=DOCUMENT, **extra)


def row(view, channel="draft"):
    return next(r for r in view["items"] if r["channel"] == channel)


def restore(call, view, target, *, channel="draft", **extra):
    candidate = next(item for item in row(view, channel)["versions"] if item["version"] == target)
    body = dict(target_version=target, review=candidate["restore"], channel=extra.pop("sent_channel", channel), issued=view["issued"],
                document=DOCUMENT, sample=40)
    action = "restore_draft" if channel == "draft" else "restore_list"
    return call(action, rule=None, **{**body, **extra})


def teach(call, rule, first, *, replace=True, finish=True):
    before = call(sample=first, rule=rule)
    if replace:
        before = call("verify", first, rule, before)
        assert before["state"]["blocked"]
    current = call("adopt", first, rule, before)
    if finish:
        for page in (first + 1, first + 2):
            current = call("verify", page, rule, call(sample=page, rule=rule))
        assert current["state"]["passes"] == 2
    return current


def test_choose_a_nonadjacent_verified_draft_version_only_as_a_new_candidate(lesson):
    store, call, login, _ = lesson
    _, compare, choice = drafts._verified_draft(store, call)
    preview = call("preview", prior=compare, **choice)
    teach(call, drafts.OTHER, 5)
    intermediate = dict(drafts.RULE, path="/posts/new", body="plaintext")
    teach(call, intermediate, 10, finish=False)
    current = dict(drafts.RULE, path="learned", intent="draft", path_digest="b" * 64)
    teach(call, current, 15)

    view = library(call)
    versions = row(view)["versions"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["verified_at"]
    assert all(k not in json.dumps(view, ensure_ascii=False) for k in (
        "b" * 64, "/drafts/new", login["account_id"], "早春", "path_digest", "samples", "rule",
    ))
    assert "versions" not in row(call("library", rule=None))
    assert row(view)["version"] == 4
    updated = restore(call, view, 1)
    assert row(updated)["version"] == 5 and row(updated)["passes"] == 0
    assert [v["version"] for v in row(updated)["versions"]] == [4, 2]
    assert not call()["can_compare"]
    assert call()["state"]["rule"] == drafts.RULE
    call("fill", prior=compare, ticket=preview["ticket"], accept_autosave=True, code=400, **choice)
    call("verify", 41, prior=call(sample=41), code=400)
    first = call("verify", 42, prior=call(sample=42))
    assert first["state"]["passes"] == 1 and not first["can_compare"]
    call("verify", 42, prior=first, code=400)
    final = call("verify", 43, prior=call(sample=43))
    assert final["can_compare"]
    restore(call, view, 1, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM actions "
                              "UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()

def test_restoration_is_bound_to_the_held_account_target_version_and_live_confirmation(lesson):
    store, call, login, _ = lesson
    teach(call, drafts.RULE, 1, replace=False)
    teach(call, drafts.OTHER, 4)
    teach(call, dict(drafts.RULE, order="body-first"), 7)
    view = library(call)
    entry = row(view)
    for extra in (dict(target_version=2), dict(target_version=True), dict(target_version=1.0),
                  dict(sample=43), dict(document=web_automation.digest(42)), dict(document=None),
                  dict(issued=view["issued"] - 91), dict(review=entry["pause"]), dict(review=entry["erase"]),
                  dict(sent_channel="videos:comments"), dict(accept_autosave=True), dict(principal="a" * 64)):
        restore(call, view, 1, code=400, **extra)
    assert row(library(call))["passes"] == 2
    login_status.observe(store, dict(login, account_id="another"))
    restore(call, view, 1, code=400)
    login_status.observe(store, login)
    restore(call, view, 1, code=400)
    current = library(call)
    readiness.takeover(store, login["worker"], False)
    restore(call, current, 1, code=400)


def test_history_has_a_bound_and_erasure_removes_every_layout(lesson):
    store, call, _, _ = lesson
    rules = [drafts.RULE, drafts.OTHER, dict(drafts.RULE, path="/posts/new"),
             dict(drafts.OTHER, body="plaintext"), dict(drafts.RULE, path="/draft/new")]
    for index, rule in enumerate(rules):
        teach(call, rule, index * 4 + 1, replace=index > 0)
    view = library(call)
    assert [item["version"] for item in row(view)["versions"]] == [4, 3, 2]
    paused = call("pause_draft", sample=40, rule=None, channel="draft", issued=view["issued"],
                  review=row(view)["pause"], document=DOCUMENT)
    restore(call, view, 3, code=400)
    chosen = restore(call, paused, 3)
    assert call(rule=rules[2])["state"]["passes"] == 0
    assert not call("erase_draft", sample=40, rule=None, channel="draft", issued=chosen["issued"],
                    review=row(chosen)["erase"], document=DOCUMENT)["items"]
    restore(call, paused, 3, code=400)
    assert library(call)["items"] == []
    with store.workspace.connection() as db:
        state = json.loads(db.execute("SELECT data FROM web_draft_lessons").fetchone()[0])
    assert set(state) == {"revision"}


def test_restoring_one_notification_section_keeps_the_other_preview_and_never_receives(inbox):
    from tests.plugins.test_operations_web_notification_library import preview

    store, call, login, _ = inbox
    save_pull_platforms({"platforms": [login["platform"]]})
    article, video = sections.ARTICLE, sections.VIDEO
    for rule in (article, video):
        teach(call, rule, 1, replace=False)
        teach(call, dict(rule, marker="id", body="marked"), 5)
    other = dict(video, marker="id", body="marked")
    other_review = preview(call, other)
    current = dict(article, marker="id", body="marked")
    before = preview(call, current)
    view = library(call)
    assert "path_digest" not in str(view) and article["path_digest"] not in str(view)
    proof = row(view, article["channel"])["versions"][0]["restore"]
    restore(call, view, 1, channel=video["channel"], review=proof, code=400)
    updated = restore(call, view, 1, channel=article["channel"])
    assert row(updated, article["channel"])["passes"] == 0
    assert row(updated, video["channel"])["passes"] == 2
    call("receive", rule=current, prior=before, rows=notices.ROWS, code=400)
    call("prepare", rule=article, prior=call(rule=article), code=400)
    assert not messages.listing(store, account_view=True)["total"]
    assert call("receive", rule=other, prior=other_review, rows=notices.ROWS)["added"] == 2
    for sample in (42, 43):
        call("verify", sample, article, call(sample=sample, rule=article))
    assert call("prepare", rule=article, prior=call(rule=article))["review"] != before["review"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()

def test_unversioned_previous_rule_does_not_guess_its_number_or_restore_old_field_limits(lesson):
    store, call, login, _ = lesson
    from plugins.operations.training import sites

    teach(call, drafts.RULE, 1, replace=False)
    teach(call, drafts.OTHER, 4)
    # Legacy storage retained only the last verified rule. Intervening failed
    # demonstrations mean its original version number cannot be inferred.
    with store.workspace.connection() as db:
        db.execute("""UPDATE web_draft_lessons SET data=json_set(json_remove(data,'$.verified_history'),
                      '$.version',7,'$.limits',json_object('title',10,'body',90))""")
    view = library(call)
    candidate, = row(view)["versions"]
    assert candidate["version"] == 0 and candidate["verified_at"] is None
    restore(call, view, 0, target_version=6, code=400)
    updated = restore(call, view, 0)
    assert row(updated)["version"] == 8 and row(updated)["passes"] == 0
    with store.connection() as db:
        target, _ = sites.target(store, db, login["platform"])
    assert not target["verified"] and target["limits"] == {"title": -1, "body": -1}


def test_switching_to_sections_prevents_old_single_list_restoration(inbox):
    _, call, _, _ = inbox
    teach(call, notices.RULE, 1, replace=False)
    teach(call, notices.OTHER, 4)
    old = library(call)
    assert row(old, "legacy")["versions"][0]["version"] == 1
    teach(call, sections.ARTICLE, 7, replace=False)
    after = library(call)
    assert row(after, "legacy")["blocked"] and "versions" not in row(after, "legacy")
    restore(call, old, 1, channel="legacy", code=400)
    assert row(library(call), sections.ARTICLE["channel"])["passes"] == 2


def test_rule_from_another_notification_channel_is_not_an_available_restore_target(inbox):
    store, call, _, _ = inbox
    rule = sections.ARTICLE
    teach(call, rule, 1, replace=False)
    teach(call, dict(rule, marker="id"), 4)
    with store.workspace.connection() as db:
        db.execute("""UPDATE web_notification_sections SET data=json_set(data,
                     '$.verified_history[0].rule.channel',?) WHERE channel=?""",
                   (sections.VIDEO["channel"], rule["channel"]))
    assert "versions" not in row(library(call), rule["channel"])
    assert row(library(call), rule["channel"])["passes"] == 2
