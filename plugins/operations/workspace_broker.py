"""Account workers heartbeat every owning topic and claim work in rotation."""
import json

from .worker_heartbeat import heartbeat


def _protocols(read, write):
    if read is not None and (type(read) is not int or read != 2):
        raise ValueError("不支持的只读终端协议")
    if write is not None and (type(write) is not int or write != 1 or read != 2):
        raise ValueError("不支持的写入终端协议")


def poll(directory, account, worker, busy, *, takeover=None, wake_only=False, notice_ack=None, notify=False,
         read_protocol=None, write_protocol=None):
    from . import kanban_receipts
    from .execution import writes
    _protocols(read_protocol, write_protocol)
    endpoint = None
    catalog = directory.catalog()
    businesses = {b['id']: b['name'] for b in catalog['businesses'] if b['account'] == account and b['id'] == catalog['current_business_id']}
    topics = [t for t in catalog['topics'] if t['business_id'] in businesses and not t['archived']]
    with directory.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        key = 'worker-cursor:' + account
        row = db.execute('SELECT data FROM preferences WHERE id=?', (key,)).fetchone()
        cursor = int(row[0]) if row else 0
        db.execute('INSERT OR REPLACE INTO preferences VALUES (?,?)', (key, str(cursor + 1)))
        from .web_control import account_heartbeat
        control = account_heartbeat(db, account, worker, takeover, prefix='')
        from .business_run import current
        if current(directory,db) != (catalog['current_business_id'],catalog['run_epoch']):
            topics = []
        if read_protocol and topics:
            from .execution.endpoints import register
            endpoint = register(db, account, worker, catalog["current_business_id"], catalog["run_epoch"],
                                ready=not (wake_only or control["held"]))
            endpoint = writes.negotiate(db, endpoint, write_protocol)
        from .operator_notices import claim
        reminders = claim(directory,db,account,worker,notice_ack) if notify else []
    if topics:
        start = cursor % len(topics)
        topics = topics[start:] + topics[:start]
    command, reports, notices, cancellations = None, [], [], []
    heartbeat_topics = []
    for topic in topics:
        store = directory.store(topic['business_id'], topic['id'])
        if store.scope["run_epoch"] != catalog["run_epoch"]:
            continue
        scope = {'business_id': topic['business_id'], 'topic_id': topic['id']}
        label = businesses[topic['business_id']] + ' / ' + topic['name']
        with store.connection() as db:
            from .batch_cancellation import worker_commands
            cancellations.extend(worker_commands(db, worker))
            heartbeat(db, worker, wake_only)
            heartbeat_topics.append(topic['id'])
            # Publish the heartbeat before receipt lookups read the shared directory.
            # Holding a topic write lock across those reads can deadlock a directory writer.
            db.commit()
            db.execute('BEGIN')
            report = db.execute("SELECT id,created,json_extract(data,'$.day') AS day FROM objects WHERE kind='report' ORDER BY created DESC LIMIT 1").fetchone()
            if report:
                reports.append({**dict(report), 'record_id': report['id'], 'id': topic['id'] + ':' + report['id'], 'scope': scope, 'label': label})
            for row in db.execute("SELECT id,data FROM events WHERE kind='publication_notice' ORDER BY id DESC LIMIT 10"):
                notices.append({**json.loads(row['data']), 'id': topic['id'] + ':' + str(row['id']), 'scope': scope, 'label': label})
            changed = kanban_receipts.changed(db)
        kanban_receipts.sync(store, changed)
        if command or (directory.blocked(store.scope) and not wake_only):
            continue
        claimed = store.claim(worker, busy=busy, takeover=takeover, wake_only=wake_only, read_endpoint=endpoint)
        if claimed:
            command = {**claimed, 'scope': scope, 'topic_name': label}
    from .execution_pause import dispatch_block
    execution_block = dispatch_block(directory.store(topics[0]['business_id'], topics[0]['id'])) if topics else None
    return {**({"read_endpoint": endpoint} if endpoint else {}),
            **({"write_block": writes.busy_reason(directory, account, worker)} if write_protocol else {}),
            'heartbeat_topics': heartbeat_topics, 'operator_notices': reminders, 'command': command, 'cancel_commands': cancellations, 'execution_block': execution_block, 'latest_report': max(reports, key=lambda r: r['created']) if reports and not notify else None,
            'publication_notices': notices, 'takeover': control}


def takeover(store, db, worker, active):
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]
    from .web_control import account_takeover
    if active:
        from . import search_lesson_quality
        search_lesson_quality.takeover(store, db, account)
    account_takeover(db, account, worker, active)
