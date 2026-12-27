"""An editor can vanish. Transfer receipts stay scoped and can never authorize another fill."""

from datetime import datetime
import json

import pytest

from plugins.operations import login_status, readiness, web_automation, web_draft_checks
from tests.plugins import test_operations_web_draft_lessons as drafts
from tests.plugins import test_operations_web_draft_library as library

lesson = drafts.lesson


def history(call, page=1, uncertain=False, **args):
    return call("history", rule=None, page=page, uncertain_only=uncertain, **args)


@pytest.mark.parametrize("recorded", [False, True])
def test_history_survives_removal_and_relogin_without_replaying_a_transfer(lesson, recorded):
    store, call, login, _ = lesson
    _, comparison, choice = drafts._verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    assert history(call)["total"] == 0
    receipt = call("fill", prior=comparison, ticket=preview["ticket"], accept_autosave=True, **choice)
    if recorded:
        call("record", prior=comparison, attempt=receipt["attempt"])
    library.update(call, library.catalog(call), erase=True)
    report = history(call)
    assert set(report) == {"total", "uncertain", "page", "pages", "items", "uncertain_only"}
    assert report["total"] == 1 and report["uncertain"] == int(not recorded)
    (row,) = report["items"]
    assert set(row) == {"started", "transfer", "training", "public_check"}
    assert row["transfer"] == ("filled" if recorded else "uncertain")
    assert not row["training"] and row["public_check"] is None
    assert datetime.fromisoformat(row["started"]).tzinfo is not None
    assert history(call, uncertain=True)["items"] == ([] if recorded else [row])
    wire = json.dumps(report, ensure_ascii=False)
    assert all(
        secret not in wire
        for secret in (
            receipt["attempt"],
            preview["ticket"],
            comparison["review"],
            login["account_id"],
            "早春",
            "茶🍵",
            "draft.example",
        )
    )
    login_status.observe(store, dict(login, account_id="second-person"))
    history(call, code=400)
    second = web_automation.digest("second-person")
    assert history(call, principal=second)["total"] == 0
    login_status.observe(store, login)
    assert history(call) == report
    readiness.takeover(store, login["worker"], False)
    history(call, code=400)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1
        assert not db.execute(
            "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()


def test_scope_filtering_precedes_counting_and_pagination_and_public_checks_remain_independent(lesson):
    store, call, login, _ = lesson
    principal = web_automation.digest(login["account_id"])
    topic = store.scope["id"]
    target = ("https://draft.example", principal)
    with store.connection() as db:
        for i in range(27):
            owner = "unrelated" if i == 23 else topic
            effect = f"local-effect-{i}"
            stamp = 1700000000 + i
            db.execute(
                "INSERT INTO directory.web_draft_transfers VALUES (?,?,?,?,?,?,?)",
                (
                    effect,
                    "doc" + str(i),
                    "rec" + str(i),
                    "review",
                    stamp,
                    "filled" if i % 2 else "uncertain",
                    owner,
                ),
            )
            if i == 26:
                continue
            origin = ("https://second.example", principal) if i == 24 else target
            web_draft_checks.remember(db, "other-topic" if i == 25 else topic, origin, effect, "标题", str(i))
            if i == 22:
                db.execute("INSERT INTO directory.web_draft_choices VALUES (?,?)", (effect, "private-choice"))
                db.execute(
                    "INSERT INTO directory.web_draft_checks VALUES (?,?,?,?)",
                    (effect, "private-address", "matched", "2026-12-19T01:00:00+00:00"),
                )
    first = history(call)
    assert (first["total"], first["uncertain"], first["pages"]) == (23, 12, 3)
    rows = [row for page in range(1, 4) for row in history(call, page)["items"]]
    assert [datetime.fromisoformat(row["started"]).timestamp() for row in rows] == [
        1700000000 + i for i in reversed(range(23))
    ]
    assert rows[0]["training"] and rows[0]["transfer"] == "uncertain"
    assert rows[0]["public_check"] == {"state": "matched", "observed_at": "2026-12-19T01:00:00+00:00"}
    assert "private" not in str(rows) and "local-effect" not in str(rows)
    result = history(call, 2, True)
    assert result["pages"] == 2 and result["uncertain_only"] and result["items"] == [rows[20], rows[22]]
    assert history(call, 99, True) == result


def test_only_history_paging_and_current_window_are_accepted(lesson):
    _, call, _, _ = lesson
    for extra in (
        {"page": True},
        {"page": 0},
        {"page": 1.2},
        {"uncertain": 1},
        {"worker": "other"},
        {"channel": "draft"},
        {"ticket": "secret"},
        {"include_training": True},
        {"field_limits": {}},
        {"topic": "another"},
        {"origin": "https://draft.example"},
        {"review": "stale"},
    ):
        history(call, code=400, **extra)
    call("history", page=1, uncertain_only=False, code=400)
    assert not history(call)["items"]
