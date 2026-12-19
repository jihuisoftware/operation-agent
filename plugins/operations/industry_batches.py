"""Reuse stable evidence cohorts before spending calls on new or changed inputs."""
from contextlib import ExitStack, closing

from .industry_agent import analyze_turn, comparison_keys, comparisons_for_report, save_comparisons
from .industry_cache import projection, save, signature
from .agent_tools import AgentTools
from .writing_agent import TextSession
from .analysis_runs import guard
from .analytics import valid
from .model_errors import ModelServiceUnavailable

BATCH_SIZE = 20


def check_current(store, analytics, policy, day, version):
    guard(store, policy)
    if store.policy() != (version, policy) or not valid(store, analytics, policy, day):
        raise ValueError('分析配置或数据权限发生变化，本轮停止')


def _groups(groups):
    for visibility, rows in groups:
        for kind in ('source', 'business'):
            selected = [row for row in rows if ('organization_id' in row) == (kind == 'source')]
            if selected:
                yield visibility, kind, selected


def _prepare(store, policy, config, analytics, groups):
    from .industry_cache import context, migrate, reusable
    migrate(store, policy, config, analytics, groups)
    findings, covered, pending = [], [], []
    for visibility, rows in groups:
        key = context(policy, config, visibility, 'mixed', analytics)
        saved_findings, ids, _ = reusable(store, key, rows, analytics)
        findings.extend(saved_findings)
        covered.extend(ids)
    for visibility, kind, original_rows in _groups(groups):
        rows = [row for row in original_rows if row['id'] not in covered]
        key = context(policy, config, visibility, kind, analytics)
        saved_findings, ids, remaining = reusable(store, key, rows, analytics)
        findings.extend(saved_findings)
        covered.extend(ids)
        pending.extend((visibility, kind, key, remaining[start:start + BATCH_SIZE])
                       for start in range(0, len(remaining), BATCH_SIZE))
    return findings, covered, pending


def analyze_batches(store, policy, day, version, analytics, config, groups, budget):
    check_current(store, analytics, policy, day, version)
    findings, covered, pending = _prepare(store, policy, config, analytics, groups)
    keys = {scope: comparison_keys(policy, config, scope, analytics) for scope, _ in groups}
    rows = {scope: {row['id']: row for row in group} for scope, group in groups}
    total = sum(len(group) for _, group in groups)
    reused, calls, batches, errors = len(covered), 0, 0, []
    quick = bool((store.run_options or {}).get('quick'))
    maximum = min(budget, 1) if quick else budget
    with ExitStack() as stack:
        active = None
        for visibility, kind, key, batch in pending:
            if calls >= budget or batches >= maximum:
                break
            check_current(store, analytics, policy, day, version)
            if visibility != active:
                stack.close()
                access = AgentTools(store, policy, day, "industry_" + visibility, analytics=analytics)
                session = stack.enter_context(closing(TextSession(access)))
                active = visibility
            store.progress('正在分析新增或变化的行业证据', {'visibility': visibility, 'completed': len(covered), 'total': total, 'reused': reused})
            batches += 1
            calls += 1
            session.iterations = min(3, budget - calls + 1)
            try:
                validated, comparisons = analyze_turn(session, store, policy, day, analytics, config, visibility, kind, batch, findings)
            except (ValueError, TimeoutError, ModelServiceUnavailable) as exc:
                # A failed validation may already be present in the agent's history.
                active = None
                errors.append(str(exc))
                store.event('industry_analysis_error', {'day': day, 'error': str(exc), 'evidence_ids': [row['id'] for row in batch]})
                if isinstance(exc, ModelServiceUnavailable):
                    break
                continue
            finally:
                calls += session.followups
            check_current(store, analytics, policy, day, version)
            cached = save(store, key, batch, validated, analytics)
            projected, ids = projection(cached, {signature(row): row for row in batch}, analytics['window'])
            findings.extend(projected)
            covered.extend(ids)
            if comparisons:
                save_comparisons(store, keys[visibility], rows[visibility], comparisons, analytics)
    findings.extend(comparisons_for_report(store, keys, groups, set(covered), analytics))
    coverage = {'mode': 'sample' if quick else 'full', 'total': total, 'reused': reused,
                'newly_analyzed': len(covered) - reused, 'pending': total - len(covered),
                'new_batches': batches, 'max_new_batches': 1 if quick else None}
    return {'findings': findings, 'covered_ids': covered, 'errors': errors, 'model_calls': calls, 'reused': reused, 'coverage': coverage}
