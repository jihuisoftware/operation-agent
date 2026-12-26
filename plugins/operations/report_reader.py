"""Read one operating-day snapshot and lightweight versions within its topic ledger."""
from datetime import UTC, datetime
import json
import re

from .daily_receipts import markdown
from .policy import local_day

DAY = "json_extract(data,'$.day')"
KIND = """CASE WHEN json_extract(data,'$.debug_id') IS NOT NULL OR json_extract(data,'$.manual_run_id') LIKE 'debug:%' OR id LIKE '%:manual:debug:%' THEN 'debug'
          WHEN json_extract(data,'$.manual_run_id') IS NOT NULL OR id LIKE '%:manual:%' THEN 'manual'
          ELSE 'daily' END"""


def snapshot_headline(headline, drafts, text):
    if headline:
        return headline
    parts = [f'完成 {drafts} 篇新稿'] if drafts is not None else []
    # Older snapshots already saved this line, even without structured daily progress.
    published = re.search(r'^平台已发布 (\d+) 篇，其中图文一致性待核对 (\d+) 篇', text or '', re.MULTILINE)
    if published:
        parts.append(published.group(0))
    return '，'.join(parts)


def latest_daily(db, day):
    row = db.execute(f"""SELECT id,created,{DAY} AS day,json_extract(data,'$.headline') AS headline,
                      json_extract(data,'$.completed_drafts') AS drafts,json_extract(data,'$.markdown') AS text
                      FROM objects WHERE rowid=(SELECT rowid FROM objects WHERE kind='report' AND {KIND}='daily'
                      AND {DAY}<=? ORDER BY {DAY} DESC,created DESC,rowid DESC LIMIT 1)""", (day,)).fetchone()
    if row:
        return {'id': row['id'], 'day': row['day'], 'created': row['created'],
                'headline': snapshot_headline(row['headline'], row['drafts'], row['text'])}


def reader(store, *, day='', record=''):
    from . import daily_close
    today = local_day(store.policy()[1])
    with store.connection() as db:
        db.execute('BEGIN')
        days = [r[0] for r in db.execute(f"SELECT DISTINCT {DAY} FROM objects WHERE kind='report' ORDER BY 1 DESC") if r[0]]
        if record:
            match = db.execute(f"SELECT {DAY} FROM objects WHERE kind='report' AND id=?", (record,)).fetchone()
            if not match:
                raise KeyError('当前主题没有这份日报')
            day = match[0]
        elif not day and days:
            latest = latest_daily(db, today)
            day = latest['day'] if latest else days[0]
        versions = [dict(row) for row in db.execute(f"""SELECT id,created,{KIND} AS kind,
                    json_extract(data,'$.phase') AS phase,json_extract(data,'$.resume_attempt') AS attempt
                    FROM objects WHERE kind='report' AND {DAY}=? ORDER BY {KIND}='daily' DESC,created DESC,rowid DESC""", (day,))]
        report = None
        if versions:
            row = db.execute("SELECT * FROM objects WHERE kind='report' AND id=?", (record or versions[0]['id'],)).fetchone()
            report = {**json.loads(row['data']), 'id': row['id'], 'created': row['created']}
            report['headline'] = snapshot_headline(report.get('headline'), report.get('completed_drafts'), report['markdown'])
            if 'effect_review' not in report and '- 可比较数据不足，不推断优劣' in report['markdown'].splitlines():
                report['effect_review'] = {'suggestions': [], 'reason': '生成日报时可比较数据不足'}
            report['markdown'] = markdown(db, report, report['markdown'])
            report['revisions']=[{'id':r['id'],**json.loads(r['data'])} for r in db.execute(
                "SELECT id,data FROM objects WHERE kind='report_revision' AND json_extract(data,'$.parent')=? ORDER BY rowid DESC",(report['id'],))]
            if receipt := daily_close.receipt(db, report):
                report["close_receipt"] = receipt
        return {'days': days, 'versions': versions, 'report': report,
                'recovery': list(daily_close.pending(store, db, datetime.now(UTC)))}
