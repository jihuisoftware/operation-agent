"""Keep the last dispatch incident outside the topic ledger that may be unavailable."""
import json
import logging
import sqlite3
from zoneinfo import ZoneInfoNotFoundError

from .business_run import current
from .policy import now_iso
from .store import encoded

STORAGE_ERRORS = (OSError, sqlite3.Error)
TOPIC_ERRORS = (*STORAGE_ERRORS, ValueError, ZoneInfoNotFoundError)
MESSAGES = {
    "busy": "主题数据库正忙，本轮未取得执行权。请等待下次调度，无需重复发起。",
    "storage": "主题数据读写失败，请检查磁盘空间、目录权限和文件占用。",
    "configuration": "主题设置无法读取，请检查时区和运营计划。",
    "execution": "本轮主题调度失败，请核对执行记录。",
}


def reason(error):
    if isinstance(error, STORAGE_ERRORS):
        return "storage"
    if isinstance(error, (ValueError, ZoneInfoNotFoundError)):
        return "configuration"
    return "execution"


def reports(directory, catalog):
    with directory.connection() as db:
        rows = db.execute("""SELECT id,data FROM resources WHERE business_id=? AND kind='dispatch_status'
                          AND json_extract(data,'$.epoch')=?""",
                          (catalog["current_business_id"], catalog["run_epoch"]))
        return {key: json.loads(raw) for key, raw in rows}


def _write(directory, topic, epoch, cursor, failure):
    business, key = topic["business_id"], topic["id"]
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if current(directory, db) != (business, epoch):
            return False
        row = db.execute("""SELECT data FROM resources WHERE business_id=? AND kind='dispatch_status'
                         AND id=? AND json_extract(data,'$.epoch')=?""", (business, key, epoch)).fetchone()
        previous = json.loads(row[0]) if row else {}
        if previous.get("cursor", -1) >= cursor:
            return False
        blocked = previous.get("state") == "blocked"
        stamp = now_iso()
        if failure:
            issue = {"state": "blocked", "reason": failure, "detail": MESSAGES[failure],
                     "since": previous["since"] if blocked else stamp, "last_at": stamp,
                     "failures": previous["failures"] + 1 if blocked else 1}
        elif blocked:
            issue = {**previous, "state": "recovered", "recovered_at": stamp}
        else:
            return False
        issue.update(topic_id=key, cursor=cursor, epoch=epoch)
        db.execute("""INSERT INTO resources VALUES (?,'dispatch_status',?,?,?)
                   ON CONFLICT(business_id,kind,id) DO UPDATE SET data=excluded.data,created=excluded.created""",
                   (business, key, encoded(issue), stamp))
        return True


def _record(directory, topic, epoch, cursor, failure):
    # Diagnostics must not prevent the manual request from reaching its own
    # terminal state or abort another topic's turn.
    try:
        return _write(directory, topic, epoch, cursor, failure)
    except STORAGE_ERRORS:
        logging.getLogger(__name__).exception("业务目录未能保存调度状态 %s", topic["id"])
        return False


def postponed(directory, topic, epoch, cursor):
    _record(directory, topic, epoch, cursor, "busy")
    return MESSAGES["busy"]


def failed(directory, topic, epoch, cursor, error, store=None):
    code = reason(error)
    detail = MESSAGES[code]
    recorded = _record(directory, topic, epoch, cursor, code)
    if recorded and store is not None and code != "storage":
        try:
            store.event("dispatcher_error", {"error": detail})
        except STORAGE_ERRORS:
            logging.getLogger(__name__).exception("无法在故障主题内登记调度结果 %s", topic["id"])
    return detail


def completed(store, topic, cursor):
    try:
        _, policy = store.policy()
    except TOPIC_ERRORS:
        logging.getLogger(__name__).exception("恢复检查时无法读取主题规则 %s", topic["id"])
        return
    if policy["enabled"] and not policy["paused"]:
        _record(store.workspace, topic, store.scope["run_epoch"], cursor, None)
