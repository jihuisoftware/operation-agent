"""Reserve publication instants under the same attached directory write lock as manuscript approval."""

from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, UTC
import json
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .daily_tasks import valid_clock
from .execution import principals
from .store import encoded

DEFAULT_DELAY_MINUTES = 5


def approval_policy(policy):
    import hashlib

    retained = {
        k: v
        for k, v in policy.items()
        if k not in ("enabled", "paused", "times", "work_start", "work_end", "draft_goal", "inbox_interval")
    }
    retained["modules"] = {k: v for k, v in policy["modules"].items() if k != "publish"}
    retained["limits"] = {k: v for k, v in policy["limits"].items() if k != "publish"}
    return hashlib.sha256(encoded(retained).encode()).hexdigest()


def human_approval_matches(release, policy):
    return release.get("reviewer") == "human" and release.get("approval_policy") == approval_policy(policy)


def account_key(store, db):
    if store.workspace:
        return db.execute(
            "SELECT account FROM directory.businesses WHERE id=?", (store.scope["business_id"],)
        ).fetchone()[0]
    return "local"


def saved_calendar(store, db):
    account = account_key(store, db)
    key = "publish-calendar:" + account
    if store.workspace:
        principal = principals.publication_owner(db, account)
        if principal:
            bound = db.execute("SELECT data FROM directory.preferences WHERE id=?",
                               (principals.calendar_key(principal),)).fetchone()
            if bound:
                return normalized_calendar(json.loads(bound[0]))
    row = db.execute(
        "SELECT data FROM directory.preferences WHERE id=?"
        if store.workspace
        else "SELECT data FROM objects WHERE id=?",
        (key,),
    ).fetchone()
    if not row:
        return None
    return normalized_calendar(json.loads(row[0]))


def usage_snapshot(store, db, policy):
    """Use the same day boundary and reservation counts as actual admission."""
    if not store.workspace:
        return {}
    from .policy import local_day
    from .workspace_execution import budget_day

    slot = account_key(store, db)
    principal = principals.publication_owner(db, slot)
    limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    day = budget_day(store, local_day(policy), limits)
    return {"binding": principals.calendar_key(principal) if principal else "publish-calendar:" + slot,
            "shared_principal": bool(principal), "budget_day": day,
            "used": principals.used(db, slot, "xiaohongshu", principal, "publish", day)}


def normalized_calendar(value):
    # Calendars saved before the mode field used explicit daily slots.
    return {
        "mode": "fixed" if "slots" in value else "delay",
        "delay_minutes": DEFAULT_DELAY_MINUTES,
        **value,
    }


def action_limit(store, db, kind, limits):
    if kind == 'publish':
        calendar = saved_calendar(store, db)
        if calendar:
            return calendar['limit']
    return limits[kind]


def settings(store, db, policy):
    calendar = saved_calendar(store, db)
    if calendar:
        return calendar
    limits = (
        json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
        if store.workspace
        else policy["limits"]
    )
    return {
        "mode": "delay",
        "timezone": limits.get("_timezone", policy["timezone"]),
        "slots": [],
        "delay_minutes": DEFAULT_DELAY_MINUTES,
        "limit": limits["publish"],
        "revision": 0,
    }


def configure(store, body):
    _, policy = store.policy()
    calendar = normalized_calendar(body)
    mode, slots, limit = calendar["mode"], body.get("slots", []), body.get("limit")
    delay_minutes = calendar["delay_minutes"]
    if mode not in ("fixed", "delay"):
        raise ValueError("排期方式应为固定时段或审核后延迟")
    if (
        not isinstance(slots, list)
        or len(slots) > 48
        or not all(valid_clock(s) for s in slots)
        or (mode == "fixed" and not slots)
    ):
        raise ValueError("固定发布时间应为 HH:MM，每账号最多 48 个时段")
    if type(delay_minutes) is not int or not 1 <= delay_minutes <= 10080:
        raise ValueError("审核后延迟应为 1 至 10080 分钟")
    if type(limit) is not int or not 0 <= limit <= 1000:
        raise ValueError("账号每日发布额度应为 0 至 1000")
    try:
        ZoneInfo(body.get("timezone"))
    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError("请选择有效时区") from exc
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = settings(store, db, policy)
        account = account_key(store, db)
        if body.get("revision") != current["revision"] or body.get("account") != account:
            raise ValueError("账号或发布设置已变化，请刷新")
        value = {
            "revision": current["revision"] + 1,
            "mode": mode,
            "timezone": body["timezone"],
            "slots": sorted(set(slots)),
            "delay_minutes": delay_minutes,
            "limit": limit,
        }
        snapshot = usage_snapshot(store, db, policy)
        key = snapshot.get("binding", "publish-calendar:" + account)
        if body.get("binding", key) != key:
            raise ValueError("登录账号已变化，请刷新后重新设置")
        args = (key, encoded(value))
        if store.workspace:
            db.execute("INSERT OR REPLACE INTO directory.preferences(id,data) VALUES (?,?)", args)
        else:
            from .policy import now_iso

            db.execute(
                "INSERT OR REPLACE INTO objects VALUES (?, 'account_calendar', ?, ?)", (*args, now_iso())
            )
    return {**value, "account": account, **snapshot}


