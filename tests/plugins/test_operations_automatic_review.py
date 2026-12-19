"""Automatic approval is revision-scoped and never processes historical/manual/debug drafts implicitly."""
from copy import deepcopy
from datetime import datetime, UTC, timedelta
import json

import pytest
from plugins.operations import review_policy, review_scores, automatic_review, automatic_schedule, content_release
from plugins.operations.store import encoded
from plugins.operations.content import check_content as check_actual_content
from tests.plugins.test_operations_content_review import manuscript as _manuscript, desktop


@pytest.fixture(name='manuscript')
def prepared_manuscript(tmp_path, monkeypatch):
    return _manuscript.__wrapped__(tmp_path, monkeypatch)


def replace_draft(store, draft):
    with store.connection() as db:
        db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(draft), draft['id']))


def configure(store, mode='score', threshold=85):
    return review_policy.update(store, {'mode': mode, 'threshold': threshold, 'expected_revision': review_policy.get(store)['revision']})


def good(kind, number=85):
    weights = review_scores.TEXT if kind == 'text' else review_scores.VISUAL
    return {'pass': True, 'issues': [], 'scores': dict.fromkeys(weights, number)}


@pytest.mark.parametrize('text,visual,expected', [(85,85,True),(84,100,False),(100,84,False),(None,100,False)])
def test_scores_are_bounded_and_neither_side_can_mask_the_other(text, visual, expected):
    approved, _, _ = review_scores.decide({'mode':'score','threshold':85}, good('text',text), good('visual',visual))
    assert approved is expected
    assert review_scores.decide({'mode':'automatic'}, {'pass':False}, good('visual'))[0] is False
    assert review_scores.score(good('text', float('nan')), 'text') is None


def test_policy_cas_preserves_operating_rules_and_old_drafts(manuscript):
    store, _, _, draft = manuscript
    before = store.policy()
    assert review_policy.get(store)['mode'] == 'manual'
    settings = configure(store)
    assert store.policy() == before
    with pytest.raises(ValueError, match='策略已变化'):
        review_policy.update(store, {'mode':'manual','threshold':85,'expected_revision':0})
    automatic_review.after_production(store, {'content_id':draft['id']})
    with store.connection() as db:
        assert content_release.load(db,draft['id']) is None
    assert settings['revision'] == 1


def test_explicit_recheck_schedules_once_and_cancellation_cannot_rearm(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    configure(store)
    monkeypatch.setattr('plugins.operations.content.check_content', lambda *a: good('text'))
    monkeypatch.setattr('plugins.operations.visual_review.for_content', lambda *a: good('visual'))
    body={'request_id':'one','content_revision':content_release.fingerprint(draft)}
    result=automatic_review.recheck(store,draft['id'],body)
    assert result['decision']['approved']
    assert result['release']['reviewer']=='automatic'
    release = result['release']
    assert datetime.fromisoformat(release['publish_at']) == datetime.fromisoformat(release['reviewed_at']) + timedelta(minutes=5)
    assert datetime.fromisoformat(result['release']['publish_at']) > datetime.now(UTC)
    assert automatic_review.recheck(store,draft['id'],body)==result
    content_release.cancel(store,draft['id'],result['release']['revision'])
    automatic_schedule.schedule_pending(store,datetime.now(UTC))
    with store.connection() as db:
        assert content_release.load(db,draft['id'])['state']=='cancelled'


def test_policy_change_revokes_automatic_not_human_and_keeps_legacy_authorization(manuscript, monkeypatch):
    store, policy, _, draft=manuscript
    settings=configure(store, 'automatic')
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:good('visual'))
    draft.update(review_policy_revision=settings['revision'])
    replace_draft(store,draft)
    automatic_review.after_production(store,{'content_id':draft['id']})
    with store.connection() as db:
        release=content_release.load(db,draft['id'])
    assert release['reviewer']=='automatic'
    store.execution_now=datetime.fromisoformat(release['publish_at'])+timedelta(seconds=1)
    action={'kind':'publish','content':content_release.manuscript(store,draft['id']),'account_id':'me','release_revision':release['revision']}
    with store.connection() as db:
        assert content_release.authorization(store,db,action,1,policy)
    configure(store,'manual')
    with store.connection() as db:
        assert content_release.load(db,draft['id'])['state']=='cancelled'
        assert not content_release.authorization(store,db,action,1,policy)
    human=content_release.review(store,draft['id'],{'expected_revision':release['revision']+1,'version':1,
      'content_revision':content_release.fingerprint(draft)})
    configure(store,'score',90)
    action.pop('release_revision');action['human_review']=human['revision'];store.execution_now=datetime.fromisoformat(human['publish_at'])+timedelta(seconds=1)
    with store.connection() as db:
        assert content_release.authorization(store,db,action,1,policy)


