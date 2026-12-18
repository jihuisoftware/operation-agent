"""Render the same sample measures for the existing chart CSV and Markdown exports."""
from html import escape


def measures(sample, window):
    if not sample:
        return
    for key, label in (('current', '本期'), ('previous', '前期')):
        quality = sample[key]
        end = window['end' if key == 'current' else 'previous_end']
        for field, name, unit in (('effective', '有效资料', '篇'), ('sites', '有效来源站点', '个'),
                                  ('days', '有有效资料的天数', '天'), ('duplicate_pct', '重复率', '%'),
                                  ('effective_pct', '有效率', '%')):
            yield label + name, quality[field], unit, f"统计周期为 {quality['period_days']} 天", end
    for section, label in (('keywords', '关键词'), ('categories', '分类')):
        for row in sample[section]:
            name = f"{label} · {row['name']}"
            for field, title, unit in (('count', '本期篇数', '篇'), ('previous', '前期篇数', '篇'),
                                       ('share_pct', '本期占比', '%'), ('previous_share_pct', '前期占比', '%'),
                                       ('growth_pct', '篇数增幅', '%'), ('change_pp', '占比变化', '个百分点'),
                                       ('days', '本期出现天数', '天')):
                end = window['previous_end'] if field.startswith('previous') else window['end']
                yield name, row[field], unit, title, end
    for row in sample['sites']:
        name = f"站点 · {row['name']}"
        yield name, row['collected'], '篇', '有正文的采集资料', window['end']
        yield name, row['effective'], '篇', '去重且已整理的相关资料', window['end']
        yield name, row['effective_pct'], '%', '有效资料占采集资料的比例', window['end']


def markdown(sample):
    if not sample:
        return
    yield '## 采集样本质量'
    for key, label in (('current', '本期'), ('previous', '前期')):
        row = sample[key]
        notes = '。'.join(row['warnings'])
        yield (f"{label}有 {row['effective']} 篇有效资料，来自 {row['sites']} 个已知站点，"
               f"覆盖 {row['days']}/{row['period_days']} 天，有效率 {_pct(row['effective_pct'])}，"
               f"重复率 {_pct(row['duplicate_pct'])}。{notes}")
    for key, label in (('keywords', '关键词'), ('categories', '分类')):
        if not sample[key]:
            continue
        yield f"## {label}变化（各期占比按有效资料计算）"
        for row in sample[key]:
            delta = '不可比较' if row['change_pp'] is None else f"{row['change_pp']:+g} 个百分点"
            yield (f"- {_label(row)} · 前期 {row['previous']} 篇（{_pct(row['previous_share_pct'])}），"
                   f"本期 {row['count']} 篇（{_pct(row['share_pct'])}），占比变化 {delta}，"
                   f"篇数增幅 {_pct(row['growth_pct'])}，本期出现 {row['days']} 天")
    if sample['sites']:
        yield '## 本期来源质量'
        for row in sample['sites']:
            yield f"- {_label(row)} · 采集 {row['collected']} 篇，有效 {row['effective']} 篇，有效率 {_pct(row['effective_pct'])}"


def _label(row):
    return escape(row['name']) + ('（小样本）' if row['small_sample'] else '')


def _pct(value):
    return '不可比较' if value is None else f'{value:g}%'
