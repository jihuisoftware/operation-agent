"""One account heartbeat, shared topic hints and per-claim rotation."""
import json

from .worker_heartbeat import heartbeat
from . import worker_rotation as rotation


class UnknownAccount(ValueError):
    """The requested account slot is not present in the current profile."""


def _protocols(read, write):
    if read is not None and (type(read) is not int or read != 2):
        raise ValueError("不支持的只读终端协议")
    if write is not None and (type(write) is not int or write != 1 or read != 2):
        raise ValueError("不支持的写入终端协议")


def poll(directory, account, worker, busy, *, takeover=None, wake_only=False, notice_ack=None, notify=False,
         read_protocol=None, write_protocol=None, web_protocol=None, carryover=False, carryover_inbox=False):
    from .execution import writes
    from .business_run import current
    _protocols(read_protocol, write_protocol)
    endpoint = None
    with directory.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if not isinstance(account, str) or not db.execute("SELECT 1 FROM accounts WHERE id=?", (account,)).fetchone():
            raise UnknownAccount('账号不存在')
        business, epoch = current(directory, db)
        topics = db.execute("""SELECT t.id,t.business_id,t.name,b.name AS business_name
                             FROM topics t JOIN businesses b ON b.id=t.business_id
                             WHERE b.id=? AND b.account=? AND b.archived=0 AND t.archived=0
                             ORDER BY t.rowid""", (business, account)).fetchall()
        previous, turn = rotation.cursor(db, account)
        from .web_control import account_heartbeat
        control = account_heartbeat(db, account, worker, takeover, prefix='')
        if read_protocol and topics:
            from .execution.endpoints import register
            endpoint = register(db, account, worker, business, epoch,
                                ready=not (wake_only or control["held"]))
            endpoint = writes.negotiate(db, endpoint, write_protocol)
        from .operator_notices import claim
        reminders = claim(directory,db,account,worker,notice_ack) if notify else []
        hints = rotation.plan(db, account, worker, business, epoch, wake_only) if topics else {}
    command, reports, notices, cancellations = None, [], [], []
    heartbeat_topics = []
    writers = {}
    for topic in rotation.ordered(topics, previous):
        scope = {'business_id': topic['business_id'], 'topic_id': topic['id']}
        label = topic['business_name'] + ' / ' + topic['name']
        hint = hints.get(topic["id"])
        if hint and (not hint["queued"] or command or busy):
            report, events = rotation.projection(hint)
        else:
            store = directory.store(topic["business_id"], topic["id"])
            if store.scope["run_epoch"] != epoch or store.scope["account"] != account:
                continue
            alerts = reminders if notify and carryover and not (busy or wake_only or control["held"]) else None
            report, events, pending, writer = _refresh(store, worker, wake_only, cancellations, alerts, carryover_inbox)
            if writer:
                writers[(topic["id"], writer["worker"], writer["id"])] = _reference(scope, epoch, writer)
            if pending and not command:
                claimed = store.claim(worker, busy=busy, takeover=takeover, wake_only=wake_only,
                                      read_endpoint=endpoint, turn=turn, web_protocol=web_protocol)
                if claimed:
                    command = {**claimed, "scope": scope, "topic_name": label}
                elif not busy:
                    busy = rotation.occupied(directory, account, turn)
        heartbeat_topics.append(topic["id"])
        if report:
            reports.append({**report, "record_id": report["id"], "id": topic["id"] + ":" + report["id"],
                            "scope": scope, "label": label})
        for event in events:
            notices.append({**event, "id": topic["id"] + ":" + str(event["id"]), "scope": scope, "label": label})
    from .execution_pause import account_block
    with directory.connection() as db:
        db.execute("BEGIN")
        execution_block = account_block(db, account) if topics else None
        write_status = writes.busy_status(directory, db, account, worker, endpoint, writers) if write_protocol else {}
    return {**({"read_endpoint": endpoint} if endpoint else {}), **write_status,
            'heartbeat_topics': heartbeat_topics, 'operator_notices': reminders, 'command': command, 'cancel_commands': cancellations, 'execution_block': execution_block, 'latest_report': max(reports, key=lambda r: r['created']) if reports and not notify else None,
            'publication_notices': notices, 'takeover': control}


def _reference(scope, epoch, writer):
    if writer["message_id"]:
        return {"scope": scope, "epoch": epoch, "kind": "notification", "message_id": writer["message_id"]}
    return {"scope": scope, "epoch": epoch, "kind": writer["kind"], "action_id": writer["action_id"]}


def _refresh(store, worker, wake_only, cancellations, alerts, carryover_inbox):
    from . import kanban_receipts
    from .batch_cancellation import worker_commands
    from .execution import carryover_notices

    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        heartbeat(db, worker, wake_only)
        cancellations.extend(worker_commands(db, worker))
        row = db.execute("""SELECT id,created,json_extract(data,'$.day') AS day FROM objects
                          WHERE kind='report' ORDER BY created DESC LIMIT 1""").fetchone()
        report = dict(row) if row else None
        events = [{**json.loads(item["data"]), "id": item["id"]} for item in db.execute(
            "SELECT id,data FROM events WHERE kind='publication_notice' ORDER BY id DESC LIMIT 10")]
        pending, writer = rotation.remember(store, db, report, events)
        carryover_notices.collect(store, db, worker, alerts, include_inbox=carryover_inbox)
        # Board receipt lookup may open another reader. Publish the heartbeat first.
        db.commit()
        db.execute("BEGIN")
        changed = kanban_receipts.changed(db)
    kanban_receipts.sync(store, changed)
    return report, events, pending, writer


def takeover(store, db, worker, active):
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]
    from .web_control import account_takeover
    if active:
        from . import search_lesson_quality
        search_lesson_quality.takeover(store, db, account)
    account_takeover(db, account, worker, active)
