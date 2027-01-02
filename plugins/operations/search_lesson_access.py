"""Short-lived, ordered approval checks for a single foreground search."""
import hashlib
import json
import time
import uuid

from . import search_lesson_quality as quality
from . import search_lesson_versions as versions
from . import search_reading, search_schedule
from .business_run import active
from .manual_platforms import learning_origin, selected_topic
from .web_control import block_reason
from .worker_heartbeat import HEARTBEAT_SECONDS

STALE = "本次搜索许可已失效，请在原窗口重新确认"
PAUSED = "搜索技能已停用，请在运营平台的搜索技能中恢复"
NEXT = {"navigate": "observe", "observe": "finish"}
INTERACTIVE = {"begin", "probe", "save", "replace", "restore", *search_schedule.FIELDS}


def session(store, db, body, window, lesson):
    """Bind a displayed confirmation to this profile, topic selection and window generation."""
    from .session_authority import revision

    if not window:
        return {}
    selected = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    fields = [str(store.workspace.root), store.scope["id"], body["account"], body["epoch"], body["site"],
              window["id"], window["generation"], selected[0] if selected else None,
              revision(db, "topic_review", store.scope["id"])]
    # A public site may have no login record. Once observed, even a switch back
    # to the same identity invalidates outstanding steps, including save and restore.
    login = revision(db, "manual_login", body["account"] + ":" + body["site"])
    if login:
        fields.append(login)
    stamp = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
    if body["action"] in INTERACTIVE and body["session"] != stamp:
        raise ValueError("学习窗口或主题已切换，请重新打开学习搜索")
    if body["action"] in ("gate", "finish", "suggest", "drift") and lesson.get("pending", {}).get("session") != stamp:
        raise ValueError(STALE)
    return {"session": stamp}


def client_attempt(pending):
    # Older readers treat the lease ID as sufficient proof for the final article receipt.
    return pending.get("client_attempt", pending["id"])


def _phase_allowed(pending, phase):
    # Older desktops go straight to observe. A loading probe can neither
    # consume that grant nor advance the attempt to finish.
    if phase == "ready":
        return pending.get("next") == "observe" and pending.get("wait_for_results") is True
    return isinstance(phase, str) and phase in NEXT and pending.get("next") == phase


def gate(store, db, body, lesson, window):
    pending = lesson.get("pending")
    phase = body["phase"]
    if (not pending or client_attempt(pending) != body["attempt"] or pending["window"] != window
            or not _phase_allowed(pending, phase) or block_reason(db)):
        raise ValueError(STALE)
    # The same worker may reconnect while an old navigation is still waiting.
    lease = db.execute("""SELECT a.expires,e.seen FROM directory.account_leases a
                       JOIN directory.read_endpoints e ON e.account=a.account_id AND e.worker=a.worker
                       WHERE a.account_id=? AND a.topic_id=? AND a.worker=? AND a.command_id=?
                       AND e.id=? AND e.generation=?""",
                       (body["account"], store.scope["id"], body["worker"], pending["id"],
                        window["id"], window["generation"])).fetchone()
    now = time.time()
    if not lease or lease["expires"] <= now or lease["seen"] + HEARTBEAT_SECONDS <= now:
        raise ValueError(STALE)
    if phase == "ready":
        del pending["wait_for_results"]
    else:
        pending["next"] = NEXT[phase]
    repair = {"repair_version": pending["repair_version"]} if "repair_version" in pending else {}
    return {"attempt": client_attempt(pending), "phase": phase, **repair,
            "expires": min(now + 5, lease["expires"], lease["seen"] + HEARTBEAT_SECONDS)}


def end_site_requests(db, account, site):
    """Expire approvals on shortcut or login changes without losing verified steps."""
    rows = db.execute("SELECT topic,data FROM search_lessons WHERE account=? AND site=?", (account, site)).fetchall()
    for row in rows:
        key = row["topic"], account, site
        lesson = json.loads(row["data"])
        pending = lesson.get("pending")
        if pending:
            db.execute("DELETE FROM account_leases WHERE topic_id=? AND account_id=? AND command_id=?",
                       (*key[:2], pending["id"]))
            quality.complete(lesson, "blocked")
        lesson.pop("recent", None)
        lesson.pop("rejected_cleanup", None)
        search_schedule.stop_waiting(lesson)
        search_reading.clear(lesson)
        db.execute("UPDATE search_lessons SET data=?,revision=revision+1 WHERE topic=? AND account=? AND site=?",
                   (json.dumps(lesson), *key))


