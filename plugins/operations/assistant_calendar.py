"""Reschedule a single frozen, approved release within the existing account calendar."""

from datetime import datetime, UTC, timedelta
import json
from .account_calendar import allocation, account_key, human_approval_matches, settings
from .content_release import fingerprint, load
from .policy import now_iso, stored_policy
from .store import encoded
from . import asset_consent, publication_sources


def checked_release(store, identity, db):
    release = load(db, identity)
    if not release or release["state"] not in ("scheduled", "waiting_slot"):
        raise ValueError("只可调整未执行排期")
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if release["account_scope"] != (account_key(store, db) if store.workspace else ""):
        raise ValueError("关联账号已变化，请重新审核")
    if release["version"] != version:
        if not human_approval_matches(release, policy):
            raise ValueError("审核所依据的运营规则已变化，请重新审核")
        release["version"] = version
    post = db.execute(
        "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
    ).fetchone()
    content = json.loads(post[0]) if post else None
    if (
        not content
        or fingerprint(content) != release["content_revision"]
        or not asset_consent.current(db, content, release, store)
        or not publication_sources.current(db, content, release, policy)
    ):
        raise ValueError("稿件或依据已变化，请重新审核")
    if db.execute(
        "SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=? AND state IN ('queued','executing','unknown','submitted','published')",
        (identity,),
    ).fetchone():
        raise ValueError("稿件已有发布动作，不能改期")
    from .revision_lineage import require_current
    require_current(db, identity)
    return release, policy


def inspect(store, identity, stamp, db):
    desired = datetime.fromisoformat(stamp)
    if desired.tzinfo is None or desired <= datetime.now(UTC):
        raise ValueError("请指定带时区的未来发送时间")
    release, policy = checked_release(store, identity, db)
    # A requested move overrides a relative delay. Legacy fixed calendars still require a matching slot.
    requested = desired if settings(store, db, policy)["mode"] == "delay" else None
    proposed, reason = allocation(
        store, db, policy, desired - timedelta(microseconds=1), release, requested=requested
    )
    if not proposed or datetime.fromisoformat(proposed) != desired:
        raise ValueError(reason or f"该时间不可用，下一个可用时段为 {proposed}")
    return {
        "revision": release["revision"],
        "before": release["publish_at"],
        "after": proposed,
        "account": release["account_id"],
        "content_revision": release["content_revision"],
    }


def apply(store, identity, target):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if inspect(store, identity, target["after"], db) != target:
            raise ValueError("排期已变化，请重新确认")
        value, _ = checked_release(store, identity, db)
        value.update(
            state="scheduled",
            publish_at=target["after"],
            revision=value["revision"] + 1,
        )
        value["confirmed_target"] = {
            k: value[k] for k in ("account_id", "account_scope", "publish_at")
        }
        db.execute(
            "UPDATE objects SET data=? WHERE id=? AND kind='content_release'",
            (encoded(value), "content-release:" + identity),
        )
        store.write_event(
            db,
            "publication_rescheduled",
            {"content_id": identity, **target, "at": now_iso()},
        )
    return value