def test_debug_and_manual_drafts_never_implicitly_schedule(manuscript, monkeypatch):
    store, _, _, draft=manuscript
    cfg=configure(store,'automatic')
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:pytest.fail('must not call visual model'))
    draft.update(review_policy_revision=cfg['revision'],manual=True);replace_draft(store,draft)
    automatic_review.after_production(store,{'content_id':draft['id']})
    draft['manual']=False;replace_draft(store,draft);store.debug_id='debug:only-content'
    automatic_review.after_production(store,{'content_id':draft['id']})
    with store.connection() as db:
        assert content_release.load(db,draft['id']) is None


def test_score_failure_retains_text_and_returns_to_manual(manuscript, monkeypatch):
    store, _, _, draft=manuscript
    cfg=configure(store)
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:good('visual',100))
    decision=automatic_review.evaluate(store,draft,cfg)
    assert not decision['approved'] and '评分缺失' in decision['reason']
    assert content_release.manuscript(store,draft['id'])['body']==draft['body']


def test_due_automatic_release_uses_real_pipeline_without_human_flag(manuscript, monkeypatch):
    store, _policy, _, draft=manuscript
    configure(store,'automatic')
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:good('visual'))
    result=automatic_review.recheck(store,draft['id'],{'request_id':'due','content_revision':content_release.fingerprint(draft)})
    seen=desktop(store,monkeypatch)
    from plugins.operations.publication_plan import publish_due
    due=datetime.fromisoformat(result['release']['publish_at'])+timedelta(seconds=1)
    store.execution_now=due
    monkeypatch.setattr('plugins.operations.execution_preflight.verify_for_start',lambda *a:None)
    assert publish_due(store,due)
    assert len(seen)==1 and 'release_revision' in seen[0]['payload'] and 'human_review' not in seen[0]['payload']
    assert not publish_due(store,due)
    with pytest.raises(ValueError, match='发布动作'):
        automatic_review.require_manual(store,draft['id'],{'content_revision':content_release.fingerprint(draft)})


