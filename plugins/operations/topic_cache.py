"""Same-day exact-input topic reuse, independent of execution-batch idempotency."""
import hashlib

from .store import encoded


def fingerprint(day, version, instruction, data, analysis):
    lineage = {key: value for key, value in (analysis or {}).items() if key not in {'analytics_id', 'industry_id', 'generated_at'}}
    return hashlib.sha256(encoded({'day': day, 'version': version, 'instruction': instruction, 'input': data, 'analysis': lineage}).encode()).hexdigest()


def find(store, day, signature):
    return next((row for row in store.objects('brief', day)
                 if row.get('debug_id') in (None, getattr(store, 'debug_id', None))
                 and row.get('result', {}).get('input_signature') == signature), None)


def _assessment_key(day, version, lineage, analysis):
    from .creative_cards import PLAN

    # The first daily refill can ask for fewer titles than the manual plan already assessed.
    values = {k: v for k, v in lineage.items() if k != "requested_count"}
    values.setdefault("used_titles", [])
    return fingerprint(day, version, PLAN, values, analysis)


def _held(store, day, key):
    from .topics import catalog_snapshot
    from .topic_value import ready

    data, brief = catalog_snapshot(store, None, day)
    if (brief and brief["result"].get("assessment_key") == key and data["candidates"]
            and all(not ready(row["creative_brief"]) or row.get("manual_only") for row in data["candidates"])):
        return brief


def lookup(store, day, version, instruction, lineage, analysis, *, force):
    signature = fingerprint(day, version, instruction, lineage, analysis)
    key = _assessment_key(day, version, lineage, analysis) if "strategy" in lineage else None
    if force:
        return signature, key, None
    current = _held(store, day, key) if key and "requested_count" in lineage else None
    return signature, key, current or find(store, day, signature)


def reuse(store, row, day, signature):
    from .outcomes import StageSkipped
    from .research import proposals, save_brief
    count = len(proposals(row["result"]))
    if not count:
        raise StageSkipped('资料已整理，但没有符合主题的选题；可补充来源或手动指定题目')
    if row["result"].get("creative_stamp"):
        from .topics import catalog
        from .topic_value import summary
        current = catalog(store, day=day)
        if current["brief_id"] == row["id"] and current["candidates"]:
            # This path intentionally keeps the original brief ID and its user's selection.
            store.event("topics_reused", dict(day=day, brief_id=row["id"], reused_from=row["id"],
                        applied_signature=row["result"]["input_signature"], input_signature=signature))
            return "复用当前选题，" + summary(current["candidates"]) + "。未调用模型。"
    sources = [source for source in store.objects('source') if source['id'] in row['source_ids']]
    result = {**row['result'], 'reused_from': row['id'], 'input_signature': signature}
    identity = save_brief(store, day, result, sources, scope_topic=row['scope_topic'], version=row['version'])
    store.event('topics_reused', {'day': day, 'brief_id': identity, 'reused_from': row['id'], 'source_ids': row['source_ids']})
    return f"复用已完成选题 {count} 个；输入未变，本次未调用模型"


def guard(store, version):
    from .plan_controls import check_cancelled
    from .workspace_execution import check_running
    check_cancelled(store)
    check_running(store)
    store.renew()
    current, policy = store.policy()
    if current != version or not policy['enabled'] or policy['paused']:
        raise ValueError('选题期间规则变更或计划已暂停，未保存新结果')