def entries(db):
    rows = db.execute("""SELECT data FROM objects WHERE kind='content_release'
        AND json_extract(data,'$.state') IN ('scheduled','waiting_slot')
        AND NOT EXISTS (SELECT 1 FROM actions WHERE kind='publish' AND json_extract(actions.data,'$.content.id')=json_extract(objects.data,'$.content_id'))""")
    return [json.loads(row[0]) for row in rows]


def peers(store, db, account, read):
    if not store.workspace:
        return []
    rows = db.execute(
        """SELECT file,(t.archived=0 AND b.archived=0 AND b.paused=0) FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id
        WHERE t.id!=? AND b.account=?""",
        (store.scope["id"], account),
    )
    result = []
    for row in rows:
        path = store.workspace.root / row[0]
        if path.exists():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as peer:
                if peer.execute("SELECT 1 FROM sqlite_master WHERE name='objects'").fetchone():
                    result.extend(read(peer, bool(row[1])))
    return result


def competing_entries(db, account, active_scope):
    current = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(current[1])
    active = (
        active_scope
        and policy["enabled"]
        and not policy["paused"]
        and policy["modules"]["publish"]
        and policy["limits"]["publish"] > 0
    )
    return [
        r
        for r in entries(db)
        if r.get("account_scope", account) == account
        and (r["state"] == "scheduled" or active and r.get("version", current[0]) == current[0])
    ]


def queue(store, db):
    account = account_key(store, db)

    def summary(connection, _active_scope=True):
        rows = connection.execute("""SELECT r.data,json_extract(c.data,'$.title') FROM objects r LEFT JOIN objects c
            ON c.id=json_extract(r.data,'$.content_id') WHERE r.kind='content_release'
            AND json_extract(r.data,'$.state') IN ('waiting_slot','scheduled')""")
        result = []
        for raw, title in rows:
            release = json.loads(raw)
            if release.get("account_scope") and release["account_scope"] != account:
                continue
            result.append(
                {
                    **{
                        k: release.get(k)
                        for k in (
                            "content_id",
                            "topic_id",
                            "business_id",
                            "publish_at",
                            "reviewed_at",
                            "detail",
                        )
                    },
                    "title": title,
                }
            )
        return result

    return sorted(
        summary(db) + peers(store, db, account, summary),
        key=lambda r: (r["publish_at"] or "9999", r["reviewed_at"] or "", r["content_id"]),
    )


def used_days(store, db, zone, account):
    def attempts(conn, _active_scope=True):
        return [
            row[0]
            for row in conn.execute("""SELECT min(created) FROM actions WHERE kind='publish'
            AND state!='cancelled' GROUP BY coalesce(json_extract(data,'$.publication_reservation_id'),id)""")
        ]

    stamps = attempts(db) + peers(store, db, account, attempts)
    return Counter(datetime.fromisoformat(stamp).astimezone(zone).date() for stamp in stamps)


def quota_available(store, db, policy, now):
    config = settings(store, db, policy)
    if config["revision"] == 0:
        return True  # Existing topic and shared limits already guard uncustomized accounts.
    zone = ZoneInfo(config["timezone"])
    return used_days(store, db, zone, account_key(store, db))[now.astimezone(zone).date()] < config["limit"]


def enforce_limit(store, db, policy):
    now = getattr(store, "execution_now", None) or datetime.now(UTC)
    if not quota_available(store, db, policy, now):
        raise ValueError("已达到账号每日发布额度")


