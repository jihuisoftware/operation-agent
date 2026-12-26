"""A private exercise only appears at the verified editor after a revocable human choice."""
import json
from zipfile import ZipFile

import pytest

from plugins.operations import login_status, model, portable, web_automation, web_draft_transfer
from plugins.operations.workspaces import Workspaces
from plugins.operations.writing_drafts import DraftConflict
from plugins.operations.training import book, service
from tests.plugins import test_operations_training_sites as sites

lesson = sites.lesson
RULE, LIMITS = sites.RULE, sites.LIMITS


def room(lesson, *, verified=True):
    store, call, login, _ = lesson
    if verified:
        sites.teach(call)
    source = store.put("source", {"title":"茶集营业时间","text":"周六早上九点开放。","visibility":"public"})
    page = book.catalog(store,login["platform"])
    page = service.mutate(store, sites.request(page,"paste",title="早茶",body="周六早上九点开门，来试试新茶。",scene="日常记录"))
    return page, {"source":source, "source_signature":page["sources"][0]["signature"], "confirmed":True}


def compare(call, sample=10):
    return call("compare",sample,RULE,call(sample=sample,rule=RULE),include_training=True)


def prepare(page, **fields):
    return sites.request(page,"prepare_web",**fields)


def preview_for(call, comparison, sample=10):
    draft, = comparison["drafts"]
    chosen = dict(option=draft["option"],limits=LIMITS,include_training=True)
    preview = call("preview",sample,RULE,comparison,**chosen)
    return preview, dict(chosen, ticket=preview["ticket"],accept_autosave=True)


def withdraw(store, page):
    return service.mutate(store,sites.request(page,"withdraw_web"))


def test_preparation_is_explicit_private_and_reversible_even_after_opening_a_preview(lesson):
    store, call, login, _ = lesson
    initial, fields = room(lesson)
    key = initial["selected"]
    assert not compare(call)["drafts"]
    for invalid in ({},{**fields,"confirmed":False},{**fields,"confirmed":1},{**fields,"title":"伪造"},
                    {**fields,"source_signature":"old"},{**fields,"source":""}):
        with pytest.raises(ValueError):
            service.mutate(store,prepare(initial,**invalid))
    command = prepare(initial,**fields)
    staged = service.mutate(store,command)
    assert staged["website"]["picks"][key]["state"] == "ready"
    assert service.mutate(store, command)["stamp"] == staged["stamp"]
    assert not call("compare",10,RULE,call(sample=10,rule=RULE))["drafts"], "old desktops cannot see training text"
    comparison = compare(call)
    draft, = comparison["drafts"]
    assert draft["title"] == "早茶" and draft["training_version"] == 1
    assert "开门" not in json.dumps(comparison,ensure_ascii=False)
    preview, consent = preview_for(call,comparison)
    assert preview["body"] == "周六早上九点开门，来试试新茶。" and preview["account"] == login["account_id"]
    assert not store.objects("content") and not store.objects("content_release")
    with store.connection() as db:
        for name in ("commands","actions","write_permits","directory.web_draft_transfers"):
            assert not db.execute(f"SELECT 1 FROM {name}").fetchone()
    reverted = withdraw(store,staged)
    assert not compare(call)["drafts"] and key not in reverted["website"]["picks"]
    call("fill",10,RULE,comparison,code=400,**consent)
    again = service.mutate(store,prepare(reverted,**fields))
    assert again["website"]["picks"][key]["state"] == "ready"
    call("fill",10,RULE,comparison,code=400,**consent)
    assert compare(call)["drafts"][0]["option"] != consent["option"]


@pytest.mark.parametrize("recorded", [False, True])
def test_only_an_independent_grant_can_fill_and_losing_the_receipt_never_opens_another_attempt(lesson,recorded):
    store, call, login, _ = lesson
    initial, fields = room(lesson)
    staged = service.mutate(store, prepare(initial,**fields))
    key = staged["selected"]
    comparison = compare(call)
    _, consent = preview_for(call,comparison)
    call("fill",10,RULE,comparison,code=400,**{**consent,"accept_autosave":False})
    call("fill",10,RULE,comparison,code=400,**{**consent,"include_training":False})
    grant = call("fill",10,RULE,comparison,**consent)
    call("fill",10,RULE,comparison,code=400,**consent)
    if recorded:
        call("record",10,RULE,comparison,attempt=grant["attempt"],include_training=True)
    fresh = store.workspace.store(store.scope["business_id"],store.scope["id"])
    state = book.catalog(fresh, login["platform"], key)
    assert state["website"]["picks"][key]["state"] == ("filled" if recorded else "uncertain")
    with pytest.raises(ValueError):
        withdraw(fresh,state)
    store.put("content", {"title":"早茶","body":"周六早上九点开门，来试试新茶。","source_ids":[fields["source"]]})
    assert all("option" not in row for row in compare(call,11)["drafts"])
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
    assert not fresh.objects("content_release")