def test_manual_intervention_wins_over_late_model_result(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    cfg = configure(store, 'automatic')
    def image_review(*args):
        automatic_review.require_manual(store,draft['id'],{'content_revision':content_release.fingerprint(draft)})
        return good('visual')
    monkeypatch.setattr('plugins.operations.visual_review.for_content',image_review)
    with pytest.raises(ValueError, match='检查期间'):
        automatic_review.evaluate(store,draft,cfg)
    with store.connection() as db:
        assert content_release.load(db,draft['id']) is None


def calendar_slot(store,policy,now):
    from plugins.operations import account_calendar
    with store.connection() as db:
        return account_calendar.allocation(store,db,policy,now,{'content_id':'new','reviewed_at':now.isoformat()})[0]


def calendar_settings(store,slots,zone):
    from plugins.operations import account_calendar
    with store.connection() as db:
        current=account_calendar.settings(store,db,store.policy()[1])
        account=account_calendar.account_key(store,db)
    account_calendar.configure(store,{**current,'account':account,'timezone':zone,'slots':slots,'mode':'fixed'})


def test_next_slot_respects_timezone_existing_booking_and_capacity(manuscript):
    store, policy, _, draft = manuscript
    policy = deepcopy(policy)
    policy['timezone']='Asia/Shanghai'
    calendar_settings(store,['09:00','18:00'],'Asia/Shanghai')
    now=datetime(2026,1,1,0,30,tzinfo=UTC)
    assert calendar_slot(store,policy,now)=='2026-01-01T01:00:00+00:00'
    with store.connection() as db:
        booked={'content_id':draft['id'],'state':'scheduled','publish_at':'2026-01-01T01:00:00+00:00'}
        db.execute("INSERT INTO objects VALUES (?,'content_release',?,?)",('content-release:'+draft['id'],encoded(booked),now.isoformat()))
    assert calendar_slot(store,policy,now)=='2026-01-02T01:00:00+00:00'
    with pytest.raises(ValueError,match="固定发布时间"):
        calendar_settings(store,[],'Asia/Shanghai')
    from plugins.operations import account_calendar
    with store.connection() as db:
        saved=account_calendar.settings(store,db,policy)
        account=account_calendar.account_key(store,db)
    assert saved['slots']==['09:00','18:00']
    account_calendar.configure(store,{**saved,'account':account,'limit':0})
    assert calendar_slot(store,policy,now) is None


def test_production_failure_retains_a_manual_review_decision(manuscript, monkeypatch):
    store, policy, day, draft=manuscript
    cfg=configure(store,'automatic')
    draft.update(review_policy_revision=cfg['revision'],quality={'pass':False})
    replace_draft(store,draft)
    from plugins.operations.model_errors import ModelServiceUnavailable
    def fail(*args): raise ModelServiceUnavailable('模型超时')
    monkeypatch.setattr('plugins.operations.content_recovery.review',fail)
    result=automatic_review.finish_production(store,policy,day,1,draft,[],session=None)
    assert result['ready'] is False and '模型超时' in result['reason']
    assert not result['automatic_review']['approved']
    assert content_release.manuscript(store,draft['id'])['body']==draft['body']


@pytest.mark.parametrize("outcome", ["pass", "unavailable", "held", "changed", "reject"])
def test_daily_review_error_gets_one_idle_retry_without_bypassing_approval(manuscript, monkeypatch, outcome):
    from plugins.operations import content, runtime, daily_tasks
    from plugins.operations.model_errors import ModelOutputError
    from plugins.operations.store import Store

    store, policy, day, _ = manuscript
    configure(store, "automatic")
    with store.connection() as db:
        db.execute("DELETE FROM objects WHERE kind IN ('content', 'daily_draft')")
    calls = []

    def check(*args):
        calls.append(args[-2]["id"])
        if len(calls) == 1 or outcome == "unavailable":
            raise ModelOutputError("模型返回的JSON格式无效")
        return {"pass": False, "reason": "缺少依据"} if outcome == "reject" else good("text")

    monkeypatch.setattr("plugins.operations.content.check_content", check)
    monkeypatch.setattr("plugins.operations.visual_review.for_content", lambda *args: good("visual"))
    monkeypatch.setattr("plugins.operations.operator_plan.steps", lambda *args: ())
    store.daily_writing = True
    first = content.produce_content(store, policy, day, 1)
    draft = content_release.manuscript(store, first["content_id"])
    assert not first["automatic_review"]["approved"]
    assert [row["root"] for row in store.objects("daily_draft")] == [draft["id"]]
    if outcome == "held":
        automatic_review.require_manual(store, draft["id"], {"content_revision": content_release.fingerprint(draft)})
    elif outcome == "changed":
        store.configure({**policy, "style": "新的规则"}, 1)
    for clock in ("07:00", "10:00", "10:10"):
        runtime.tick(Store(store.path), datetime.fromisoformat(f"{day}T{clock}:00+08:00"), scheduled=True)
        if clock == "07:00":
            assert len(calls) == 1
    saved = content_release.manuscript(store, draft["id"])
    assert calls == [draft["id"]] * (1 if outcome in ("held", "changed") else 2)
    assert saved["automatic_review"]["approved"] is (outcome == "pass")
    assert len(store.objects("content_release")) == int(outcome == "pass")
    assert len(daily_tasks.manuscripts(store, day)[0]) == 1
    if outcome in ("pass", "reject"):
        assert not saved["review_pending"]
        assert saved["ready"] is (outcome == "pass")


def test_threshold_change_invalidates_waiting_decision_without_calling_model(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    cfg = configure(store, 'automatic')
    monkeypatch.setattr('plugins.operations.visual_review.for_content', lambda *a:good('visual'))
    decision = automatic_review.evaluate(store, draft, cfg)
    assert decision['approved']
    configure(store, 'score', 90)
    current = content_release.manuscript(store, draft['id'])
    assert current['automatic_review']['approved'] is False
    with store.connection() as db:
        assert not automatic_review.decision_current(db, current, decision)


def test_auto_authorization_rejects_edits_and_changed_operating_rules(manuscript, monkeypatch):
    store, policy, _, draft = manuscript
    cfg = configure(store, 'automatic')
    monkeypatch.setattr('plugins.operations.visual_review.for_content', lambda *a:good('visual'))
    decision = automatic_review.evaluate(store,draft,cfg)
    with store.connection() as db:
        current = content_release.manuscript(store,draft['id'])
        assert automatic_review.decision_current(db,current,decision)
        assert not automatic_review.decision_current(db,{**current,'body':'changed'},decision)
    store.configure({**policy,'style':'新要求'},1)
    assert automatic_schedule.schedule_one(store,draft['id']) is None


def test_real_new_ai_production_records_policy_and_auto_schedules(manuscript, monkeypatch):
    store, policy, day, _draft=manuscript
    cfg=configure(store,'automatic')
    # Isolated fixture clears its first manual draft so the production path creates a new manuscript.
    with store.connection() as db:
        db.execute("DELETE FROM objects WHERE kind='content'")
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:good('visual'))
    from plugins.operations.content import produce_content
    result=produce_content(store,policy,day,1)
    current=content_release.manuscript(store,result['content_id'])
    assert current['review_policy_revision']==cfg['revision']
    assert result['automatic_review']['approved']
    with store.connection() as db:
        assert content_release.load(db,result['content_id'])['reviewer']=='automatic'


def test_new_quality_failure_cannot_reuse_an_old_pass_for_auto_release(manuscript, monkeypatch):
    store, policy, day, draft=manuscript
    cfg=configure(store,'automatic')
    draft.update(review_policy_revision=cfg['revision'])
    replace_draft(store,draft)
    monkeypatch.setattr('plugins.operations.visual_review.for_content', lambda *a: good('visual'))
    assert automatic_review.evaluate(store, draft, cfg)['approved']
    def fail(*a): raise ValueError('达到每日或本轮模型调用额度')
    monkeypatch.setattr('plugins.operations.content_recovery.review',fail)
    monkeypatch.setattr('plugins.operations.visual_review.for_content',lambda *a:pytest.fail('no model call after budget failure'))
    result=automatic_review.finish_production(store,policy,day,1,draft,[],session=None)
    assert not result['automatic_review']['approved']
    automatic_schedule.schedule_pending(store, datetime.now(UTC))
    with store.connection() as db:
        assert content_release.load(db,draft['id']) is None


def test_readonly_verification_survives_expired_release_authorization(manuscript):
    from tests.plugins.test_operations_content_review import approve
    from plugins.operations.content import content_digest
    from plugins.operations.browser_evidence import record_step
    from plugins.operations.review_queue import request_check
    store, _, day, draft = manuscript
    due, _, release = approve(store, draft)
    store.execution_now = due
    action = {'kind': 'publish', 'account_id': 'me', 'target': content_digest(draft),
              'content': draft, 'release_revision': release['revision']}
    identity = store.reserve_action(action, release['version'], day)
    command = store.claim('desktop')
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.state','cancelled') WHERE id=?",
                   ('content-release:' + draft['id'],))
    store.acknowledge(command['id'],'desktop',{'state':'submitted','evidence':'已提交'})
    request_check(store,identity)
    verifying=store.claim('desktop')
    assert verifying['kind']=='verify'
    record_step(store,verifying['id'],'desktop',{'sequence':1,'phase':'started','name':'account'})
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM actions WHERE kind='publish'").fetchone()[0]==1


