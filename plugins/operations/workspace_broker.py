"""One account heartbeat, shared topic hints and per-claim rotation."""
from dataclasses import dataclass, field
import json
import sqlite3
from time import monotonic
from typing import TYPE_CHECKING

from . import storage_locks
from .worker_heartbeat import heartbeat
from . import worker_rotation as rotation


if TYPE_CHECKING:
    from .workspaces import Workspaces


class UnknownAccount(ValueError):
    """The requested account slot is not present in the current profile."""


def _protocols(read, write):
    if read is not None and (type(read) is not int or read != 2):
        raise ValueError("不支持的只读终端协议")
    if write is not None and (type(write) is not int or write != 1 or read != 2):
        raise ValueError("不支持的写入终端协议")


def _site_protocols(protocols, write):
    return {key:1 for key, value in protocols.items() if type(value) is int and value==1
            and (key=="site_editor_protocol" or write==1)}


@storage_locks.account_polls
@storage_locks.poll_wait()
def poll(directory, account, worker, busy, *, takeover=None, wake_only=False, notice_ack=None, notify=False,
         read_protocol=None, write_protocol=None, web_protocol=None, carryover=False, carryover_inbox=False,
         carryover_drafts=False, site_reply_protocol=None, site_publish_protocol=None, site_editor_protocol=None):
    from .execution import writes
    from .business_run import current
    from .review_queue import is_review_notice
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
            protocols = {"site_reply_protocol":site_reply_protocol,"site_publish_protocol":site_publish_protocol,
                         "site_editor_protocol":site_editor_protocol}
            endpoint.update(_site_protocols(protocols,write_protocol))
        from .operator_notices import claim
        reminders = claim(directory,db,account,worker,notice_ack) if notify else []
        hints = rotation.plan(db, account, worker, business, epoch, wake_only) if topics else {}
    sweep = _TopicSweep(directory, account, epoch, worker, wake_only, carryover_inbox, carryover_drafts)
    alerts = reminders if notify and carryover and not (busy or wake_only or control["held"]) else None
    candidates = sweep.prepare(topics, previous, hints, busy, alerts)
    command, status = sweep.dispatch(candidates, business, topics, endpoint, write_protocol, alerts,
                                     busy=busy, takeover=takeover, turn=turn, web_protocol=web_protocol)
    reports = [report for report, _ in sweep.views.values() if report]
    notices = (event for _, events in sweep.views.values() for event in events)
    return {
        **status,
        "heartbeat_topics": list(sweep.views),
        "operator_notices": reminders,
        "command": command,
        "cancel_commands": sweep.cancellations,
        "latest_report": max(reports, key=lambda r: r["created"]) if reports and not notify else None,
        "publication_notices": [event for event in notices if is_review_notice(event)],
        "takeover": control,
    }