@pytest.mark.parametrize("change", ["source","login","freeze","delete","policy"])
def test_original_scope_and_source_must_still_match_at_the_final_grant(lesson,change):
    store, call, login, _ = lesson
    page, fields = room(lesson)
    staged = service.mutate(store,prepare(page,**fields))
    comparison = compare(call)
    _, consent = preview_for(call,comparison)

    def replace_source():
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.text','后来修改') WHERE id=?",(fields["source"],))

    def switch():
        login_status.observe(store,dict(login,account_id="other"))
        assert not book.catalog(store,login["platform"])["website"]["picks"]
        login_status.observe(store,login)

    def new_policy():
        version, policy = store.policy()
        store.configure({**policy,"goal":"另一个目标"},version)

    changes = {
        "source": replace_source, "login": switch, "policy": new_policy,
        "freeze": lambda: call("verify",11,sites.draft.OTHER,call(sample=11,rule=sites.draft.OTHER)),
        "delete": lambda: service.mutate(store,sites.request(staged,"delete",confirm=True)),
    }
    changes[change]()
    call("fill",10,RULE,comparison,code=400,**consent)
    current = book.catalog(store,login["platform"])
    if change == "delete":
        assert not current["website"]["picks"]
    else:
        assert current["website"]["picks"][staged["selected"]]["state"] == "stale"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone()


def test_generated_version_preserves_all_selected_sources_and_is_bound_to_exactly_one_version(lesson,monkeypatch):
    store, call, _, _ = lesson
    page, fields = room(lesson)
    monkeypatch.setattr(model,"generate",lambda *a,**k:{"versions":[{"title":"新茶","body":"本周六上午开门。"}]})
    first = service.mutate(store,sites.request(page,seed="介绍营业时间",sources=[fields["source"]]))
    assert not compare(call)["drafts"]
    staged = service.mutate(store, prepare(first,confirmed=True))
    edited = service.mutate(store,sites.request(staged,"edit",title="其他标题",body="其他正文"))
    assert edited["selected"] not in edited["website"]["picks"]
    assert [r["title"] for r in compare(call)["drafts"]] == ["新茶"]
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?",(fields["source"],))
    assert not compare(call)["drafts"]


def test_an_unverified_site_cannot_stage_a_training_version(lesson):
    store, _, _, _ = lesson
    current, fields = room(lesson, verified=False)
    with pytest.raises(ValueError):
        service.mutate(store,prepare(current,**fields))
    assert not store.objects("content")


def test_only_the_chosen_version_owns_the_receipt_when_a_second_work_has_identical_text(lesson):
    store, call, login, _ = lesson
    page, fields = room(lesson)
    first = service.mutate(store,prepare(page,**fields))
    old = first["selected"]
    comparison = compare(call)
    _, consent = preview_for(call, comparison)
    second = service.mutate(store,sites.request(first,"paste",title="早茶",body="周六早上九点开门，来试试新茶。",scene="日常记录"))
    current = service.mutate(store,prepare(second,**fields))
    other = current["selected"]
    assert other != old
    grant = call("fill",10,RULE,comparison,**consent)
    call("record",10,RULE,comparison,attempt=grant["attempt"],include_training=True)
    after = book.catalog(store,login["platform"],other)
    assert after["website"]["picks"][old]["state"] == "filled"
    assert after["website"]["picks"][other]["state"] == "duplicate"
    assert len(compare(call,11)["drafts"]) == 1
    withdrawn = withdraw(store,after)
    assert list(withdrawn["website"]["picks"]) == [old]
    with pytest.raises(DraftConflict):
        service.mutate(store,prepare(withdrawn,**fields))
    assert not store.objects("content") and not store.objects("content_release")


def test_transferring_business_keeps_only_a_duplicate_guard_and_never_exports_the_exercise(lesson,tmp_path):
    store, call, login, _ = lesson
    page, fields = room(lesson)
    staged = service.mutate(store,prepare(page,**fields))
    comparison = compare(call)
    preview, consent = preview_for(call,comparison)
    grant = call("fill",10,RULE,comparison,**consent)
    path = tmp_path / "writing-site.zip"
    portable.export_business(store.workspace, store.scope["business_id"], path)
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    raw = json.dumps(manifest,ensure_ascii=False)
    for private in (login["account_id"], login["platform"], staged["selected"], grant["attempt"],
                    preview["body"],preview["ticket"],consent["option"], "web_picks"):
        assert private not in raw
    hold, = manifest["topics"][0]["effects"]
    assert hold["operation"] == "draft_fill" and hold["state"] == "held"
    destination = Workspaces(tmp_path / "restored")
    portable.restore(destination,path)
    moved = destination.store(store.scope["business_id"],store.scope["id"])
    assert not moved.objects("writing_training")
    moved.put("content",dict(title=preview["title"],body=preview["body"],source_ids=[fields["source"]]))
    with moved.connection() as db:
        target = ("https://draft.example",web_automation.digest(login["account_id"]))
        item, = web_draft_transfer.summaries(db,target)
        assert item["transfer"] == "uncertain" and "option" not in item
        assert not db.execute("SELECT 1 FROM directory.web_draft_choices UNION ALL SELECT 1 FROM actions").fetchone()


def test_sensitive_training_work_never_appears_among_the_webpage_candidates(lesson):
    store, call, _, _ = lesson
    page, fields = room(lesson)
    sensitive = service.mutate(store,sites.request(page,"paste",title="调试内容",body="您的短信验证码 123456",scene="日常记录"))
    with pytest.raises(ValueError, match="敏感"):
        service.mutate(store,prepare(sensitive,**fields))
    assert not compare(call)["drafts"]
