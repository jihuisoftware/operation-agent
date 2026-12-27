"""An operator-reported attempt is compared only after matching the same held comment."""

from datetime import UTC, datetime, timedelta
import json
import time
from fastapi import HTTPException
import pytest

from plugins.operations import login_status
from plugins.operations.dashboard import message_api as api
from tests.plugins import test_operations_site_comment_origin as source
from tests.plugins.test_operations_site_reply_checks import hold, conclusion
from tests.plugins.test_operations_site_reply import decision, unchanged

lesson = source.lesson
stamp = source.stamp


def read(lesson, call, row, *, identity="receipt-17", text=source.REPLY, instant=None):
    first, native = source.begin(call, row, "check_reply")
    grant = call("comment_finish", **first)
    assert grant["matched"] and set(grant) == {"matched", "challenge", "ticket", "expires"}
    assert grant["ticket"] != first["ticket"]
    assert not any(s in str(grant) for s in (text, native, row["id"], lesson[2]["account_id"]))
    challenge = grant["challenge"]
    posted = instant or datetime.now(UTC).isoformat()
    item = stamp([stamp(native), identity])
    evidence = dict(
        author=stamp([challenge, "author", stamp(lesson[2]["account_id"])]),
        identity=item,
        posted=posted,
        words=stamp([challenge, "reply", stamp(native), item, posted, text]),
    )
    return dict(first, ticket=grant["ticket"], evidence=evidence)


def test_only_observation_can_be_saved_and_prior_resend_controls_stay_revoked(lesson):
    store, call, row, _ = source.setup(lesson)
    call(
        "comment_begin",
        rule=source.RULE,
        prior=call(rule=source.RULE),
        code=400,
        **source.target(row, "check_reply"),
    )
    pending = hold(row)
    assert pending["site_reply"]["origin"]["check_reply"] is True
    claim = read(lesson, call, pending)
    assert call("reply_finish", **claim)["state"] == "matched"
    call("reply_finish", **claim, code=400)
    current = api.detail(row["id"])
    assert current["state"] == "site_checking" and not current["reply"]
    assert set(current["site_reply"]["observation"]) == {"state", "at"}
    assert current["site_reply"]["observation"]["state"] == "matched"
    assert current["site_reply"]["review"] != pending["site_reply"]["review"]
    for request in [
        conclusion(pending, "replied"),
        conclusion(current, "not_sent"),
        decision(current, "site_copy"),
    ]:
        with pytest.raises(HTTPException):
            api.update(row["id"], request)
    api.update(row["id"], conclusion(current, "replied"))
    closed = api.detail(row["id"])
    (result,) = closed["site_results"]
    assert result["observation"]["state"] == "matched" and result["result"] == "replied"
    assert not closed["reply"] and closed["state"] == "handled"
    with store.connection() as db:
        saved = db.execute("SELECT data FROM objects WHERE kind='site_reply_result'").fetchone()[0]
        assert all(
            v not in saved
            for v in (
                "receipt-17",
                source.REPLY,
                claim["ticket"],
                claim["evidence"]["identity"],
                claim["evidence"]["words"],
            )
        )
    unchanged(store, row["id"])


def test_edited_or_ambiguous_receipts_cannot_erase_a_previous_observation(lesson):
    store, call, row, _ = source.setup(lesson)
    pending = hold(row)
    now = datetime.now(UTC).isoformat()
    for key, body, expected in [
        ("one", "网站实际回文", "different"),
        ("two", source.REPLY, "conflict"),
        ("one", source.REPLY, "conflict"),
    ]:
        claim = read(lesson, call, pending, identity=key, text=body, instant=now)
        assert call("reply_finish", **claim)["state"] == expected
        pending = api.detail(row["id"])
        with pytest.raises(HTTPException):
            api.update(row["id"], conclusion(pending, "not_sent"))
        assert "网站实际回文" not in json.dumps(pending, ensure_ascii=False)
    api.update(row["id"], conclusion(pending, "stop"))
    unchanged(store, row["id"])


def test_older_reply_does_not_confirm_a_new_attempt(lesson):
    store, call, row, _ = source.setup(lesson)
    claim = read(lesson, call, hold(row), instant=(datetime.now(UTC) - timedelta(days=1)).isoformat())
    assert call("reply_finish", **claim)["state"] == "earlier"
    pending = api.detail(row["id"])
    assert pending["site_reply"]["observation"]["state"] == "earlier"
    api.update(row["id"], conclusion(pending, "not_sent", "已核实只有昨天的回复，新回复并未发送"))
    assert api.detail(row["id"])["site_reply"]["state"] == "suggested"
    unchanged(store, row["id"])


def test_response_proof_cannot_be_guessed_replayed_or_rebound_after_a_login_change(lesson, monkeypatch):
    store, call, row, _ = source.setup(lesson)
    pending = hold(row)
    for change in (
        dict(author="0" * 64),
        dict(words=source.REPLY),
        dict(posted="明天"),
        dict(posted="2099-11-05T15:00:00Z"),
    ):
        claim = read(lesson, call, pending)
        outcome = call("reply_finish", **dict(claim, evidence={**claim["evidence"], **change}))
        assert outcome == {"state": "unverified"}
        call("reply_finish", **claim, code=400)
    with monkeypatch.context() as clock:
        late = read(lesson, call, pending)
        now = time.time()
        clock.setattr(time, "time", lambda: now + 6)
        call("reply_finish", **late, code=400)
    args = read(lesson, call, pending)
    login_status.observe(store, dict(lesson[2], account_id="another"))
    login_status.observe(store, lesson[2])
    call("reply_finish", **args, code=400)
    assert not api.detail(row["id"])["site_reply"].get("observation")
    unchanged(store, row["id"])


def test_a_minute_only_timestamp_overlapping_review_cannot_authorize_reopening(lesson, monkeypatch):
    from plugins.operations import site_reply

    fixed = "2026-01-10T03:45:42.100000+00:00"
    with monkeypatch.context() as clock:
        clock.setattr(site_reply, "now_iso", lambda: fixed)
        store, call, row, _ = source.setup(lesson)
    claim = read(lesson, call, hold(row), instant="2026-01-10T11:45+08:00")
    assert call("reply_finish", **claim)["state"] == "overlap"
    current = api.detail(row["id"])
    with pytest.raises(HTTPException):
        api.update(row["id"], conclusion(current, "not_sent"))
    unchanged(store, row["id"])
