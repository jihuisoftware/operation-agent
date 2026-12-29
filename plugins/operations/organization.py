"""Incremental, source-bound classification; original documents remain canonical."""
import hashlib
from collections import deque

from .model import generate
from .model_budget import remaining_calls
from .model_errors import ModelServiceUnavailable
from .outcomes import StageSkipped
from .policy import now_iso
from .source_library import available_sources, pins
from . import organization_reuse
from .source_documents import requires_repair
from .store import encoded

CATEGORIES = ('方法教程', '案例经验', '行业动态', '数据研究', '用户需求', '产品资料', '其他')


INSTRUCTION = (
    '逐条整理并归类资料，不生成选题或文章。每个 source_id 必须且仅返回一条。'
    '将 sources 中每条的 id 原样复制到 source_id，必须覆盖 expected_source_ids；不要合并多条来源。'
    '返回 {"items":[{"source_id":"","category":"分类","relevant":true,"summary":"摘要",'
    '"facts":["原文事实陈述"],"opinions":["作者观点"],"uncertainties":["待核实或适用限制"],"keywords":["关键词"]}]}。'
    '整理结果使用简体中文；外文保留产品名、技术缩写、版本、数字、单位和原文适用条件。'
    '只使用提供的正文；事实陈述不等于已独立核实。事实、观点不得混用，资料不足必须写明。'
    '每类提取最多3条、每条不超过60字，摘要不超过120字；无关资料标记 relevant=false。图片没有进行视觉分析。'
    'text_truncated=true 表示采集不完整；缺失是读取范围限制，不能据此声称原文没有该内容。'
)


def material_id(policy, source):
    evidence = [source.get('original_topic_label', source.get('scope_topic', policy['topic'])), source['id'], source['text'], source.get('url'), source.get('title'), source.get('published_at')]
    if source.get('organization_protocol'):
        evidence.extend((source['organization_protocol'], source.get('author'), source.get('text_revision')))
    if source.get('document_version') or source.get('truncated') or len(source['text']) > 6000:
        evidence.append('complete-document-v2')
    identity = 'organized:' + hashlib.sha256(encoded(evidence).encode()).hexdigest()
    # Existing reports and drafts refer to the signature from before image URLs were removed.
    alias = source.get('image_migration_signature')
    return alias['original'] if alias and alias['localized'] == identity else identity


def materials(store, policy, day, *, include_history=False):
    sources = available_sources(store, policy, day, include_history=include_history)
    return _pairs(store, policy, sources)


def _work_sources(store, policy, day):
    from .agent_evidence import visible_source

    sources = available_sources(store, policy, day, include_history=True)
    debug_id = getattr(store, 'debug_id', None)
    allowed = [s for s in sources if visible_source(s, debug_id)]
    # An older public article cannot stand in for today's withdrawn revision.
    if any(s.get('day') == day for s in sources) and not any(s.get('day') == day for s in allowed):
        raise ValueError('本次来源不可用，请核对公开范围、撤回状态和调试批次')
    return allowed


def _pairs(store, policy, sources):
    cached = {r['id']: r for r in store.objects('organized_source') if r['scope_topic'] == policy['topic']}
    # A removed classification must not be queued again on each automatic pass.
    with store.connection() as db:
        hidden={r[0] for r in db.execute("SELECT id FROM objects WHERE kind IN ('recycled_organized_source','removed_material')")}
    pairs=[]
    for source in sources:
        if requires_repair(source):
            pairs.append((source,None))
            continue
        key=material_id(policy,source)
        if key not in hidden:
            pairs.append((source,cached.get(key)))
    return pairs


def _batch(store, policy, day, version, sources, *, retry=False):
    from .organization_segments import request_data
    from .organization_formats import request_rows
    plan = organization_reuse.SourcePlan(store, policy, version, sources)
    with store.connection() as db:
        db.execute('BEGIN')
        plan.begin(db)
    rows = request_rows(store, policy, day, INSTRUCTION, request_data(policy, sources), sources, phase='sources', retry=retry)
    requested = [s['id'] for s in sources]
    save_rows(store, policy, day, version, sources, rows, plan=plan)
    returned = {row['source_id'] for row in rows}
    missing = [source for source in sources if source['id'] not in returned]
    store.event('organization_batch', {'day': day, 'requested': requested, 'returned': len(rows),
                'missing': [source['id'] for source in missing], 'retry': retry})
    return missing


