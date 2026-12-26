"""Only a fresh, user-selected public article can corroborate a prior text transfer."""
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from plugins.operations import login_status, readiness, web_automation, web_draft_lessons, workspace_broker
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins.test_operations_web_draft_lessons import RULE

lesson = articles.lesson
ORIGIN = "https://public.example.org"
PRINCIPAL = web_automation.digest("author")


def setup(lesson):
    call, store, _ = articles.verified(lesson)
    context = lesson[2]
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    store.put("content", dict(title=articles.TITLE, body=articles.TEXT, source_ids=[],
                              authorship=dict(kind="human_original", declared=True)))
    worker = context["worker"]
    store.claim(worker, busy=True)
    login_status.observe(store, dict(platform=context["site"], worker=worker, state="logged_in", account_id="author"))
    readiness.takeover(store, worker, True)
    binding = dict(worker=worker, site=context["site"], local=True, version=store.policy()[0])
    generation = web_automation.manual_context(store, binding, local=True)["generation"]

    def draft(action, sample, prior=None, **extra):
        data = dict(binding, generation=generation, rule=RULE, principal=PRINCIPAL, sample=web_automation.digest(sample),
                    action=action, **extra)
        if prior:
            data.update(review=prior["review"], issued=prior["issued"])
        return web_draft_lessons.handle(store, data)

    draft("adopt", 1, draft("inspect", 1))
    for sample in (2, 3):
        draft("verify", sample, draft("inspect", sample))
    decision = draft("compare", 3, draft("inspect", 3))
    choice = dict(option=decision["drafts"][0]["option"], limits={"title": -1, "body": -1})
    preview = draft("preview", 3, decision, **choice)
    draft("fill", 3, decision, **choice, ticket=preview["ticket"], accept_autosave=True)
    # Simulate a lost acknowledgement and reacquire the same profile without the old window lease.
    readiness.takeover(store, worker, False)
    workspace_broker.poll(store.workspace, context["account"], worker, True, read_protocol=2)
    return call, store, articles.search(call)


def start(call, link, *, path=articles.PATH, text=articles.TEXT, code=200):
    decision = articles.inspect_page(call, link, path=path, mode="read", checksum=articles.digest(path, text=text))
    assert decision["draft_available"]
    args = dict(link, path=path, preview=decision["preview"], guard_version=1,
                principal=PRINCIPAL, words=articles.digest("", text=text))
    ready = call("article_draft_begin", **args, code=code)
    if code != 200:
        return
    assert "challenge" not in ready and ready["phase"] == "ready"
    request = dict(link, path=path, attempt=ready["attempt"])
    permit = call("article_observe", **request)
    assert permit["draft_principal"] == PRINCIPAL
    author = hashlib.sha256((permit["challenge"] + ":author").encode()).hexdigest()
    return dict(request, principal=PRINCIPAL, author=author, digest=articles.digest(path, text=text),
                words=args["words"], layout="article", published=datetime.now(UTC).isoformat())


def test_lost_receipt_can_only_be_corroborated_at_one_public_address(lesson):
    call, store, link = setup(lesson)
    start(call, link, text="另一篇文章的正文，虽然标题相同，但没有经过原先的填写。", code=400)
    request = start(call, link)
    call("article_draft_finish", **dict(request, principal="b"*64), code=400)
    result = call("article_draft_finish", **request)
    assert result["draft_check"]["state"] == "matched"
    call("article_draft_finish", **request, code=400)
    updated = start(call, link, text="原来同一个网址下的公开正文被修改了，需要清楚地显示差异。")
    assert call("article_draft_finish", **updated)["draft_check"]["state"] == "changed"
    assert call("article_draft_finish", **start(call, link))["draft_check"]["state"] == "matched"
    other = start(call, link, path="/post/tea")
    assert call("article_draft_finish", **other)["draft_check"]["state"] == "multiple"
    assert not store.objects("source") and not store.objects("platform_receipt")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
        assert db.execute("SELECT outcome FROM directory.web_draft_transfers").fetchone()[0] == "uncertain"
        from plugins.operations.web_draft_transfer import summaries
        draft, = summaries(db, (ORIGIN, PRINCIPAL), topic=store.scope["id"])
        assert draft["public_check"]["state"] == "multiple" and "option" not in draft
        outside, = summaries(db, (ORIGIN, PRINCIPAL), topic="other")
        assert "public_check" not in outside
        evidence = json.dumps([tuple(row) for row in db.execute("SELECT * FROM directory.web_draft_checks")], ensure_ascii=False)
        assert all(word not in evidence for word in (articles.TEXT, articles.TITLE, articles.PATH, "author"))


def test_missing_byline_older_post_and_account_change_cannot_confirm_publication(lesson):
    call, store, link = setup(lesson)
    for change, expected in ((dict(author=""), "unknown"), (dict(author="b"*64), "different"),
                             (dict(published=(datetime.now(UTC)-timedelta(days=1)).isoformat()), "earlier")):
        request = start(call, link)
        assert call("article_draft_finish", **dict(request, **change))["draft_check"]["state"] == expected
    request = start(call, link)
    login_status.observe(store, dict(platform=lesson[2]["site"], worker=lesson[2]["worker"],
                                     state="logged_in", account_id="other"))
    call("article_draft_finish", **request, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_checks WHERE state='matched'").fetchone()