def test_nonexistent_dst_slot_is_skipped(manuscript):
    store, policy, _, _draft=manuscript
    policy=deepcopy(policy)
    policy.update(timezone='America/New_York')
    calendar_settings(store,['02:30'],'America/New_York')
    slot=calendar_slot(store,policy,datetime(2026,3,8,6,0,tzinfo=UTC))
    assert slot=='2026-03-09T06:30:00+00:00'


def test_visual_scores_reuse_same_input_but_not_changed_text(manuscript, monkeypatch):
    from plugins.operations import visual_review
    store, _, _, draft=manuscript
    configure(store,'score')
    calls=[]
    monkeypatch.setattr(visual_review,'inspect',lambda *a: calls.append(1) or good('visual'))
    # The generated single cover now has a scored receipt already.
    cached = visual_review.for_content(store,draft)
    assert not calls and cached['scores']['readability'] == 95
    changed = {**draft,'body':'变更后的内容'}
    visual_review.for_content(store,changed)
    configure(store,'score',90)
    visual_review.for_content(store,changed)
    assert calls==[1]
    visual_review.for_content(store,{**changed,'body':'再次变更后的内容'})
    assert calls==[1,1]


def test_existing_magazine_visual_review_is_reused_without_extra_model_call(manuscript, monkeypatch):
    from plugins.operations import visual_review, visual_plan
    store, _, _, draft=manuscript
    configure(store,'score')
    # A magazine has its own image sequence and therefore a separate fingerprint.
    from tests.plugins.operations_support import approved_image
    draft={**draft,'visual_set_id':'visual-test','asset_ids':[*draft['asset_ids'],approved_image(store)]}
    store.put('visual_set',{'state':'completed','policy_version':1,'input_signature':visual_plan.signature(draft),'review_version':'v2',
      'pages':[{'asset_id':i} for i in draft['asset_ids']], 'review':good('visual')},'visual-test')
    monkeypatch.setattr(visual_review,'inspect',lambda *a:pytest.fail('duplicate visual check'))
    assert visual_review.for_content(store,draft)==good('visual')


def test_threshold_only_change_reuses_text_check_without_model_call(manuscript, monkeypatch):
    store, policy, day, draft = manuscript
    configure(store, 'score')
    calls=[]
    monkeypatch.setattr('plugins.operations.content.generate',lambda *a, **kw:calls.append(1) or good('text'))
    first=check_actual_content(store,policy,day,1,draft,store.objects('source'))
    configure(store,'score',90)
    second=check_actual_content(store,policy,day,1,draft,store.objects('source'))
    assert first==second and calls==[1]