def save_rows(store, policy, day, version, sources, rows, *, plan, segments_total=1, reuse_metrics=None):
    if store.policy() != (version, policy):
        raise ValueError('整理期间规则已变更，未保存本批结果')
    by_id = {source['id']: source for source in sources}
    for row in rows:
        source = by_id[row['source_id']]
        identity = material_id(policy, source)
        store.put('organized_source', {**row, 'day': day, 'scope_topic': policy['topic'], 'version': version,
                  'created': now_iso(), 'source_signature': identity, 'reuse_signature': organization_reuse.signature(policy, source), 'text_truncated': bool(source.get('truncated')),
                  'source_revision': source.get('text_revision'),
                  'coverage': {'complete': not source.get('truncated', False), 'segments_total': segments_total,
                               'segments_completed': segments_total,
                               **(reuse_metrics or {})}}, identity,
                  organization_plan=plan)


def _run_batches(store, policy, day, version, pairs, pending, budget):
    from .organization_segments import batches, fits, organize_long
    queue = deque((batch, False) for batch in batches(policy, pending))
    added, calls, failure, limited = 0, 0, '', False
    reused = {"reused_batches": 0, "reused_segments": 0}
    while queue and calls < budget:
        batch, retry = queue.popleft()
        store.progress('正在补试缺失来源' if retry else '正在整理来源',
                       {'completed': len(pairs) - len(pending) + added, 'total': len(pairs), 'batch_size': len(batch)})
        try:
            if len(batch) == 1 and not fits(policy, batch):
                done, used, metrics = organize_long(store, policy, day, version, batch[0], budget - calls)
                for key, value in metrics.items():
                    reused[key] += value
                calls += used
                added += int(done)
                limited = limited or (not done and calls >= budget)
                continue
            missing = _batch(store, policy, day, version, batch, retry=retry)
        except ModelServiceUnavailable as exc:
            failure = str(exc)
            break
        calls += 1
        added += len(batch) - len(missing)
        if not retry:
            for source in reversed(missing):
                queue.appendleft(([source], True))
    return added, bool(queue) or limited, failure, reused


def organize(store, policy, day, version):
    from .source_documents import repair_sources
    selected = pins(store, policy['topic'])
    def priority(source):
        return (source['id'] not in selected, source.get('day') != day,
                source.get('collected_at') or source.get('day', ''), source['id'])
    repair_sources(store, policy, day, sorted(_work_sources(store, policy, day), key=priority))
    pairs = _pairs(store, policy, _work_sources(store, policy, day))
    if not pairs:
        raise StageSkipped('没有可整理的来源，请先执行信息采集或选择历史素材')
    pending = [s for s, row in pairs if row is None and not requires_repair(s)]
    pending.sort(key=priority)
    pending, reused = organization_reuse.bind(store, policy, day, version, pending)
    # Leave the configured downstream modules a chance to consume the partial collection.
    reserved = sum(cost for stage, cost in (('industry', 2), ('topics', 1), ('content', 2), ('publish', 1)) if policy['modules'][stage])
    batches = max(0, remaining_calls(store, policy, day) - reserved)
    added, budget_exhausted, failure, segment_reuse = _run_batches(store, policy, day, version, pairs, pending, batches)
    current = _pairs(store, policy, _work_sources(store, policy, day))
    result = {'total': len(current), 'added': added, 'reused': reused, **segment_reuse,
              'awaiting_document': sum(requires_repair(source) for source, row in current if row is None), 'organized': sum(row is not None for _, row in current),
              'usable': sum(bool(row and row['relevant']) for _, row in current), 'pending': sum(row is None for _, row in current)}
    result['format_adjusted'] = sum(bool(row and row.get('format_warnings')) for _, row in current)
    result['format_incomplete'] = sum(bool(row and row.get('format_incomplete')) for _, row in current)
    remaining = ('本轮模型额度已用完或已为后续步骤预留，下次从未整理资料继续。' if budget_exhausted
                 else '部分来源未返回有效整理结果或格式无法兼容，已单独跳过；有效结果已保存，剩余来源下次继续。')
    incomplete = sum(requires_repair(source) for source, row in current if row is None)
    if incomplete:
        remaining += f'{incomplete} 条原文仍不完整，将按采集额度补读；未用截断内容生成完整结论。'
    remaining = failure or remaining
    result['detail'] = (f"模型新整理 {added} 条，复用整理 {reused} 条；已整理 {result['organized']}/{result['total']} 条，相关资料 {result['usable']} 条，"
                        f"待整理 {result['pending']} 条。" + (remaining if result['pending'] else ''))
    if result['reused_segments']:
        result['detail'] += f" 长文更新复用 {result['reused_batches']} 批共 {result['reused_segments']} 段，整篇已合并。"
    if result['format_adjusted']:
        result['detail'] += f"有效资料中 {result['format_adjusted']} 条已做格式兼容，其中 {result['format_incomplete']} 条跳过了部分字段，限制已写入资料依据。"
    store.put('organization', {**result, 'day': day, 'scope_topic': policy['topic'], 'version': version, 'created': now_iso(),
                               **({'debug_id': store.debug_id} if getattr(store, 'debug_id', None) else {})})
    return result


