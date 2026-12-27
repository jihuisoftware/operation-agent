"""A held, manually opened public article can corroborate a prior local handoff only."""

from datetime import UTC, datetime
import hashlib
import json
import time

import pytest

from plugins.operations import login_status, readiness, web_automation
from tests.plugins import test_operations_web_draft_checks as checks

lesson = checks.lesson
articles = checks.articles
PATH = "/post/fresh-27"


def held(lesson):
    _, store, _ = checks.setup(lesson)
    _, _, context, client, _, scope = lesson
    worker = context["worker"]
    readiness.takeover(store, worker, True)
    binding = dict(worker=worker, site=context["site"], local=True, version=store.policy()[0])
    access = web_automation.manual_context(store, binding, local=True)
    data = dict(
        **binding,
        generation=access["generation"],
        principal=checks.PRINCIPAL,
        sample=web_automation.digest("opened"),
        path=PATH,
        layout="article",
    )

    def request(action, status=200, **extra):
        reply = client.post(
            "/api/plugins/operations/worker/draft-lesson",
            params=scope,
            json={**data, "action": action, **extra},
        )
        assert reply.status_code == status, reply.text
        return reply.json()

    return request, store, access


def evidence(request, **extra):
    review = request("public_inspect", **extra)
    grant = request("public_read", review=review["review"], **extra)
    assert time.time() < grant["expires"] <= time.time() + 5
    challenge = grant["challenge"]
    assert challenge != grant["ticket"]
    return dict(
        ticket=grant["ticket"],
        words=articles.digest(""),
        author=hashlib.sha256((challenge + ":author").encode()).hexdigest(),
        published=datetime.now(UTC).isoformat(),
        **extra,
    )


def test_direct_check_without_search_hit_is_not_a_new_reading_or_publication(lesson):
    request, store, access = held(lesson)
    proof = evidence(request)
    assert access["draft_public"] == 1
    result = request("public_finish", **proof)
    assert result["state"] == "matched"
    request("public_finish", 400, **proof)
    with store.connection() as db:
        assert db.execute("SELECT outcome FROM directory.web_draft_transfers").fetchone()[0] == "uncertain"
        assert not db.execute(
            "SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM commands"
        ).fetchone()
        assert not db.execute("SELECT 1 FROM objects WHERE kind='source'").fetchone()
        persisted = [tuple(r) for r in db.execute("SELECT * FROM directory.web_draft_checks")]
        assert len(persisted) == 1
        assert not db.execute("SELECT 1 FROM directory.web_draft_previews").fetchone()
        assert all(
            text not in json.dumps([result, persisted], ensure_ascii=False)
            for text in (PATH, articles.TEXT, articles.TITLE, "author", proof["ticket"], proof["words"])
        )
    later = evidence(request, path="/post/another")
    assert request("public_finish", **later)["state"] == "multiple"


def test_layout_edit_login_and_lease_changes_do_not_update_check_or_expose_manuscripts(lesson, monkeypatch):
    request, store, _ = held(lesson)
    for path in ("/item/fresh", "/post/create", "/post/otp-221384", "/post/fresh#secret", "//post/fresh"):
        request("public_inspect", 400, path=path)
    request("public_inspect", 400, layout="main")
    request("public_inspect", 400, text=articles.TEXT)
    review = request("public_inspect")["review"]
    request("public_read", 400, review=review, sample="1" * 64)
    request("public_read", 400, review=review, path="/post/other")
    request("public_read", review=review)
    request("public_read", 400, review=review)
    proof = evidence(request)
    with monkeypatch.context() as clock:
        now = time.time()
        clock.setattr(time, "time", lambda: now + 6)
        request("public_finish", 400, **proof)
    moved = evidence(request)
    login_status.observe(
        store,
        dict(
            worker=lesson[2]["worker"],
            platform=lesson[2]["site"],
            state="logged_in",
            account_id="someone-else",
        ),
    )
    request("public_finish", 400, **moved)
    request("public_inspect", 400, principal=web_automation.digest("someone-else"))
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_checks").fetchone()


def test_permission_expiry_plan_and_blocked_address_are_checked_again(lesson, monkeypatch):
    from plugins.operations.recycle_materials import marker, url_key

    request, store, _ = held(lesson)
    review = request("public_inspect")["review"]
    tick = [time.time()]
    monkeypatch.setattr(time, "time", lambda: tick[0])
    # A live operator keeps the 15-second hold while the separate 90-second
    # permission expires. An expired window alone would also reject the read.
    for _ in range(13):
        tick[0] += 7
        store.claim(lesson[2]["worker"], busy=True, takeover=True)
    assert "本次核对已失效" in request("public_read", 400, review=review)["detail"]
    proof = evidence(request)
    store.put(
        "source_block", {"url": checks.ORIGIN + PATH}, marker("source-block", url_key(checks.ORIGIN + PATH))
    )
    request("public_finish", 400, **proof)
    request("public_inspect", 400)
    proof = evidence(request, path="/post/still-open")
    version, policy = store.policy()
    policy["modules"]["research"] = False
    store.configure(policy, version)
    request("public_finish", 400, **proof)
    request("public_inspect", 400, version=version + 1, path="/post/still-open")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_checks").fetchone()


def test_confirmation_dies_with_the_reader_rule_and_cannot_be_used_for_a_second_guess(lesson):
    request, store, _ = held(lesson)
    stale = evidence(request)
    proof = evidence(request)
    request("public_finish", 400, **stale)
    request("public_finish", 400, **{**proof, "words": articles.digest("", text="并非原稿")})
    request("public_finish", 400, **proof)
    proof = evidence(request)
    request("public_finish", 400, **{**proof, "author": "0" * 64})
    request("public_finish", 400, **proof)
    proof = evidence(request)
    with store.connection() as db:
        db.execute("UPDATE directory.search_lessons SET data=json_set(data, '$.article.blocked', 1)")
    request("public_finish", 400, **proof)
    request("public_inspect", 400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_checks").fetchone()
