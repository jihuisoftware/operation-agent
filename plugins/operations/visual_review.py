"""Actual visual inspection, separate from factual review of the page copy."""
import base64
import logging
from io import BytesIO

from PIL import Image

from .model_errors import ModelOutputError, TECHNICAL_ERRORS


def checked_review(result, count):
    from .cover_assessment import classify

    if not isinstance(result, dict) or type(result.get('pass')) is not bool:
        raise ModelOutputError('视觉检查未返回明确结论')
    unrelated = result.get('unrelated_pages', [])
    if not isinstance(unrelated, list) or any(
            type(page) is not int or not 1 <= page <= count for page in unrelated):
        raise ModelOutputError('视觉检查的无关配图页码无效')
    # Keep explicit blockers and promote risky advice even if the model marked it optional.
    try:
        issues, suggestions, _ = classify({'issues': [], 'suggestions': [], **result})
    except ValueError as exc:
        raise ModelOutputError(str(exc)) from exc
    result.pop('technical', None)
    return {**result, 'pass': result['pass'] and not (issues or unrelated),
            'issues': issues, 'suggestions': suggestions}


def inspect(store, record, *, manual=False):
    from .visual_sets import asset_bytes
    from .review_quality import generate
    from .policy import local_day
    pages = record['pages']
    sheet = Image.new('RGB', (1080, 720 * ((len(record['pages']) + 1) // 2)), 'white')
    for index, page in enumerate(record['pages']):
        with Image.open(BytesIO(asset_bytes(store, page['asset_id']))) as image:
            if len(pages) == 1:
                sheet = image.convert('RGB')
                sheet.thumbnail((1080, 1440))
                break
            image.thumbnail((540, 720))
            sheet.paste(image, ((index % 2) * 540, (index // 2) * 720))
    output = BytesIO()
    sheet.save(output, format='JPEG', quality=88)
    uri = 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode()
    _, policy = store.policy()
    from .review_scores import instruction
    from .review_quality import verified_visual
    day = local_day(policy)

    def request(note):
        return generate(store, policy, day,
            '检查实际组图的视觉质量。目标为清爽杂志与信息图：封面缩略图主题清楚，中文无裁切遮挡，层次清晰，'
            '各页有明确重点和统一风格，插画与主题相关且没有伪造文字、界面或水印；避免大面积无意义空白与拥挤小字。'
            '按实际页数逐页检查，单张封面无需组图，拼图末尾未使用的空格不算缺页。'
            '返回 {"pass":true或false,"reason":"说明","issues":["必须修复的页码与问题"],'
            '"suggestions":["可选优化"],"unrelated_pages":[]}。'
            'unrelated_pages 仅列出与主题明确无关的图片页码，使用整数，封面为第1页。无关配图、文字裁切和严重可读性问题必须拦截。'
            '轻微留白等可选调整只放入 suggestions。通过时 issues 和 unrelated_pages 都必须为空数组。'
            '只根据实图判断视觉质量，不验证事实来源。逐页列全问题。若有 previous_issues，在 reason 中按序简述旧问题解决情况，'
            '仅将仍存在和新增的问题列入 issues。页码按本次实图重新确定，禁止沿用旧页码。' + instruction('visual') + note,
            {'pages': record['plan']['pages'], 'image_count': len(pages), 'reading_order': '从左到右，从上到下',
             **({'previous_issues': record['previous_issues']} if record.get('previous_issues') else {})},
            image_parts=[{'type': 'image_url', 'image_url': {'url': uri}}], manual=manual or getattr(store, 'visual_manual', False))
    try:
        return verified_visual(store, policy, day, 'visual', request, lambda raw: checked_review(raw, len(pages)))
    except Exception as exc:
        logging.getLogger(__name__).exception('Visual production interrupted')
        return {'pass': None, 'reason': '视觉检查不可用，需要人工核对：' + str(exc), 'issues': [],
                'technical': isinstance(exc, TECHNICAL_ERRORS), 'attempts': getattr(exc, 'review_attempts', 1)}


def signature(ids):
    import hashlib
    from .store import encoded
    from .model_fingerprint import fingerprint as digest
    return hashlib.sha256(encoded(['magazine-review-scores-v2', digest('vision'),ids]).encode()).hexdigest()


def record_result(store, record):
    from .policy import now_iso
    from .operator_memory import remember
    review = record['review']
    if type(review.get('pass')) is bool and review.get('reason'):
        remember(store, '视觉风格', review['reason'], [{'id':record['id'],'title':'实图评审'}],
                 assets=[page['asset_id'] for page in record['pages']])
    store.put('visual_review', {'signature': signature([page['asset_id'] for page in record['pages']]),
              'result': record['review'], 'at': now_iso(), 'visual_set_id': record['id']})


def for_assets(store, ids):
    import json
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='visual_review' AND json_extract(data,'$.signature')=? ORDER BY created DESC,id DESC LIMIT 1", (signature(ids),)).fetchone()
    return json.loads(row[0])['result'] if row else {'pass': None, 'reason': '当前图片组合尚未完成视觉检查', 'issues': []}


def for_content(store, content):
    import hashlib
    from .content_release import fingerprint
    from .store import encoded
    from .review_policy import get
    from .review_scores import score, VERSION
    version, _ = store.policy()
    key = hashlib.sha256(encoded([fingerprint(content), version, VERSION]).encode()).hexdigest()
    require_score = get(store)['mode'] == 'score'
    def usable(value):
        return type(value.get('pass')) is bool and (not require_score or score(value, 'visual') is not None)
    from .model_fingerprint import fingerprint as digest
    route=digest('vision')
    cached = next((r['result'] for r in store.objects('automatic_visual_review') if r['signature'] == key and r.get('route')==route), {})
    if usable(cached):
        return cached
    record = matching_visual_set(store, content, version)
    if record and record.get('review_route',route)==route and record.get('review_version') == 'v2' and usable(record.get('review') or {}):
        result = record['review']
    else:
        record = {'pages': [{'asset_id': identity} for identity in content['asset_ids']],
                  'previous_issues': (content.get('previous_issues') or {}).get('visual'),
                  'plan': {'pages': [{'title': content['title'], 'body': content['body']}]}}
        result = inspect(store, record)
    store.put('automatic_visual_review', {'signature': key, 'result': result,'route':route})
    return result


def matching_visual_set(store, content, version):
    import json
    from .visual_plan import signature as content_signature
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='visual_set' AND id=?", (content.get('visual_set_id'),)).fetchone()
    record = json.loads(row[0]) if row else {}
    if (record.get('state') == 'completed' and record.get('policy_version') == version
            and record.get('input_signature') == content_signature(content)
            and [page.get('asset_id') for page in record.get('pages', [])] == content['asset_ids']):
        return record
    return None

def evidence(db, decision):
    import hashlib
    import json
    from .store import encoded
    key = hashlib.sha256(encoded([decision['content_revision'], decision.get('operating_version'),
                                  decision.get('rubric')]).encode()).hexdigest()
    row = db.execute("SELECT data FROM objects WHERE kind='automatic_visual_review' AND json_extract(data,'$.signature')=? ORDER BY rowid DESC LIMIT 1", (key,)).fetchone()
    return json.loads(row[0]).get('result') if row else None

def remember_cover(db, draft, version, candidate):
    from .content_release import fingerprint
    from .policy import now_iso
    from .review_scores import VERSION
    from .store import encoded
    import hashlib
    key = hashlib.sha256(encoded([fingerprint(draft), version, VERSION]).encode()).hexdigest()
    from .model_fingerprint import fingerprint as digest
    value = {'signature': key, 'result': candidate['review'],'route':candidate.get('review_route') or digest('vision')}
    db.execute('INSERT OR IGNORE INTO objects VALUES (?,?,?,?)',
               ('cover-review:' + key, 'automatic_visual_review', encoded(value), now_iso()))
