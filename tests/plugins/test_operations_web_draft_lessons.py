"""A foreground demonstration is structural evidence, never a grant to fill or submit."""
from contextlib import contextmanager
import hashlib
import json
from zipfile import ZipFile

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, manual_platforms, readiness, web_automation
from plugins.operations.workspaces import Workspaces

RULE = dict(path="/drafts/new", title="title", body="body", order="title-first")
OTHER = dict(path="/articles/new", title="headline", body="content", order="body-first")


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    with held_lesson(tmp_path, monkeypatch, "draft-lesson", RULE, research=True, content=True) as ctx:
        yield ctx


@contextmanager
def held_lesson(tmp_path, monkeypatch, endpoint, shape, **modules):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server
    directory = Workspaces()
    store = directory.store()
    version, policy = store.policy()
    policy["modules"].update(modules)
    store.configure(dict(policy, enabled=True, topic="茶", goal="整理资料"), version)
    slot = store.scope["account"]
    owner = dict(business_id=store.scope["business_id"], account_id=slot)
    site = manual_platforms.change(directory, dict(owner, action="add_platform", name="演示站",
                                  url="https://draft.example/"))["manual_platforms"][0]["id"]
    store.claim("desk", busy=True)
    login = dict(worker="desk", platform=site, state="logged_in", account_id="private-account")
    login_status.observe(store, login)
    readiness.takeover(store, "desk", True)
    binding = dict(site=site, worker="desk", version=store.policy()[0], local=True)
    generation = web_automation.manual_context(store, binding, local=True)["generation"]
    scope = dict(business_id=owner["business_id"], topic_id=store.scope["id"])
    path = "/api/plugins/operations/worker/" + endpoint
    with TestClient(web_server.app) as client:
        assert client.post(path, params=scope, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def call(action="inspect", sample=1, rule=shape, prior=None, code=200, **extra):
            body = dict(binding, action=action, sample=web_automation.digest(sample) if type(sample) is int else sample, rule=rule,
                        principal=web_automation.digest(login["account_id"]), generation=generation)
            if prior:
                body.update(review=prior["review"], issued=prior["issued"])
            if rule is None and action in ("entries", "library", "pause_list", "erase_list", "restore_list",
                                           "pause_draft", "erase_draft", "restore_draft", "history", "review_fill"):
                body.pop("rule")
            response = client.post(path, params=scope, json={**body, **extra})
            assert response.status_code == code, response.text
            return response.json()

        yield store, call, login, owner


def test_two_independent_pages_freeze_and_revert_without_any_input_or_submission(lesson):
    store, call, login, owner = lesson
    preview = call()
    assert preview["state"] is None
    call("adopt", code=400)
    first = call("adopt", prior=preview)
    assert first["state"]["passes"] == 0
    call("adopt", prior=preview, code=400)
    call("verify", prior=first, code=400)
    second = call("verify", 2, prior=call(sample=2))
    assert second["state"]["passes"] == 1
    call("verify", 2, prior=second, code=400)
    verified = call("verify", 3, prior=call(sample=3))
    assert verified["state"]["passes"] == 2
    assert "permit" not in verified
    call("fill", 3, prior=verified, code=400)
    call("submit", 3, prior=verified, code=400)
    change = call(sample=4, rule=OTHER)
    call("adopt", 4, OTHER, change, code=400)
    drift = call("verify", 4, OTHER, change)
    assert drift["state"]["blocked"] and drift["state"]["rule"] == RULE
    replaced = call("adopt", 4, OTHER, drift)
    assert replaced["state"]["previous"] == RULE and replaced["state"]["passes"] == 0
    restored = call("restore", 4, OTHER, replaced)
    assert restored["state"]["rule"] == RULE and restored["state"]["passes"] == 0
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        data, = db.execute("SELECT data FROM directory.web_draft_lessons").fetchone()
        assert login["account_id"] not in data
    assert call("forget", 4, OTHER, restored)["state"] is None
    call("adopt", prior=preview, code=400)
    call("adopt", prior=first, code=400)
    call("adopt", prior=call())
    manual_platforms.change(store.workspace, dict(owner, action="remove_platform", id=login["platform"]))
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM web_draft_lessons").fetchone()


def test_length_check_only_projects_public_current_drafts_after_verification(lesson):
    store, call, _, _ = lesson
    current = store.put("content", {"title": "茶🍵", "body": "春天\r\n茶🍵"})
    for extra in ({"debug_id": "debug"}, {"visibility": "private"}, {"body": "验证码"},
                  {"body": ""}, {"title": "银行卡"}):
        store.put("content", {"title": "不可见", "body": "不公开", **extra})
    pending = store.put("content", {"title": "已排期", "body": "不会显示"})
    store.put("content_release", {"state": "scheduled"}, "content-release:" + pending)
    first = call("adopt", prior=call())
    call("compare", prior=first, code=400)
    call("verify", 2, prior=call(sample=2))
    verified = call("verify", 3, prior=call(sample=3))
    assert verified["can_compare"] and "drafts" not in verified
    result = call("compare", 3, prior=verified)
    assert result["drafts"] == [{"title": "茶🍵", "title_units": 3, "body_units": 6}]
    assert result["state"] == verified["state"]
    assert "春天" not in json.dumps(result, ensure_ascii=False)
    store.put("content", {"title": "修订", "body": "新", "parent_content_id": current, "revision_index": 1})
    assert [v["title"] for v in call("compare", 3, prior=result)["drafts"]] == ["修订"]
    changed = call(sample=4, rule=OTHER)
    assert not changed["can_compare"]
    call("compare", 4, OTHER, changed, code=400)
    blocked = call("verify", 4, OTHER, changed)
    call("compare", 3, prior=verified, code=400)
    assert not blocked["can_compare"]


def test_mismatched_scope_expired_reviews_and_extra_input_are_rejected(lesson):
    store, call, login, _ = lesson
    preview = call()
    call(worker=[], code=400)
    for change in ({"text": "外部正文"}, {"site": "xiaohongshu"}, {"worker": "another"},
                   {"command_id": "not-a-lesson"}, {"principal": "a" * 64}, {"sample": "raw"},
                   {"version": True}, {"generation": True}, {"rule": dict(RULE, path="/messages/new")},
                   {"rule": dict(RULE, title="password")}, {"rule": dict(RULE, selector="input")}):
        call(code=400, **change)
    call("adopt", sample=2, prior=preview, code=400)
    call("adopt", prior=preview, rule=OTHER, code=400)
    call("adopt", prior=preview, issued=preview["issued"] - 100, code=400)
    login_status.observe(store, dict(login, account_id="different"))
    call("adopt", prior=preview, code=400)
    login_status.observe(store, login)
    call("adopt", prior=preview, code=400)
    fresh = call()
    readiness.takeover(store, "desk", False)
    readiness.takeover(store, "desk", True)
    call("adopt", prior=fresh, code=400)
    assert "private-account" not in json.dumps(preview)


def _verified_draft(store, call):
    item = store.put("content", dict(title="茶🍵", body="早春\r\n记录", source_ids=[],
                                     authorship=dict(kind="human_original", declared=True)))
    call("adopt", prior=call())
    call("verify", 2, prior=call(sample=2))
    call("verify", 3, prior=call(sample=3))
    comparison = call("compare", prior=call())
    assert "早春" not in json.dumps(comparison, ensure_ascii=False)
    choice = dict(option=comparison["drafts"][0]["option"], limits={"title": 3, "body": -1})
    return item, comparison, choice


def test_locating_fields_cannot_teach_extend_a_review_or_authorize_writes(lesson, monkeypatch):
    from types import SimpleNamespace
    from plugins.operations import web_draft_lessons

    store, call, _, _ = lesson
    limits = {"title": 40, "body": 1000}
    review = call(field_limits=limits)
    call("locate", code=400)
    for extra in ({"selector": "input"}, {"attempt": "a"*32}, {"include_training": True}):
        call("locate", prior=review, field_limits=limits, code=400, **extra)
    call("locate", 2, prior=review, field_limits=limits, code=400)
    call("locate", prior=review, field_limits=dict(limits, title=55), code=400)
    call("locate", prior=review, field_limits=limits, worker="other", code=400)
    for _ in range(2):
        reply = call("locate", prior=review, field_limits=limits)
        assert set(reply) == {"expires"} and review["issued"] < reply["expires"] <= review["issued"] + 90
    deadline = review["issued"] + 90
    with monkeypatch.context() as frozen:
        frozen.setattr(web_draft_lessons, "time", SimpleNamespace(time=lambda: deadline - 1))
        assert call("locate", prior=review, field_limits=limits) == {"expires": deadline}
        frozen.setattr(web_draft_lessons, "time", SimpleNamespace(time=lambda: deadline))
        call("locate", prior=review, field_limits=limits, code=400)
    assert call()["state"] is None
    saved = call("adopt", prior=review, field_limits=limits)
    call("locate", prior=review, field_limits=limits, code=400)
    call("locate", prior=saved, field_limits=limits)
    assert call()["state"]["passes"] == 0
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_previews UNION ALL "
                              "SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM write_permits "
                              "UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_entry_lookup_returns_progress_only_for_the_held_account_without_learning_or_granting(lesson):
    store, call, login, _ = lesson
    assert call("entries", rule=None) == {"state": None}
    call("entries", code=400)
    call("entries", rule=None, path="/unstored", code=400)
    call("entries", rule=None, links=["/write"], code=400)
    call("entries", rule=None, worker="unknown", code=400)
    call("adopt", prior=call())
    first = call("verify", 2, prior=call(sample=2))
    entry = call("entries", 3, rule=None)
    assert entry == {"state":{"route":{"path":RULE["path"]},"passes":1,"blocked":False,"version":1}}
    assert call(sample=2)["state"] == first["state"]
    call("verify", 3, prior=call(sample=3))
    assert call("entries", rule=None)["state"]["passes"] == 2
    replacement = dict(RULE, path="learned", intent="post", path_digest="a"*64)
    drift = call("verify", 4, replacement, call(sample=4, rule=replacement))
    assert call("entries", rule=None)["state"]["blocked"]
    call("adopt", 4, replacement, drift)
    assert call("entries", rule=None)["state"]["route"] == {
        "path":"learned","intent":"post","path_digest":"a"*64}
    login_status.observe(store, dict(login, account_id="different"))
    call("entries", rule=None, code=400)
    login_status.observe(store, login)
    readiness.takeover(store, "desk", False)
    call("entries", rule=None, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM actions "
                              "UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_learned_editor_keeps_only_a_scoped_digest_and_binds_every_decision_to_its_purpose(lesson):
    store, call, _, _ = lesson
    address = "/studio/story-pad"
    rule = dict(RULE, path="learned", intent="article", path_digest=web_automation.digest(address))
    store.put("content", dict(title="随笔", body="春茶", source_ids=[], authorship={"kind":"human_original","declared":True}))
    for invalid in (dict(RULE, path=address), dict(RULE, path="learned"), dict(rule, path=address),
                    dict(rule, path_digest=address), dict(rule, intent="publish"), dict(rule, intent="message"),
                    dict(rule, heading="写一篇文章"), dict(rule, path="/drafts/new")):
        call(rule=invalid, code=400)
    first = call(rule=rule)
    taught = call("adopt", rule=rule, prior=first)
    assert not taught["can_compare"]
    call("compare", rule=rule, prior=taught, code=400)
    for sample in (2, 3):
        passed = call("verify", sample, rule, call(sample=sample, rule=rule))
    assert passed["can_compare"] and "permit" not in passed
    comparison = call("compare", 3, rule, passed)
    choice = {"option":comparison["drafts"][0]["option"],"limits":{"title":-1,"body":-1}}
    preview = call("preview", 3, rule, comparison, **choice)
    consent = dict(choice, ticket=preview["ticket"], accept_autosave=True)
    for replacement in (dict(rule, intent="post"), dict(rule, path_digest="b" * 64)):
        now = call(sample=3, rule=replacement)
        assert not now["can_compare"]
        call("fill", 3, replacement, comparison, code=400, **consent)
        call("fill", 3, replacement, now, code=400, **consent)
    changed = dict(rule, intent="draft")
    frozen = call("verify", 4, changed, call(sample=4, rule=changed))
    assert frozen["state"]["blocked"]
    call("fill", 3, rule, comparison, code=400, **consent)
    with store.connection() as db:
        data, = db.execute("SELECT data FROM directory.web_draft_lessons").fetchone()
        assert address not in data and json.loads(data)["rule"] == rule
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone()


def test_plaintext_body_requires_its_own_demonstration_and_never_reuses_an_old_grant(lesson):
    store, call, _, _ = lesson
    _, comparison, choice = _verified_draft(store, call)
    old = call("preview", prior=comparison, **choice)
    rule = dict(RULE, body="plaintext")
    changed = call(sample=4, rule=rule)
    assert not changed["can_compare"]
    call("compare", 4, rule, changed, code=400)
    frozen = call("verify", 4, rule, changed)
    assert frozen["state"]["blocked"]
    adopted = call("adopt", 4, rule, frozen)
    assert adopted["state"]["previous"] == RULE
    for sample in (5, 6):
        verified = call("verify", sample, rule, call(sample=sample, rule=rule))
        assert verified["can_compare"] == (sample == 6)
    current = call("compare", 6, rule, verified)
    call("fill", 6, rule, current, code=400, ticket=old["ticket"], accept_autosave=True, **choice)
    call("preview", 6, rule, current, code=400, **dict(choice, limits={"title": 3, "body": 4000}))
    preview = call("preview", 6, rule, current, **choice)
    consent = dict(choice, ticket=preview["ticket"], accept_autosave=True)
    call("fill", 6, RULE, current, code=400, **consent)
    call("fill", 6, rule, current, code=400, **dict(consent, accept_autosave=False))
    granted = call("fill", 6, rule, current, **consent)
    assert call("record", 6, rule, current, attempt=granted["attempt"])["transfer"] == "filled"
    reverted = call("restore", 7, RULE, call(sample=7, rule=RULE))
    assert reverted["state"]["passes"] == 0 and reverted["state"]["rule"] == RULE
    for sample in (8, 9):
        call("verify", sample, prior=call(sample=sample))
    after = call("compare", prior=call())
    assert "option" not in after["drafts"][0]
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_semantic_pair_is_bound_to_a_site_specific_layout_without_accepting_raw_field_names(lesson):
    store, call, _, _ = lesson
    rule = dict(RULE, title="semantic", body="semantic", field_digest="a"*64)
    for invalid in (dict(RULE, field_digest="b"*64), dict(RULE, title="semantic"),
                    dict(rule, field_digest="postHeading"), dict(rule, body="rich"), dict(rule, names=["entry"])):
        call(rule=invalid, code=400)
    store.put("content", dict(title="茶🍵", body="早春记录", source_ids=[],
                              authorship=dict(kind="human_original", declared=True)))
    first = call("adopt", rule=rule, prior=call(rule=rule))
    call("verify", rule=rule, prior=first, code=400)
    for sample in (2, 3):
        verified = call("verify", sample, rule, call(sample=sample, rule=rule))
        assert verified["can_compare"] == (sample == 3)
    view = call("compare", 3, rule, verified)
    choice = dict(option=view["drafts"][0]["option"], limits={"title": 3, "body": -1})
    ticket = call("preview", 3, rule, view, **choice)["ticket"]
    changed = dict(rule, field_digest="b"*64)
    call("fill", 3, changed, view, code=400, ticket=ticket, accept_autosave=True, **choice)
    drift = call("verify", 4, changed, call(sample=4,rule=changed))
    assert drift["state"]["blocked"]
    call("fill", 3, rule, view, code=400, ticket=ticket, accept_autosave=True, **choice)
    version = call("adopt", 4, changed, drift)
    back = call("restore", 4, changed, version)
    assert back["state"]["rule"] == rule and back["state"]["passes"] == 0
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone()
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_explicit_transfer_claim_survives_response_loss_and_new_blank_pages(lesson):
    store, call, login, _ = lesson
    _, comparison, choice = _verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    assert preview["origin"] == "https://draft.example" and preview["account"] == login["account_id"]
    assert preview["body"] == "早春\n记录"
    consent = dict(choice, ticket=preview["ticket"], accept_autosave=True)
    call("fill", prior=comparison, code=400, **dict(consent, accept_autosave=1))
    call("fill", prior=comparison, code=400, **dict(consent, text="别的稿件"))
    call("fill", prior=comparison, code=400, **dict(consent, limits={"title": 10, "body": -1}))
    result = call("fill", prior=comparison, **consent)
    assert "body" not in result and "title" not in result
    call("fill", prior=comparison, code=400, **consent)
    call("preview", 4, prior=call(sample=4), code=400, **choice)
    receipt = dict(attempt=result["attempt"])
    assert call("compare", prior=call())["drafts"][0]["transfer"] == "uncertain"
    call("record", prior=comparison, code=400, **dict(receipt, published=True))
    assert call("record", prior=comparison, **receipt) == {"transfer": "filled"}
    assert call("record", prior=comparison, **receipt) == {"transfer": "filled"}
    assert call("compare", prior=call())["drafts"][0]["transfer"] == "filled"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        row = db.execute("SELECT * FROM directory.web_draft_transfers").fetchone()
        assert all(value not in str(tuple(row)) for value in ("早春", "茶🍵", "private-account"))
    call("forget", prior=call())
    call("adopt", 5, prior=call(sample=5))
    call("verify", 6, prior=call(sample=6))
    call("verify", 7, prior=call(sample=7))
    call("preview", 8, prior=call(sample=8), code=400, **choice)


@pytest.mark.parametrize("already_confirmed", [False, True])
def test_late_confirmation_never_promotes_an_uncertain_transfer(lesson, monkeypatch, already_confirmed):
    from types import SimpleNamespace
    from plugins.operations import web_draft_transfer

    store, call, _, _ = lesson
    _, comparison, choice = _verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    consent = dict(choice, ticket=preview["ticket"], accept_autosave=True)
    grant = call("fill", prior=comparison, **consent)
    receipt = dict(attempt=grant["attempt"])
    if already_confirmed:
        assert call("record", prior=comparison, **receipt)["transfer"] == "filled"

    monkeypatch.setattr(web_draft_transfer, "time", SimpleNamespace(time=lambda: grant["expires"]))
    if already_confirmed:
        assert call("record", prior=comparison, **receipt)["transfer"] == "filled"
    else:
        call("record", prior=comparison, code=400, **receipt)
    draft = call("compare", 5, prior=call(sample=5))["drafts"][0]
    assert draft["transfer"] == ("filled" if already_confirmed else "uncertain")
    assert "option" not in draft
    call("fill", prior=comparison, code=400, **consent)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_transfer_requires_a_live_review_and_unchanged_current_manuscript(lesson):
    store, call, _, _ = lesson
    item, comparison, choice = _verified_draft(store, call)
    for limits in ({"title": 2, "body": -1}, {"title": True, "body": 10}, {"title": 3, "body": 4}):
        call("preview", prior=comparison, code=400, **dict(choice, limits=limits))
    preview = call("preview", prior=comparison, **choice)
    consent = dict(choice, ticket=preview["ticket"], accept_autosave=True)
    call("fill", 4, prior=call(sample=4), code=400, **consent)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.body','新正文') WHERE id=?", (item,))
    call("fill", prior=comparison, code=400, **consent)
    call("preview", prior=comparison, code=400, **choice)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone()


def test_partial_or_changed_source_and_superseded_review_cannot_be_sent(lesson):
    store, call, _, _ = lesson
    _verified_draft(store, call)
    source = store.put("source", dict(text="首段", truncated=True))
    store.put("content", dict(title="新茶", body="新茶已上市", source_ids=[source]))
    comparison = call("compare", prior=call())
    choice = dict(option=comparison["drafts"][0]["option"], limits={"title": -1, "body": -1})
    call("preview", prior=comparison, code=400, **choice)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.truncated',0,'$.text','全文') WHERE id=?", (source,))
    first = call("preview", prior=comparison, **choice)
    next_review = call("preview", prior=comparison, **choice)
    call("fill", prior=comparison, code=400, **choice, ticket=first["ticket"], accept_autosave=True)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text','已修订') WHERE id=?", (source,))
    call("fill", prior=comparison, code=400, **choice, ticket=next_review["ticket"], accept_autosave=True)
    with store.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_source' WHERE id=?", (source,))
    call("preview", prior=comparison, code=400, **choice)


@pytest.mark.parametrize("recorded", [False, True])
def test_portable_draft_hold_survives_two_moves_without_permissions_or_an_account(lesson, tmp_path, recorded):
    from plugins.operations import portable, web_draft_transfer

    store, call, login, _ = lesson
    _, comparison, choice = _verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    result = call("fill", prior=comparison, ticket=preview["ticket"], accept_autosave=True, **choice)
    if recorded:
        call("record", prior=comparison, attempt=result["attempt"])
    business, topic = store.scope["business_id"], store.scope["id"]
    principal = web_automation.digest(login["account_id"])
    directory = store.workspace
    for move in range(2):
        path = tmp_path / f"business-{move}.zip"
        portable.export_business(directory, business, path)
        with ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        effects = manifest["topics"][0]["effects"]
        assert [(row["operation"], row["state"]) for row in effects] == [("draft_fill", "held")]
        for value in (preview["ticket"], result["attempt"], login["account_id"], principal, login["platform"]):
            assert value not in json.dumps(manifest)
        directory = Workspaces(tmp_path / f"copy-{move}")
        portable.restore(directory, path)
        with directory.store(business, topic).connection() as db:
            assert not db.execute("SELECT 1 FROM directory.web_draft_previews").fetchone()
            assert not db.execute("SELECT 1 FROM directory.web_draft_lessons").fetchone()
            assert not db.execute("SELECT 1 FROM directory.principal_leases").fetchone()
            same, = web_draft_transfer.summaries(db, ("https://draft.example", principal))
            assert same.get("transfer") == "uncertain" and "option" not in same
            other, = web_draft_transfer.summaries(db, ("https://other.example", principal))
            assert "option" in other
    effects.clear()
    raw = json.dumps(manifest).encode()
    damaged = tmp_path / "missing.zip"
    with ZipFile(damaged, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="草稿"):
        portable.verify(damaged)
