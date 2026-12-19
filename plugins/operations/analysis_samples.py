"""Descriptive measures of the collected sample, separated by collection period."""
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlsplit

from .business_validation import fingerprint

SMALL_SAMPLE = 5


def percent(value, total):
    return round(100 * value / total, 2) if total else None


class Sample:
    def __init__(self):
        self.counts = Counter()
        self.hosts = defaultdict(Counter)
        self.seen = set()
        self.daily = Counter()
        self.days = set()
        self.categories = Counter()
        self.keywords = Counter()
        self.term_days = defaultdict(set)

    def record(self, source, organized):
        """Count a collected row and return its fingerprint only for eligible evidence."""
        if not source.get('text'):
            return None
        host = urlsplit(source.get('url', '')).hostname or '未知'
        site = self.hosts[host]
        self.counts['collected'] += 1
        site['collected'] += 1
        digest = fingerprint(source['text'])
        if digest in self.seen:
            return None
        self.seen.add(digest)
        self.counts['read'] += 1
        site['read'] += 1
        day = source['day']
        self.daily[day] += 1
        if not organized:
            return None
        self.counts['organized'] += 1
        site['organized'] += 1
        if not organized['relevant']:
            return None
        self.counts['effective'] += 1
        site['effective'] += 1
        self.days.add(day)
        for dimension, terms in (('categories', [organized['category']]), ('keywords', set(organized['keywords']))):
            getattr(self, dimension).update(terms)
            for term in terms:
                self.term_days[dimension, term].add(day)
        return digest

    def quality(self, length):
        counts = self.counts
        valid = counts['effective']
        sites = sum(bool(c['effective']) for name, c in self.hosts.items() if name != '未知')
        notes = []
        if not valid:
            notes.append('没有有效资料，无法判断热度')
        elif valid < SMALL_SAMPLE:
            notes.append(f'有效资料不足 {SMALL_SAMPLE} 篇，变化容易受单篇影响')
        if valid and sites < 2:
            notes.append('有效资料来自不足两个已知站点')
        if len(self.days) < length:
            notes.append(f'有 {length - len(self.days)} 天没有有效资料')
        if counts['organized'] < counts['read']:
            notes.append(f'有 {counts["read"] - counts["organized"]} 篇去重资料尚未整理')
        return {'effective': valid, 'sites': sites, 'days': len(self.days), 'period_days': length,
                'effective_pct': percent(valid, counts['collected']),
                'duplicate_pct': percent(counts['collected'] - counts['read'], counts['collected']),
                'warnings': notes}

    def site_rows(self):
        for name, counts in sorted(self.hosts.items(), key=lambda item: (-item[1]['collected'], item[0])):
            yield {'name': name, 'small_sample': counts['collected'] < SMALL_SAMPLE,
                   **{key: counts[key] for key in ('collected', 'read', 'organized', 'effective')},
                   'effective_pct': percent(counts['effective'], counts['collected'])}


def _changes(current, previous, dimension):
    now, before = getattr(current, dimension), getattr(previous, dimension)
    total, base = current.counts['effective'], previous.counts['effective']
    rows = []
    for name in now.keys() | before.keys():
        count, old = now[name], before[name]
        comparable = bool(base and total)
        status = 'unavailable'
        if comparable:
            status = 'continuing' if count and old else ('new' if count else 'absent')
        rows.append({'name': name, 'count': count, 'previous': old, 'status': status,
                     'days': len(current.term_days.get((dimension, name), ())),
                     'small_sample': any(0 < n < SMALL_SAMPLE for n in (count, old)),
                     'share_pct': percent(count, total), 'previous_share_pct': percent(old, base),
                     'growth_pct': percent(count - old, old) if comparable else None,
                     'change_pp': percent(count * base - old * total, base * total)})
    rows.sort(key=lambda r: (-abs(r['change_pp'] or 0), -max(r['count'], r['previous']), r['name']))
    return rows


def comparison(current, previous, window):
    length = (date.fromisoformat(window['end']) - date.fromisoformat(window['start'])).days + 1
    return {'current': current.quality(length), 'previous': previous.quality(length),
            'keywords': _changes(current, previous, 'keywords'),
            'categories': _changes(current, previous, 'categories'), 'sites': list(current.site_rows())}


def agent_context(analytics):
    from .model_inputs import pack

    sample = analytics.get('sources', {}).get('sample')
    if not sample:
        return None
    return {'window': analytics['window'], 'current': sample['current'], 'previous': sample['previous'],
            'keywords': pack(sample['keywords'][:10], 10, 3200),
            'categories': pack(sample['categories'][:6], 6, 1800),
            'sites': pack(sample['sites'][:8], 8, 1600)}
