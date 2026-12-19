"""Resolve a collected note in the profile and business that supplied the receipt."""
import json
from .execution.xhs_read import note_link
from .workspaces import Workspaces


def saved_note(board, task, comment, url):
    canonical, _ = note_link(url)
    row = board.execute("SELECT body,created_at FROM task_comments WHERE id=? AND task_id=? AND author='运营采集'",
                        (comment, task)).fetchone()
    if not row or not any(line.startswith(('已保存：', '已在本主题：')) and line.endswith(' ' + canonical)
                          for line in row[0].splitlines()):
        raise ValueError('此链接不属于该卡片的采集结果')
    directory = Workspaces()
    event = board.execute("SELECT payload FROM task_events WHERE task_id=? AND kind='collection_receipt' "
                          "AND json_extract(payload,'$.comment')=?", (task, comment)).fetchone()
    if event:
        receipt = json.loads(event[0])
        store = directory.store(receipt['business_id'], receipt['topic_id'])
        with store.connection() as db:
            row = db.execute("SELECT data FROM objects WHERE kind='kanban_note_links' AND id=?",
                             (receipt['receipt_id'],)).fetchone()
        if not row:
            raise ValueError('请切换到执行采集的运营 Profile 后打开笔记')
        entry = json.loads(row[0])
        if canonical not in entry['links']:
            raise ValueError('笔记不在此回执的采集记录中')
        navigation = entry['links'][canonical]
        if entry['account'] != store.scope['account']:
            navigation = canonical
    else:
        from hermes_cli.profiles import current_profile_name
        profiles = {r[0] for r in board.execute(
            "SELECT profile FROM task_runs WHERE task_id=? AND started_at<=? AND (ended_at IS NULL OR ended_at>=?)",
            (task, row[1], row[1])) if r[0]}
        if profiles and profiles != {current_profile_name('default')}:
            raise ValueError('请切换到执行采集的运营 Profile 后打开笔记')
        store = legacy_store(directory, task, canonical)
        navigation = canonical
    if store.scope['archived'] or store.scope['business_archived']:
        raise ValueError('笔记所属业务或主题已归档')
    if note_link(navigation)[0] != canonical:
        raise ValueError('笔记地址与采集记录不一致')
    if navigation == canonical:
        navigation = prior_read(store, canonical)
    return {'account': store.scope['account'], 'url': navigation}


def legacy_store(directory, task, url):
    matches, origins = [], []
    for topic in directory.catalog()['topics']:
        store = directory.store(topic['business_id'], topic['id'])
        with store.connection() as db:
            rows = db.execute("SELECT origins FROM collection_urls WHERE url=?", (url,)).fetchall()
        if rows:
            matches.append(store)
            if any(origin.get('task_id') == task for row in rows for origin in json.loads(row[0])):
                origins.append(store)
    candidates = origins or matches
    if len({store.scope['business_id'] for store in candidates}) != 1:
        raise ValueError('无法确认旧回执所属业务，请在原业务重新采集这篇笔记')
    return candidates[0]


def prior_read(store, canonical):
    # Older receipts retained signed entries in the account worker's read commands.
    note_id = canonical.rsplit('/', 1)[1]
    with store.connection() as db:
        rows = db.execute("""SELECT json_extract(payload,'$.url') FROM commands
            WHERE kind='account' AND json_extract(payload,'$.readonly_inventory')='xiaohongshu_collection'
            AND json_extract(payload,'$.operation')='read'
            AND json_extract(payload,'$.account_id')=(SELECT identity FROM directory.accounts WHERE id=?)
            AND instr(json_extract(payload,'$.url'),?)>0 ORDER BY rowid DESC""", (store.scope['account'], note_id))
        for row in rows:
            identity, navigation = note_link(row[0])
            if identity == canonical and 'xsec_token=' in navigation:
                return navigation
    return canonical