@dataclass
class _TopicSweep:
    directory: "Workspaces"
    account: str
    epoch: int
    worker: str
    wake_only: bool
    include_inbox: bool
    include_drafts: int
    deadline: float = field(default_factory=lambda: monotonic() + storage_locks.POLL_WAIT)
    cancellations: list[str] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    deferred: list = field(default_factory=list)
    retrying: bool = False
    views: dict = field(default_factory=dict)
    writers: dict = field(default_factory=dict)

    def ordered(self, topics, previous):
        # Visit all available queues first. A competing heartbeat may have
        # released its locks by then, without extending this sweep's budget.
        yield from rotation.ordered(topics, previous)
        self.retrying = True
        for topic in self.deferred:
            if monotonic() < self.deadline:
                yield topic
            else:
                self.issues.append({"topic_id": topic["id"], "reason": "busy"})

    def prepare(self, topics, previous, hints, busy, alerts):
        candidates = []
        for topic in self.ordered(topics, previous):
            hint = hints.get(topic["id"])
            # A fresh queued hint can supply the view, never a claim. Defer
            # opening this queue until earlier candidates decline the turn.
            lazy = bool(candidates and not busy and hint and hint["queued"])
            store = self.visit(topic, hint, busy or lazy, alerts)
            if store or lazy:
                candidates.append((topic, store))
        return candidates

    def visit(self, topic, hint, skip_queue, alerts):
        observed = self.observe(topic, hint, skip_queue, alerts)
        key = topic["id"]
        if not observed:
            self.views.pop(key, None)
            return None
        report, events, writer, store = observed
        scope = {"business_id": topic["business_id"], "topic_id": key}
        label = topic["business_name"] + " / " + topic["name"]
        if writer:
            self.writers[(key, writer["worker"], writer["id"])] = _reference(scope, self.epoch, writer)
        if report:
            report = {**report, "record_id": report["id"], "id": key + ":" + report["id"],
                      "scope": scope, "label": label}
        notices = [{**event, "id": key + ":" + str(event["id"]), "scope": scope, "label": label}
                   for event in events]
        self.views[key] = report, notices
        return store

    def observe(self, topic, hint, skip_queue, alerts):
        from . import dispatch_status, kanban_receipts

        committed = False
        try:
            if hint and (not hint["queued"] or skip_queue):
                report, events = rotation.projection(hint)
                return report, events, None, None
            with storage_locks.poll_wait(sweep_deadline=self.deadline):
                store = self.directory.store(topic["business_id"], topic["id"])
                if store.scope["run_epoch"] != self.epoch or store.scope["account"] != self.account:
                    return None
                with store.connection() as db:
                    report, events, pending, writer = _refresh(
                        store, db, self.worker, self.wake_only, self.cancellations, alerts,
                        self.include_inbox, self.include_drafts,
                    )
                    committed = True
                    # Board receipt lookup may open another reader. Publish the heartbeat first.
                    db.execute("BEGIN")
                    changed = kanban_receipts.changed(db)
                kanban_receipts.sync(store, changed)
            return report, events, writer, store if pending else None
        except dispatch_status.TOPIC_ERRORS as error:
            reason = "busy" if storage_locks.busy(error) else dispatch_status.reason(error)
            if reason == "busy" and not committed and not self.retrying:
                self.deferred.append(topic)
            else:
                self.issues.append({"topic_id": topic["id"], "reason": reason})
            return None

    def dispatch(self, candidates, business, topics, endpoint, write_protocol, alerts, *, busy, takeover, turn, web_protocol):
        from .execution.claim import claim_in_transaction

        # Finish observing every topic before spending the turn. A lock while
        # preparing the response must roll back the lease and attempt together.
        for topic, store in candidates:
            if store is None:
                if busy:
                    continue
                store = self.visit(topic, None, False, alerts)
                if not store:
                    continue
            started = False
            try:
                with storage_locks.poll_wait(sweep_deadline=self.deadline), store.connection() as db:
                    db.execute("BEGIN IMMEDIATE")
                    started = True
                    command = claim_in_transaction(
                        store, db, self.worker, busy, takeover=takeover, wake_only=self.wake_only,
                        read_endpoint=endpoint, turn=turn, web_protocol=web_protocol,
                    )
                    if command:
                        response = self.status(db, business, topics, endpoint, write_protocol)
                        scope = {"business_id": topic["business_id"], "topic_id": topic["id"]}
                        label = topic["business_name"] + " / " + topic["name"]
                        return {**command, "scope": scope, "topic_name": label}, response
            except sqlite3.OperationalError as error:
                # Only a failed open or BEGIN proves there was no claim.
                if started or not storage_locks.busy(error):
                    raise
                self.issues.append({"topic_id": topic["id"], "reason": "busy"})
                continue
            if not busy:
                busy = rotation.occupied(self.directory, self.account, turn)

        with self.directory.connection() as db:
            db.execute("BEGIN IMMEDIATE" if self.issues else "BEGIN")
            return None, self.status(db, business, topics, endpoint, write_protocol)

    def status(self, db, business, topics, endpoint, write_protocol):
        from .execution import writes
        from .execution_pause import account_block

        result = {"read_endpoint": endpoint} if endpoint else {}
        if self.issues:
            rotation.invalidate(db, self.account, self.epoch, self.issues)
            result["heartbeat_issues"] = {"business_id": business, "epoch": self.epoch, "topics": self.issues}
        result["execution_block"] = account_block(db, self.account) if topics else None
        if write_protocol:
            result.update(writes.busy_status(self.directory, db, self.account, self.worker, endpoint, self.writers))
        return result


def _reference(scope, epoch, writer):
    if writer["message_id"]:
        return {"scope": scope, "epoch": epoch, "kind": "notification", "message_id": writer["message_id"]}
    return {"scope": scope, "epoch": epoch, "kind": writer["kind"], "action_id": writer["action_id"]}


def _refresh(store, db, worker, wake_only, cancellations, alerts, carryover_inbox, carryover_drafts):
    from .batch_cancellation import worker_commands
    from .execution import carryover_notices

    db.execute("BEGIN IMMEDIATE")
    heartbeat(db, worker, wake_only)
    cancelled = worker_commands(db, worker)
    row = db.execute("""SELECT id,created,json_extract(data,'$.day') AS day FROM objects
                      WHERE kind='report' ORDER BY created DESC LIMIT 1""").fetchone()
    report = dict(row) if row else None
    events = [{**json.loads(item["data"]), "id": item["id"]} for item in db.execute(
        "SELECT id,data FROM events WHERE kind='publication_notice' ORDER BY id DESC LIMIT 10")]
    pending, writer = rotation.remember(store, db, report, events)
    staged = alerts.copy() if alerts is not None else None
    carryover_notices.collect(store, db, worker, staged, include_inbox=carryover_inbox, include_drafts=carryover_drafts)
    db.commit()
    cancellations.extend(cancelled)
    if staged is not None:
        alerts[:] = staged
    return report, events, pending, writer


def takeover(store, db, worker, active):
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]
    from .web_control import account_takeover
    if active:
        from . import search_lesson_quality
        search_lesson_quality.takeover(store, db, account)
    account_takeover(db, account, worker, active)