def usable_for_writing(db, store, policy, item):
    """Check the exact public document and classification before handing it to either agent."""
    from .agent_evidence import source_in

    try:
        source = source_in(db, policy, item, debug_id=getattr(store, "debug_id", None))
    except ValueError:
        return False
    return not requires_repair(source) and bool(db.execute(
        """SELECT 1 FROM objects WHERE id=? AND kind='organized_source'
           AND json_extract(data,'$.scope_topic') COLLATE ops_topic=?
           AND json_extract(data,'$.relevant')=1""",
        (item["organization_id"], policy["topic"]),
    ).fetchone())


def production_evidence(store, policy, day, preferred_ids=()):
    pairs = [(source, row) for source, row in materials(store, policy, day) if row and row['relevant']]
    studies = {}
    if policy.get("modules", {}).get("peer_study"):
        from .peer_study import insights
        studies = insights(store, policy, day)
    history = set(preferred_ids) | {item["source_id"] for item in studies.values()}
    pairs.extend(_analysis_history(store, policy, history, {s['id'] for s, _ in pairs}))
    if policy.get("modules", {}).get("peer_study") and not policy["modules"].get("research"):
        pairs = [(s, row) for s, row in pairs if row["id"] in studies]
        if not pairs:
            from .peer_study import missing_reason
            raise StageSkipped(missing_reason(store, policy, day))
    pairs.sort(key=lambda pair: pair[1]["id"] not in studies)
    selected = []
    with store.connection() as db:
        db.execute("BEGIN")
        for source, row in sorted(pairs, key=lambda pair: pair[0]['id'] not in preferred_ids):
            item = {"id": source["id"], "organization_id": row["id"]}
            if usable_for_writing(db, store, policy, item):
                selected.append((source, row))
                if len(selected) == 40:
                    break
    if pairs and not selected:
        raise StageSkipped("本轮没有可读取的公开资料，请检查来源是否已撤回或仅限其他调试任务")
    if not selected:
        raise StageSkipped('没有当前主题可用的整理资料，请先执行“资料整理与归类”；不会直接用未整理原文生产')
    sources, evidence = [], []
    for source, row in selected:
        sources.append(source)
        evidence.append({**{k: source.get(k) for k in ('id', 'title', 'url', 'day', 'published_at', 'collected_at', 'images')},
                         **{k: row[k] for k in ('summary', 'category', 'facts', 'opinions', 'uncertainties', 'keywords')},
                         **({'peer_study': studies[row['id']]} if row['id'] in studies else {}),
                         'organization_id': row['id'], 'text_truncated': row['text_truncated']})
    return sources, evidence


def _analysis_history(store, policy, preferred_ids, existing):
    # An analysis explicitly scopes historical evidence; it need not be manually pinned again.
    if not preferred_ids:
        return []
    cached = {r['id']: r for r in store.objects('organized_source') if r['scope_topic'] == policy['topic']}
    pairs = []
    for source in store.objects('source'):
        if source['id'] not in preferred_ids or source['id'] in existing or source.get('scope_topic') != policy['topic'] or not source.get('text') or requires_repair(source):
            continue
        row = cached.get(material_id(policy, source))
        if row and row['relevant']:
            pairs.append((source, row))
    return pairs