def deselect(db, selected):
    """Switching away is terminal even if a window selects the old topic again."""
    from .search_lessons import _cleanup_key

    previous = db.execute("SELECT json_extract(data,'$.topic_id') FROM preferences WHERE id='selection'").fetchone()
    if not previous:
        previous = db.execute("""SELECT id FROM topics WHERE business_id=(
                               SELECT business_id FROM topics WHERE id=?) AND archived=0 ORDER BY rowid LIMIT 1""",
                              (selected,)).fetchone()
    if not previous or previous[0] != selected:
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('lesson-selection',?)", (uuid.uuid4().hex,))
        db.execute("""UPDATE search_lessons SET data=json_remove(data,'$.picked','$.booking.shortlist')
            WHERE topic!=? AND json_type(data,'$.booking.shortlist')='array'""", (selected,))
        db.execute("""UPDATE search_lessons SET data=json_remove(
            json_set(data,'$.booking.state','cancelled'),'$.booking.proof','$.booking.seen',
            '$.booking.remaining','$.booking.term','$.booking.cleanup')
            WHERE topic!=? AND json_extract(data,'$.booking.state')='waiting'""", (selected,))

    rows = db.execute("""SELECT l.topic,l.account,l.site,l.data,a.worker,a.command_id
                       FROM account_leases a JOIN search_lessons l
                       ON l.topic=a.topic_id AND l.account=a.account_id
                       WHERE l.topic!=? AND a.command_id=json_extract(l.data,'$.pending.id')""",
                      (selected,)).fetchall()
    for row in rows:
        lesson = json.loads(row["data"])
        attempt = client_attempt(lesson["pending"])
        quality.complete(lesson, "unknown")
        if lesson.get("salt"):
            lesson["rejected_cleanup"] = _cleanup_key(lesson, {"worker": row["worker"], "attempt": attempt})
        db.execute("UPDATE search_lessons SET data=? WHERE topic=? AND account=? AND site=?",
                   (json.dumps(lesson), row["topic"], row["account"], row["site"]))
        db.execute("DELETE FROM account_leases WHERE account_id=? AND topic_id=? AND command_id=?",
                   (row["account"], row["topic"], row["command_id"]))


def _pause(store, db, key, lesson):
    search_reading.clear(lesson)
    search_schedule.stop_waiting(lesson)
    lesson.pop("recent", None)
    if not lesson.get("rule"):
        raise ValueError("当前规则无法停用，请刷新")
    pending = lesson.get("pending")
    if pending:
        live = quality.owns(quality.live_lease(store, db), key[0], pending)
        db.execute("""DELETE FROM directory.account_leases
                   WHERE topic_id=? AND account_id=? AND command_id=?""", (*key[:2], pending["id"]))
        quality.complete(lesson, "paused" if live else "unknown")
    # Older readers cannot execute a suspended rule. Keep the verified steps and metrics.
    lesson["suspended"] = lesson.pop("rule")
    lesson["paused"] = True


def _resume(db, lesson):
    if not lesson.get("paused") or lesson.get("blocked") or block_reason(db):
        raise ValueError("请先结束接管或重新示范已变化的页面")
    lesson["rule"] = versions.validate_rule(lesson.pop("suspended"))
    del lesson["paused"]


def change(store, body):
    scope = store.scope
    if (set(body) != {"action", "account", "epoch", "site", "revision", "version"}
            or body["action"] not in ("pause", "resume") or body["account"] != scope["account"]
            or not isinstance(body["site"], str) or not body["site"]
            or not all(type(body[field]) is int for field in ("epoch", "revision", "version"))
            or body["epoch"] != scope["run_epoch"]):
        raise ValueError("请在原账号和业务下重新选择搜索技能")
    key = scope["id"], body["account"], body["site"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db) or not selected_topic(store, db):
            raise ValueError("当前业务或主题已切换")
        learning_origin(db, body["site"], body["account"])
        row = db.execute("""SELECT revision,data FROM directory.search_lessons
                         WHERE topic=? AND account=? AND site=?""", key).fetchone()
        lesson = json.loads(row["data"]) if row else {}
        if (not row or row["revision"] != body["revision"] or lesson.get("version", 1) != body["version"]
                or not versions.public(lesson)["rule"]):
            raise ValueError("搜索技能版本已变化，请刷新")
        if body["action"] == "pause":
            _pause(store, db, key, lesson)
        else:
            _resume(db, lesson)
        revision = row["revision"] + 1
        db.execute("UPDATE directory.search_lessons SET revision=?,data=? WHERE topic=? AND account=? AND site=?",
                   (revision, json.dumps(lesson), *key))
        return versions.catalog_item(key[2], json.dumps(lesson), key[0], None, revision)