def allocation(store, db, policy, now, release, *, requested=None, preview_at=None):
    config = settings(store, db, policy)
    if (
        not policy["enabled"]
        or policy["paused"]
        or not policy["modules"]["publish"]
        or (store.workspace and store.workspace.blocked(store.scope))
    ):
        return None, "发布已暂停，等待恢复"
    selected_limit = config["limit"] if config["revision"] else None
    if not policy["limits"]["publish"]:
        return None, "运营计划中本主题的每日图文发布上限为 0"
    if not config["limit"]:
        return None, "等待设置可用的发布时段或额度"
    if (
        requested is None
        and config["mode"] == "fixed"
        and not config["slots"]
    ):
        return None, "等待设置可用的发布时段或额度"
    own = [r for r in entries(db) if r["content_id"] != release["content_id"]]
    account = account_key(store, db)
    others_list = peers(store, db, account, lambda peer, active: competing_entries(peer, account, active))
    ordered = (release["reviewed_at"], release["content_id"])
    if any(
        r["state"] == "waiting_slot" and (r["reviewed_at"], r["content_id"]) < ordered
        for r in own + others_list
    ):
        return None, "等待先审核通过的稿件排期"
    zone = ZoneInfo(config["timezone"])
    topic_zone = ZoneInfo(policy["timezone"])
    local = now.astimezone(zone)

    def stamps(rows):
        return [datetime.fromisoformat(r["publish_at"]) for r in rows if r.get("publish_at")]

    reserved = set(stamps(own + others_list))
    account_days = Counter(s.astimezone(zone).date() for s in stamps(own + others_list))
    account_days.update(used_days(store, db, zone, account))
    topic_days = Counter(s.astimezone(topic_zone).date() for s in stamps(own))
    if store.workspace:
        shared = json.loads(
            db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0]
        )
        shared_limit = shared["publish"] if selected_limit is None else selected_limit
        shared_zone = ZoneInfo(shared.get("_timezone", policy["timezone"]))
        shared_days = Counter(s.astimezone(shared_zone).date() for s in stamps(own + others_list))
        principal = release.get("account_id") or principals.publication_owner(db, account)
        for charged_day, count in principals.usage(db, account, "xiaohongshu", principal, "publish").items():
            shared_days[datetime.fromisoformat(charged_day).date()] += count
    from .automatic_schedule import topic_capacity

    if requested is not None:
        slots = (requested.astimezone(zone),)
        allow_past = False
    elif config["mode"] == "delay":
        reviewed = preview_at or release.get("reviewed_at")
        try:
            target = datetime.fromisoformat(reviewed) if reviewed else now
        except (TypeError, ValueError):
            target = now
        first = (target + timedelta(minutes=config["delay_minutes"])).astimezone(zone)
        slots = (first + timedelta(minutes=offset) for offset in range(10081))
        allow_past = True
    else:
        slots = (
            datetime.fromisoformat(
                f"{local.date() + timedelta(days=offset)}T{clock}"
            ).replace(tzinfo=zone)
            for offset in range(366)
            for clock in config["slots"]
        )
        allow_past = False
    for slot in slots:
        day = slot.date()
        utc = slot.astimezone(UTC)
        if (
            (utc <= now and not allow_past)
            or utc in reserved
            or utc.astimezone(zone).replace(tzinfo=None) != slot.replace(tzinfo=None)
        ):
            continue
        if store.workspace and shared_days[slot.astimezone(shared_zone).date()] >= shared_limit:
            if requested is not None:
                return None, f"该账号 {slot.astimezone(shared_zone):%Y-%m-%d} 的共享发布额度已满（每日 {shared_limit} 篇）"
            continue
        topic_day = slot.astimezone(topic_zone).date()
        if account_days[day] >= config["limit"]:
            if requested is not None:
                return None, f"该账号 {day} 的发布额度已满（每日 {config['limit']} 篇）"
            continue
        if topic_days[topic_day] < topic_capacity(policy, topic_day.isoformat(), db):
            return utc.isoformat(), ""
        if requested is not None:
            return None, f"本主题 {topic_day} 的图文发布额度已满（每日 {policy['limits']['publish']} 篇）"
    return None, "当前可排日期额度已满，等待下一个可用时段"


def assign(store, db, policy, now, release, *, preview_at=None):
    from . import publication_sources
    if not publication_sources.can_allocate(db, release, policy):
        release.update(state="needs_attention", detail=publication_sources.CHANGED)
        return
    stamp, reason = allocation(store, db, policy, now, release, preview_at=preview_at)
    release.update(state="scheduled" if stamp else "waiting_slot", publish_at=stamp, detail=reason)


def drain(store, now):
    version, policy = store.policy()
    with store.connection() as db:
        if not db.execute(
            "SELECT 1 FROM objects WHERE kind='content_release' AND (json_extract(data,'$.state')='waiting_slot' OR "
            "(json_extract(data,'$.state')='scheduled' AND json_extract(data,'$.reviewer')='human' AND json_extract(data,'$.version')!=? AND json_extract(data,'$.approval_policy')=?)) LIMIT 1",
            (version, approval_policy(policy)),
        ).fetchone():
            return
        db.execute("BEGIN IMMEDIATE")
        from .policy import stored_policy
        version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        policy = stored_policy(json.loads(raw))
        releases = entries(db)
        for row in releases:
            if (row["state"] == "scheduled" and row.get("version") != version
                    and human_approval_matches(row, policy)
                    and (not row.get("account_scope") or row["account_scope"] == account_key(store, db))):
                db.execute("UPDATE objects SET data=json_set(data,'$.version',?) WHERE id=?",
                           (version, "content-release:" + row["content_id"]))
        waiting = sorted(
            (r for r in releases if r["state"] == "waiting_slot"),
            key=lambda r: (r["reviewed_at"], r["content_id"]),
        )
        for row in waiting:
            if human_approval_matches(row, policy):
                row["version"] = version
            if row.get("version", version) != version:
                row.update(state="needs_attention", detail="运营规则已变化，请重新审核")
            elif row.get("account_scope") and row["account_scope"] != account_key(store, db):
                row.update(state="needs_attention", detail="关联账号已变更，请重新审核")
            else:
                assign(store, db, policy, now, row)
            db.execute(
                "UPDATE objects SET data=? WHERE id=?", (encoded(row), "content-release:" + row["content_id"])
            )
