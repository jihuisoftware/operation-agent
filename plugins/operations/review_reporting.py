"""Count one current manuscript per result. Historical attempts and receipts stay separate."""
from collections import Counter
import json

from .content_release import load
from .publication_status import complete
from .revision_lineage import CURRENT


def _percent(n, total):
    return f"{n}/{total}（{100*n/total:.1f}%）" if total else "暂无样本"


def _outcome(review):
    if review.get('approved'):
        return 'approved'
    if review.get('outcome'):
        return review['outcome']
    if review.get('check_interrupted') or review.get('retry_pending'):
        return 'incomplete'
    reasons = str(review.get('reason')) + str((review.get('visual_feedback') or {}).get('reason'))
    if 'JSON' in reasons or '检查不可用' in reasons:
        return 'incomplete'
    return 'unclassified'


def _history(db, identities):
    first, interrupted = {}, set()
    for key, data in db.execute("""
        SELECT json_extract(data,'$.content_id'),data FROM events WHERE kind='automatic_content_review'
          AND json_extract(data,'$.content_id') IN (SELECT value FROM json_each(?)) ORDER BY id
    """, (json.dumps(identities),)):
        decision = json.loads(data)
        first.setdefault(key, decision.get('approved') is True)
        if _outcome(decision) == 'incomplete':
            interrupted.add(key)
    return first, interrupted


def _covers(db, identities):
    total, passed = Counter(), Counter()
    for raw, in db.execute("""
        SELECT json_extract(data,'$.rounds') FROM objects WHERE kind='designer_cover_job'
        AND json_extract(data,'$.automatic')=1 AND json_extract(data,'$.parent_job') IS NULL
        AND json_extract(data,'$.origin_id') IN (SELECT value FROM json_each(?))
    """, (json.dumps(identities),)):
        for row in json.loads(raw or '[]'):
            result = row['review'].get('pass')
            if type(result) is bool:
                template = row['design'].get('template', '')
                total[template] += 1
                passed[template] += int(result)
    names = dict(checklist='清单', comparison='对比', editorial='分析', spotlight='标题',
                 xiaohongshu='小红书', cartoon='卡通')
    return '、'.join(f"{names.get(key, '其他')} {passed[key]}/{count}" for key, count in total.most_common(6))


def _tokens(scope, db, passed):
    from .task_consumption import budget_receipts
    runs = {r['id'] for r in scope.runs if r['stage'] in ('content', 'content_repair')}
    calls = [json.loads(event['data']) for event in scope.events if event['kind'] == 'model_call']
    budgets = [row.get('budget_id') for row in calls if row.get('run_id') in runs]
    if not budgets or not passed:
        return []
    receipts = budget_receipts(scope.store, db, set(budgets))
    if None in budgets or any(not receipts.get(key) or receipts[key]['state'] != 'confirmed'
                              or receipts[key]['tokens'] is None for key in budgets):
        return ['部分写稿或修复用量未确认，暂不计算每篇通过稿的平均消耗。']
    total = sum(receipts[key]['tokens'] for key in set(budgets))
    return [f"当日写稿及修复共 {total:,} Token，按自动通过稿折算每篇约 {total / passed:,.0f} Token。"]


def _results(scope, db, articles):
    reviewed = {item['id']: item for item in articles if item.get('automatic_review')}
    if not reviewed:
        return []
    outcomes = Counter(_outcome(item['automatic_review']) for item in reviewed.values())
    accepted = {key for key, item in reviewed.items() if item['automatic_review'].get('approved')}
    first, interruptions = _history(db, list(reviewed))
    revised = {key for key, item in reviewed.items() if item.get('auto_revision_attempts')}
    published = {json.loads(row['data']).get('content', {}).get('id') for row in scope.actions
                 if row['kind'] == 'publish' and complete(row)}
    n = len(reviewed)
    rows = [f"按稿件统计，首次自动审核通过 {_percent(sum(first.values()), len(first))}，当前自动通过 {_percent(len(accepted), n)}。",
            f"当前待修改 {outcomes['revise']} 篇，检查未完成 {outcomes['incomplete']} 篇，"
            f"转人工或历史未分类 {outcomes['manual'] + outcomes['unclassified']} 篇。",
            f"发生过检查中断 {len(interruptions)} 篇，自动修订过的稿件最终通过 {_percent(len(revised & accepted), len(revised))}。",
            f"本批自动通过稿在当日确认发布 {_percent(len(accepted & published), len(accepted))}。跨日结果以发布记录为准。"]
    covers = _covers(db, list(reviewed))
    if covers:
        rows.append("封面候选通过数 / 有效检查数　" + covers)
    return rows + _tokens(scope, db, len(accepted))


def summary(scope):
    automatic = manual = pending = 0
    articles = scope.objects('content')
    with scope.store.connection() as db:
        current = {row[0] for row in db.execute(f"SELECT c.id FROM objects c WHERE c.kind='content' AND {CURRENT}")}
        articles = [item for item in articles if item['id'] in current]
        for content in articles:
            release = load(db, content['id'])
            if release and release['state'] != 'cancelled':
                automatic += release.get('reviewer') == 'automatic'
                manual += release.get('reviewer', 'human') == 'human'
            elif content.get('automatic_review'):
                automatic += bool(content['automatic_review'].get('approved'))
                pending += not content['automatic_review'].get('approved')
        lines = _results(scope, db, articles)
    return ['', f'内容审核：人工通过 {manual} 篇，自动通过 {automatic} 篇，尚未通过 {pending} 篇。审核通过不代表已经发布。', *lines, '']
