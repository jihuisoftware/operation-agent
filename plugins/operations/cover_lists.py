"""Use only complete, verbatim, consecutive manuscript headings as cover labels."""
import re

NUMBERS = dict(zip("一二三四五六七八九", range(1, 10)))
PROMISE = re.compile(r"(?<![\d一二三四五六七八九十])([一二三四五六七八九]|\d{1,2})\s*(?:项|步|个|件|道|条|格|点|招|种|大)")
ITEM = re.compile(r"^\s*(?:#{1,4}\s*)?[（(]?([一二三四五六七八九]|\d{1,2})[）)、.．:：]\s*(.+)$")
EXCERPT = re.compile(r"节选\s*([一二三四五六七八九]|\d+)\s*项")


def number(value):
    return int(value) if value.isdecimal() else NUMBERS[value]


def headings(title, body):
    expected = PROMISE.search(title)
    if not expected or not 3 <= number(expected[1]) <= 6:
        return []
    labels = []
    for line in body.splitlines():
        match = ITEM.match(line)
        if not match:
            continue
        label = re.split(r"[：:]", match[2], maxsplit=1)[0].strip(" *")
        if number(match[1]) != len(labels) + 1 or not 1 <= len(label) <= 12 or label in labels:
            return []
        labels.append(label)
    return labels if len(labels) == number(expected[1]) else []


def compatible(design, capacity):
    labels = design.get("keywords") or []
    if not labels:
        return True
    if not isinstance(labels, list) or len(labels) > capacity:
        return False
    if not all(isinstance(label, str) and 0 < len(label.strip()) <= 12 for label in labels):
        return False
    if len(set(labels)) != len(labels):
        return False
    copy = str(design.get("title", "")) + " " + str(design.get("subtitle", ""))
    excerpt = EXCERPT.search(copy)
    if excerpt:
        return number(excerpt[1]) == len(labels)
    return all(number(n) == len(labels) for n in PROMISE.findall(copy))



def discouraged(store, scope):
    """Use at most one substantive verdict per recent manuscript and layout in this account."""
    if not scope:
        return []
    from collections import Counter
    import json

    used, declined = Counter(), Counter()
    seen = set()
    from .training.memory import review_history_since
    with store.connection() as db:
        since = review_history_since(db, scope)
        if since is None:
            return []
        jobs = db.execute("""
            SELECT c.id, json_extract(j.data,'$.rounds')
              FROM objects j JOIN objects c ON c.id=json_extract(j.data,'$.origin_id')
             WHERE j.kind='designer_cover_job' AND c.kind='content'
               AND json_extract(j.data,'$.automatic')=1 AND json_extract(j.data,'$.parent_job') IS NULL
               AND json_extract(c.data,'$.writing_skill.scope')=?
               AND json_extract(c.data,'$.debug_id') IS NULL
               AND json_extract(j.data,'$.state') IN ('completed','failed') AND j.created > ?
             ORDER BY j.rowid DESC LIMIT 40
        """, (scope, since))
        for key, raw in jobs:
            for row in reversed(json.loads(raw or '[]')):
                template = row.get('design', {}).get('template')
                passed = row['review'].get('pass')
                if type(passed) is not bool or template not in ('checklist', 'comparison', 'editorial', 'spotlight'):
                    continue
                if (key, template) not in seen:
                    seen.add((key, template))
                    used[template] += 1
                    declined[template] += int(not passed)
    return [name for name in used if declined[name] >= 2 and declined[name] == used[name]]
