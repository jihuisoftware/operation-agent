"""Reschedule a single frozen, approved release within the existing account calendar."""

from datetime import datetime, UTC, timedelta
import json
from .account_calendar import allocation, account_key
from .content_release import fingerprint, load, sources_unchanged
from .policy import now_iso
from .store import encoded


def inspect(store, identity, stamp, db):
    desired = datetime.fromisoformat(stamp)
    if desired.tzinfo is None or desired <= datetime.now(UTC):
        raise ValueError("请指定带时区的未来发送时间")
    release = load(db, identity)
    if not release or release["state"] not in ("scheduled", "waiting_slot"):
        raise ValueError("只可调整未执行排期")
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(raw)
    if release["version"] != version or release["account_scope"] != account_key(
        store, db
    ):
        raise ValueError("账号或规则变化，请先重新审核")
    post = db.execute(
        "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
    ).fetchone()
    if (
        not post
        or fingerprint(json.loads(post[0])) != release["content_revision"]
        or not sources_unchanged(db, release, policy)
    ):
        raise ValueError("稿件或依据已变化，请重新审核")
    if db.execute(
        "SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=? AND state IN ('queued','executing','unknown','submitted','published')",
        (identity,),
    ).fetchone():
        raise ValueError("稿件已有发布动作，不能改期")
    proposed, reason = allocation(
        store, db, policy, desired - timedelta(microseconds=1), release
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
        value = load(db, identity)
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
