"""The current operator can retire an unavailable list without reading its content."""
import json

from plugins.operations import login_status, messages, readiness
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins import test_operations_web_notification_lessons as single
from tests.plugins import test_operations_web_notification_sections as sections

lesson = single.lesson
ARTICLE, VIDEO = sections.ARTICLE, sections.VIDEO


def catalog(call, **overrides):
    return call("library", rule=None, **overrides)


def find(view, channel):
    return next(row for row in view["items"] if row["channel"] == channel)


def command(call, view, channel, action, **overrides):
    item = find(view, channel)
    fields = {"issued": view["issued"], "review": item["pause" if action == "pause_list" else "erase"],
              "channel": channel}
    return call(action, rule=None, **{**fields, **overrides})


def preview(call, rule):
    ready = call("prepare", rule=rule, prior=call(rule=rule))
    return call("seal", rule=rule, prior=ready, fingerprint=single.fingerprint(single.ROWS))


def test_freeze_without_the_original_page_retires_only_one_section(lesson):
    store, call, login, _ = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    sections.teach(call, ARTICLE)
    sections.teach(call, VIDEO)
    old = preview(call, ARTICLE)
    other = preview(call, VIDEO)
    view = catalog(call, sample=45)
    assert len(view["items"]) == 2
    assert all(v not in json.dumps(view) for v in (ARTICLE["path_digest"], login["account_id"], "sample", "rule"))
    channel = ARTICLE["channel"]
    item = find(view, channel)
    assert item["passes"] == 2 and not item["blocked"]
    command(call, view, channel, "pause_list", sample=46, code=400)
    command(call, view, channel, "pause_list", sample=45, review=item["erase"], code=400)
    command(call, view, VIDEO["channel"], "pause_list", sample=45, review=item["pause"], code=400)
    updated = command(call, view, channel, "pause_list", sample=45)
    assert find(updated, channel)["blocked"] and not find(updated, channel).get("pause")
    command(call, view, channel, "erase_list", sample=45, code=400)
    call("receive", rule=ARTICLE, prior=old, rows=single.ROWS, code=400)
    assert call("receive", rule=VIDEO, prior=other, rows=single.ROWS)["added"] == 2
    assert call(rule=ARTICLE)["state"]["blocked"]
    reinstate = call("adopt", rule=ARTICLE, prior=call(rule=ARTICLE))
    assert reinstate["state"]["passes"] == 0
    call("prepare", rule=ARTICLE, prior=reinstate, code=400)
    assert messages.listing(store, account_view=True)["total"] == 2


def test_delete_without_pull_access_does_not_touch_the_inbox(lesson):
    store, call, login, _ = lesson
    site = login["platform"]
    save_pull_platforms({"platforms": [site]})
    sections.teach(call, VIDEO)
    call("receive", rule=VIDEO, rows=single.ROWS, prior=preview(call, VIDEO))
    save_pull_platforms({"platforms": []})
    view = catalog(call)
    assert not command(call, view, VIDEO["channel"], "erase_list")["items"]
    command(call, view, VIDEO["channel"], "erase_list", code=400)
    assert not call(rule=VIDEO)["state"]
    assert messages.listing(store, account_view=True, platform=site)["total"] == 2
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_pending_confirmation_never_crosses_identity_hold_or_the_legacy_boundary(lesson):
    store, call, login, _ = lesson
    single.teach(call)
    view = catalog(call)
    assert find(view, "legacy")["passes"] == 2
    catalog(call, rows=single.ROWS, code=400)
    catalog(call, principal="1"*64, code=400)
    login_status.observe(store, dict(login, account_id="somebody"))
    catalog(call, code=400)
    login_status.observe(store, login)
    command(call, view, "legacy", "erase_list", code=400)
    current = catalog(call)
    paused = command(call, current, "legacy", "pause_list")
    assert find(paused, "legacy")["blocked"] and call()["state"]["blocked"]
    removed = command(call, paused, "legacy", "erase_list")
    assert not removed["items"] and not call()["state"]
    sections.teach(call, ARTICLE)
    view = catalog(call)
    readiness.takeover(store, login["worker"], False)
    command(call, view, ARTICLE["channel"], "erase_list", code=400)
    catalog(call, code=400)
