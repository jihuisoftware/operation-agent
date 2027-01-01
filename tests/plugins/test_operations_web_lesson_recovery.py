"""Read back only a committed local comment import, never repeat the intake."""
from contextlib import contextmanager
import json

import pytest

from plugins.operations import login_status, messages, readiness, web_notification_lessons
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from tests.plugins import test_operations_web_notification_lessons as inbox
from tests.plugins import test_operations_web_notification_sections as sections

lesson = inbox.lesson


def sealed(call, rule, rows=inbox.ROWS):
    prior = call("prepare", rule=rule, prior=call(rule=rule))
    return call("seal", rule=rule, prior=prior, fingerprint=inbox.fingerprint(rows))


@pytest.mark.parametrize("rule", [inbox.RULE, sections.ARTICLE])
def test_lost_response_reads_committed_counts_without_another_row_or_rule_change(lesson, rule):
    store, call, login, _ = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    sections.teach(call, rule)
    proof = sealed(call, rule)
    call("receipt", rule=rule, prior=proof, code=400)
    call("receive", rule=rule, prior=proof, rows=inbox.ROWS)
    before = call(rule=rule)
    for _ in range(2):
        assert call("receipt", rule=rule, prior=proof) == {"added": 2, "skipped": 0}
    assert call(rule=rule)["state"] == before["state"]
    call("receive", rule=rule, prior=proof, rows=inbox.ROWS, code=400)
    call("receipt", rule=rule, prior=proof, rows=inbox.ROWS, code=400)
    call("receipt", rule=rule, prior=before, code=400)
    call("receipt", rule=rule, prior=proof, sample=42, code=400)
    call("receipt", rule=sections.VIDEO, prior=proof, code=400)
    with store.connection() as db:
        row = db.execute("""SELECT data FROM directory.web_notification_lessons
                            UNION ALL SELECT data FROM directory.web_notification_sections""").fetchone()[0]
        assert "receipt" in json.loads(row)
        for private in [*inbox.ROWS[0], proof["review"], login["account_id"]]:
            assert private not in str(json.loads(row))
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
    rows = [inbox.ROWS[0], ["c-31", "还会介绍其他茶吗"]]
    second = sealed(call, rule, rows)
    call("receive", rule=rule, prior=second, rows=rows)
    call("receipt", rule=rule, prior=proof, code=400)
    assert call("receipt", rule=rule, prior=second) == {"added": 1, "skipped": 1}
    assert messages.listing(store, account_view=True)["total"] == 3


def test_committed_result_can_be_checked_on_read_only_connections(lesson, monkeypatch):
    from plugins.operations.web_automation import digest, manual_context

    store, call, login, _ = lesson
    save_pull_platforms({"platforms": [login["platform"]]})
    inbox.teach(call)
    proof = inbox.preview(call)
    call("receive", prior=proof, rows=inbox.ROWS)
    scope = dict(worker=login["worker"], site=login["platform"], version=store.policy()[0], local=True)
    generation = manual_context(store, scope, local=True)["generation"]
    original = store.connection

    @contextmanager
    def read_only():
        with original() as db:
            db.execute("PRAGMA query_only=ON")
            yield db

    monkeypatch.setattr(store, "connection", read_only)
    body = dict(scope, generation=generation, principal=digest(login["account_id"]), action="receipt",
                issued=proof["issued"], review=proof["review"], rule=inbox.RULE, sample=digest(1))
    assert web_notification_lessons.handle(store, body) == {"added": 2, "skipped": 0}


@pytest.mark.parametrize("change", ["expire", "switch", "source", "release", "drift"])
def test_readback_loses_access_with_the_original_scope(lesson, monkeypatch, change):
    store, call, login, _ = lesson
    site = login["platform"]
    save_pull_platforms({"platforms": [site]})
    inbox.teach(call)
    proof = inbox.preview(call)
    call("receive", prior=proof, rows=inbox.ROWS)
    assert call("receipt", prior=proof) == {"added": 2, "skipped": 0}
    if change == "expire":
        from types import SimpleNamespace
        monkeypatch.setattr(web_notification_lessons, "time", SimpleNamespace(time=lambda: proof["issued"] + 90))
    if change == "switch":
        login_status.observe(store, dict(login, account_id="other"))
        login_status.observe(store, login)
    if change == "source":
        save_pull_platforms({"platforms": []})
        save_pull_platforms({"platforms": [site]})
    if change == "release":
        readiness.takeover(store, login["worker"], False)
        readiness.takeover(store, login["worker"], True)
    if change == "drift":
        call("verify", 4, inbox.OTHER, call(sample=4, rule=inbox.OTHER))
    call("receipt", prior=proof, code=400)
    assert messages.listing(store, account_view=True)["total"] == 2
