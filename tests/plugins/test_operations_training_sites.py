"""Training targets are local, separate per site and login, and grant no website access."""
import json
import time
import uuid

import pytest

from plugins.operations import login_status, manual_platforms, model, writing_preferences
from plugins.operations.training import book, service
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_web_draft_lessons as draft

lesson = draft.lesson
RULE = dict(draft.RULE, path="learned", path_digest="e"*64, intent="article")
LIMITS = {"title": 18, "body": 640}


def teach(call, rule=RULE, limits=LIMITS, first=LIMITS):
    call("adopt", rule=rule, prior=call(rule=rule, field_limits=limits), field_limits=limits)
    for sample, observed in ((2,first), (3,limits)):
        check = call(sample=sample, rule=rule, field_limits=observed)
        call("verify", sample, rule, check, field_limits=observed)


def request(page, action="generate", **fields):
    return {"platform":page["platform"], "scope":page["scope"], "stamp":page["stamp"],
            "request_id":uuid.uuid4().hex, "action":action, "version_id":page["selected"], **fields}


def test_site_training_uses_verified_shape_and_stable_limits_without_exposing_identity(lesson, monkeypatch):
    store, call, login, _ = lesson
    site = login["platform"]
    assert "演示站" in book.catalog(store,"xiaohongshu")["platforms"][site]
    assert not book.catalog(store,site)["website"]["verified"]
    teach(call)
    prefs = writing_preferences.catalog(store,site)
    writing_preferences.update(store, {**prefs,"action":"save","values":{**prefs["values"],"notes":"先给具体日期"}})
    page = book.catalog(store,site)
    target = page["website"]
    assert target["verified"] and target["limits"] == LIMITS and target["purpose"] == "新建文章"
    assert target["origin"] == "https://draft.example"
    assert login["account_id"] not in json.dumps(page, ensure_ascii=False)
    calls = []

    def provider(_store, _policy, _day, _instruction, data, **options):
        assert options["manual"] and options["evidence_only"]
        calls.append(data)
        return {"versions":[{"title":"周六来喝茶", "body":"周六上午先泡春茶，下午再试乌龙。"}]}

    monkeypatch.setattr(model, "generate", provider)
    command = request(page, seed="写一份试饮说明")
    result = service.mutate(store, command)
    assert service.mutate(store, command)["selected"] == result["selected"]
    context, = calls
    assert context["写作目标"]["用途"] == "新建文章"
    assert context["写作目标"]["标题上限"] == 18 and context["写作目标"]["正文上限"] == 640
    assert context["writing_skill"]["notes"] == "先给具体日期"
    for private in (site, login["account_id"], "draft.example", RULE["path_digest"]):
        assert private not in str(context)
    assert not book.catalog(store,"xiaohongshu")["sessions"]
    assert not store.objects("content") and not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM commands "
                              "UNION ALL SELECT 1 FROM actions").fetchone()


def test_disagreeing_and_legacy_samples_never_establish_a_limit(lesson):
    store, call, login, _ = lesson
    site = login["platform"]
    teach(call, first=dict(LIMITS,body=1000))
    assert book.catalog(store,site)["website"]["limits"] == {"title":18,"body":-1}
    frozen = call("verify",4,draft.OTHER,call(sample=4, rule=draft.OTHER))
    assert not book.catalog(store,site)["website"]["verified"]
    replaced = call("adopt", 4, draft.OTHER, frozen)
    restored = call("restore", 4, draft.OTHER, replaced)
    assert not restored["can_compare"]
    for sample in (5,6):
        call("verify",sample,RULE,call(sample=sample,rule=RULE))
    assert book.catalog(store,site)["website"]["limits"] == {"title":-1,"body":-1}


def test_only_the_confirmed_limits_can_contribute_to_training(lesson):
    store, call, _, _ = lesson
    for bad in ({"title":0}, {"title":True,"body":100}, {"title":-5,"body":10}, "bad"):
        call(code=400, field_limits=bad)
    call(rule=dict(RULE, body="plaintext"), code=400, field_limits=LIMITS)
    preview = call(field_limits=LIMITS)
    call("adopt",prior=preview,field_limits=dict(LIMITS,body=1),code=400)
    call("adopt",prior=preview,code=400)
    assert not store.objects("writing_training")


def test_layout_freeze_during_generation_stops_the_result_and_leaves_preferences_untouched(lesson, monkeypatch):
    store, call, login, _ = lesson
    site = login["platform"]
    teach(call)
    original = writing_preferences.catalog(store, site)

    def freeze(*args, **kwargs):
        call("verify",4,draft.OTHER,call(sample=4, rule=draft.OTHER))
        return {"versions":[{"title":"已过期","body":"这份结果与当前编辑器不相符。"}]}

    monkeypatch.setattr(model,"generate",freeze)
    with pytest.raises(DraftConflict):
        service.mutate(store, request(book.catalog(store, site)))
    latest = book.catalog(store,site)
    assert latest["website"]["blocked"] and not latest["sessions"]
    with pytest.raises(DraftConflict):
        writing_preferences.update(store, {**original,"action":"save"})
    assert writing_preferences.catalog(store,site)["revision"] == original["revision"]


def test_training_scope_changes_on_switch_even_when_the_first_account_returns(lesson):
    store, _, login, _ = lesson
    site = login["platform"]
    original = book.catalog(store,site)
    first = service.mutate(store,request(original,"paste",title="第一位",body="原账号的稿件",scene="日常记录"))
    other = dict(login, account_id="colleague")
    login_status.observe(store,other)
    fresh = book.catalog(store,site)
    assert fresh["scope"] != first["scope"] and not fresh["sessions"]
    login_status.observe(store,login)
    with pytest.raises(DraftConflict):
        service.mutate(store,request(first,"favorite"))
    again = book.catalog(store,site)
    assert again["scope"] == first["scope"] and again["sessions"][0]["versions"][0]["body"] == "原账号的稿件"
    login_status.observe(store,login)
    assert book.catalog(store,site)["stamp"] == again["stamp"]


@pytest.mark.parametrize("change", ["expired","unknown","verification","logged_out","nickname","removed"])
def test_unavailable_manual_identity_never_inherits_the_last_persons_work(lesson, change):
    store, _, login, owner = lesson
    site = login["platform"]
    page = book.catalog(store,site)
    if change == "expired":
        with store.connection() as db:
            db.execute("""UPDATE directory.account_logins SET record=json_set(record,'$.checked',?)
                       WHERE platform=?""", (time.time()-901, site))
    elif change == "removed":
        manual_platforms.change(store.workspace, dict(owner,action="remove_platform",id=site))
    elif change == "nickname":
        login_status.observe(store,dict(login, account_id="web-nickname"))
    else:
        login_status.observe(store,dict(login, state=change,account_id=""))
    assert site not in book.catalog(store,"xiaohongshu")["platforms"]
    with pytest.raises(ValueError):
        book.catalog(store,site)
    with pytest.raises(ValueError):
        service.mutate(store,request(page,"paste",title="过期",body="无法保存",scene="日常记录"))
    assert not store.objects("writing_training")
