"""One record per received platform message. The action ledger owns delivery evidence."""

import json

from .message_storage import initialize, message_id, owner, table
from .policy import now_iso
from . import phone_replies, shared_inbox

KINDS = ("reply", "dm", "follow")
STATE = """CASE WHEN status!='action' THEN status
 WHEN delivery='confirmed' AND kind='follow' THEN 'followed'
 WHEN delivery='confirmed' THEN 'replied'
 WHEN delivery IN ('queued','executing') THEN 'sending'
 WHEN delivery IN ('unknown','submitted') OR delivery IS NULL THEN 'verify'
 ELSE 'manual' END"""
STATES = ("auto", "manual", "working", "phone_assigned", "phone_returned", "sending", "verify",
          "replied", "handled", "archived", "followed", "ignored", "site_checking")


class Conflict(ValueError):
    pass


def slot_for(store, db):
    if store.workspace:
        return db.execute(
            "SELECT account FROM directory.businesses WHERE id=?", (store.scope["business_id"],)
        ).fetchone()[0]
    return ""


def read_items(store, kind, account, items, *, auto, day, platform="xiaohongshu", dm_version=None, notification_check=None,
               site_version=None):
    if platform != "xiaohongshu":
        kind = platform + ":" + kind
    initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if notification_check is not None:
            from .notification_intake import verify_tab
            verify_tab(store, db, kind, account, notification_check)
        slot = slot_for(store, db)
        if dm_version is not None:
            from .direct_messages import verify_access
            verify_access(store,db,{"policy_version":dm_version,"operator_dm":"receive"})
        if store.workspace:
            registered = db.execute("SELECT identity FROM directory.accounts WHERE id=?", (slot,)).fetchone()
            if slot != store.scope["account"] or (platform == "xiaohongshu" and registered and registered[0] and registered[0] != account):
                raise ValueError("业务关联账号或实际登录账号已变化，请刷新")
            if platform != "xiaohongshu":
                _verify_platform(store, db, platform, slot, account, site_version, auto)
        if kind == "reply":
            from .reply_variants import resolve

            items = resolve(db, table(store), slot, account, items)
        accepted, _ = _record_items(store, db, slot, account, kind, items, auto, day)
        return accepted


def record_reviewed_comments(store, db, site, account, items, day):
    """The held-page caller validates the review inside this same write transaction."""
    slot = slot_for(store, db)
    _notification_identity(db, site, slot, account)
    kind = site + ":reply"
    # A later preview can never overwrite evidence for an already claimed message.
    _, added = _record_items(store, db, slot, account, kind, items, False, day, new_only=True)
    return {"added": added, "skipped": len(items) - added}


def _record_items(store, db, slot, account, kind, items, auto, day, *, new_only=False, new_ids=None):
    from .run_scope import annotate

    accepted = []
    added = 0
    for item in items:
        target = item.get("id")
        if (
            not isinstance(target, str)
            or not target.strip()
            or (kind == "dm" and item.get("inbound") is not True)
            or (kind == "follow" and item.get("follows_me") is not True)
        ):
            continue
        ident = message_id(slot, account, kind, target)
        if store.workspace:
            claim = db.execute(
                "SELECT topic_id FROM directory.account_claims WHERE account_id=? AND kind=? AND target=?",
                (slot, kind, target),
            ).fetchone()
            if claim and claim[0] != owner(store):
                continue
        stamp = now_iso()
        inserted = db.execute(
            f"INSERT OR IGNORE INTO {table(store)}(id,slot,account,kind,target,topic,status,item,created,updated) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                slot,
                account,
                kind,
                target,
                owner(store),
                "auto",
                json.dumps(annotate(store, {**item, "day": day})),
                stamp,
                stamp,
            ),
        )
        if new_only and not inserted.rowcount:
            continue
        added += inserted.rowcount
        if new_ids is not None and inserted.rowcount:
            new_ids.append(ident)
        row = db.execute(f"SELECT topic,status,item FROM {table(store)} WHERE id=?", (ident,)).fetchone()
        shared_inbox.web(store, db, kind, ident, item, row["topic"])
        if row["topic"] != owner(store):
            continue
        if kind == "dm" and json.loads(row["item"]).get("thread_id") != item.get("thread_id"):
            raise Conflict("私信标识对应多个会话，请在平台处理")
        if store.workspace:
            db.execute(
                "INSERT OR IGNORE INTO directory.account_claims VALUES(?,?,?,?,'')",
                (slot, kind, target, owner(store)),
            )
        if kind == "follow" and item.get("already_following") and row["status"] in ("auto","manual","working"):
            db.execute(f"UPDATE {table(store)} SET status='followed',reason='平台已显示关注关系',revision=revision+1,updated=? WHERE id=?", (stamp, ident))
        elif row["status"] == "auto":
            if not auto:
                divert(store, db, ident, "仅接收消息，等待人工处理")
            else:
                accepted.append(item)
        payload = {**json.loads(row["item"]), **item}
        if "reply_target" in payload and "reply_target" not in item:
            del payload["reply_target"]
        if json.loads(row["item"]) != payload:
            db.execute(
                f"UPDATE {table(store)} SET item=?,updated=?,revision=revision+1 WHERE id=?",
                (json.dumps(payload), stamp, ident),
            )
    return accepted, added


def pending(store, account, kind, *, auto):
    """Retry durable work even when a previous viewport has scrolled out of view."""
    with store.connection() as db:
        args = (owner(store), slot_for(store, db), account, kind)
        match = " WHERE topic=? AND slot=? AND account=? AND kind=? AND status='auto'"
        if not auto:
            db.execute(
                f"UPDATE {table(store)} SET status='manual',reason='仅接收消息，等待人工处理',"
                "revision=revision+1,updated=?" + match,
                (now_iso(), *args),
            )
            return []
        rows = db.execute(f"SELECT item FROM {table(store)}" + match + " ORDER BY rowid LIMIT 30", args)
        return [json.loads(r[0]) for r in rows]


def divert(store, db, ident, reason):
    db.execute(
        f"UPDATE {table(store)} SET status='manual',reason=?,revision=revision+1,updated=? "
        "WHERE id=? AND topic=? AND status='auto'",
        (reason, now_iso(), ident, owner(store)),
    )


def quota_wait(store, account, kind):
    with store.connection() as db:
        reason = "本轮回复额度已用完，保留到后续排期"
        db.execute(
            f"UPDATE {table(store)} SET reason=?,updated=?,revision=revision+1 "
            "WHERE slot=? AND topic=? AND account=? AND kind=? AND status='auto' AND reason!=?",
            (reason, now_iso(), slot_for(store, db), owner(store), account, kind, reason),
        )


def record_decision(store, account, kind, target, *, reason="", reply="", human=False):
    with store.connection() as db:
        ident = message_id(slot_for(store, db), account, kind, target)
        db.execute(
            f"UPDATE {table(store)} SET reason=?,reply=?,updated=?,revision=revision+1 WHERE id=? AND topic=? AND status='auto' AND (reason!=? OR reply!=?)",
            (reason, reply, now_iso(), ident, owner(store), reason, reply),
        )
        if human:
            divert(store, db, ident, reason)


def reserve(store, db, action, identity, *, operator=False):
    if action["kind"] not in KINDS:
        return True
    ident = message_id(slot_for(store, db), action["account_id"], action["kind"], action["target"])
    row = db.execute(f"SELECT topic,status,action_id FROM {table(store)} WHERE id=?", (ident,)).fetchone()
    if not row:
        # Older direct callers may reserve without a preceding inventory pass.
        stamp = now_iso()
        db.execute(
            f"INSERT INTO {table(store)}(id,slot,account,kind,target,topic,status,item,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                slot_for(store, db),
                action["account_id"],
                action["kind"],
                action["target"],
                owner(store),
                "auto",
                json.dumps(action.get("item", {})),
                stamp,
                stamp,
            ),
        )
    return bool(
        db.execute(
            f"UPDATE {table(store)} SET status='action',action_id=?,reply=?,reason=?,updated=?,revision=revision+1 "
            "WHERE id=? AND topic=? AND (status='auto' OR (? AND status IN ('manual','working')))",
            (identity, action.get("text", ""), action.get("reason", ""), now_iso(), ident, owner(store), operator),
        ).rowcount
    )


def handover_revision(store):
    # The last check is stamped with the command's original revision, not the
    # time its reply arrived. A stale finding of absence cannot enable a retry.
    if not store.workspace:
        return "0"
    return """CASE WHEN m.status IN ('review_approved','review_verify') AND m.action_id=''
        AND m.kind IN ('reply','follow','zhihu:reply','zhihu:follow')
        THEN coalesce((SELECT max(p.revision) FROM directory.phone_control_slots p
            WHERE p.slot=m.slot AND p.revision>coalesce(json_extract(m.history,'$[#-1].phone_revision'),0)),0)
        ELSE 0 END"""


def projection(store):
    return (
        f"(SELECT records.*, {STATE} AS state FROM (SELECT m.*,m.rowid AS cursor,{handover_revision(store)} AS phone_recheck,"
        f"a.state AS delivery,a.result AS receipt FROM {table(store)} m "
        "LEFT JOIN main.actions a ON a.id=m.action_id AND m.topic=?) records)"
    )


def _verify_platform(store, db, platform, slot, account, version, auto):
    if platform not in ("zhihu", "weibo"):
        from .site_notifications import verify
        if auto or version is None:
            raise ValueError("网页收件需要用户选择和当前计划版本")
        verify(store, db, platform, version, account)
    _notification_identity(db, platform, slot, account)


def check_notification_identity(db, platform, slot, account):
    key = f"notification-identity:{platform}:{slot}"
    if platform != "zhihu":
        previous = db.execute("SELECT data FROM directory.preferences WHERE id=?", (key,)).fetchone()
        if previous and previous[0] != account:
            label = "微博" if platform == "weibo" else "平台"
            raise ValueError(label + "登录账号与当前业务上次收件账号不一致，请切回原账号")
    return key


def _notification_identity(db, platform, slot, account):
    key = check_notification_identity(db, platform, slot, account)
    db.execute("INSERT OR REPLACE INTO directory.preferences VALUES (?,?)", (key, account))


def account_query(store, kind="", state="", platform=""):
    if not store.workspace:
        return query(store, kind, state, platform)
    condition, args = filters(kind, state, platform)
    # The action and its receipt belong to the handling topic. For peers, use the
    # account-wide action ledger so a confirmed reply isn't shown as unverified.
    source = (
        f" FROM (SELECT records.*, {STATE} AS state FROM ("
        f"SELECT m.*,m.rowid AS cursor,{handover_revision(store)} AS phone_recheck,t.name AS owner_topic,m.topic!=? AS read_only,"
        "CASE WHEN m.topic=? THEN a.state ELSE shared.state END AS delivery,a.result AS receipt "
        "FROM directory.inbound_messages m JOIN directory.businesses b ON b.account=m.slot "
        "JOIN directory.accounts acct ON acct.id=b.account JOIN directory.topics t ON t.id=m.topic "
        "LEFT JOIN main.actions a ON a.id=m.action_id AND m.topic=? "
        "LEFT JOIN directory.account_actions shared ON shared.topic_id=m.topic "
        "AND shared.action_id=m.action_id AND shared.account_id=m.slot "
        "LEFT JOIN directory.preferences ext ON ext.id='notification-identity:'||substr(m.kind,1,instr(m.kind,':'))||m.slot "
        "WHERE b.id=? AND t.business_id=b.id AND ((instr(m.kind,':')>0 AND m.account=ext.data) OR (instr(m.kind,':')=0 AND ((acct.identity!='' AND acct.identity=m.account) "
        "OR (m.topic=? AND (acct.identity='' OR m.account='')))))) records) WHERE 1=1"
    )
    topic = owner(store)
    return source + condition, [topic, topic, topic, store.scope["business_id"], topic, *args]


def filters(kind, state, platform=""):
    from .message_review import DISPLAY, STAGES
    if kind not in ("", *KINDS, "reaction") or state not in ("", "attention", *STATES, *("flow_" + s for s in STAGES)):
        raise ValueError("消息筛选无效")
    from .site_notifications import site_id
    if platform not in ("", "xiaohongshu", "zhihu", "weibo") and not site_id(platform):
        raise ValueError("消息平台无效")
    where, args = [], []
    if platform == "xiaohongshu":
        where.append("instr(kind,':')=0")
    elif platform:
        where.append("kind LIKE ?")
        args.append(platform + ":%")
    if kind:
        where.append("substr(kind,instr(kind,':')+1)=?")
        args.append(kind)
    if state.startswith("flow_"):
        where.append("(" + DISPLAY + ")=?")
        args.append(state[5:])
    elif state == "attention":
        where.append("state IN ('manual','working','site_checking','phone_assigned','phone_returned')")
    elif state:
        where.append("state=?")
        args.append(state)
    return "".join(" AND " + f for f in where), args


def query(store, kind="", state="", platform=""):
    condition, args = filters(kind, state, platform)
    return " FROM " + projection(store) + " WHERE topic=?" + condition, [owner(store), owner(store), *args]


def listing(store, kind="", state="", before=0, *, account_view=False, platform="", page=None):
    from .message_time import listing_page
    initialize(store)
    if state == "transferred":
        from .message_actions import transfers

        return transfers(store, kind, before, platform, notifications_only=account_view, page=page)
    source, args = (account_query if account_view else query)(store, kind, state, platform)
    if account_view:
        source += " AND substr(kind,instr(kind,':')+1) IN ('reply','follow','reaction')"
    with store.connection() as db:
        db.execute("BEGIN")
        rows, info = listing_page(db, source, args, before, page)
        items = [present(r) for r in rows]
        if account_view and store.workspace:
            from .site_reply import list_states
            labels = list_states(store, db, rows)
            for item in items:
                if item["id"] in labels:
                    item["draft_state"] = labels[item["id"]]
    return {**info, "items": items}


def _history(row):
    events = json.loads(row["history"])
    for event in events:
        if event.get("event") == "site_send":
            event.pop("approval_proof", None)
        if event.get("event") == "phone_edited":
            event.pop("binding", None)
        if event.get("event") == "phone_preview":
            event.pop("display_proof", None)
            event.pop("display_revision", None)
    return events


def present(row, detailed=False):
    item = json.loads(row["item"])
    result = {
        k: row[k]
        for k in (
            "id",
            "kind",
            "account",
            "target",
            "state",
            "reason",
            "reply",
            "action_id",
            "created",
            "updated",
        )
    }
    platform, _, source = row["kind"].partition(":")
    result.update(
        platform=platform if source else "xiaohongshu",
        kind=source or row["kind"],
        platform_time=item.get("platform_time", ""),
        platform_time_sort=item.get("platform_time_sort"),
        text=item.get("text", ""),
        url=item.get("url", ""),
        revision=f"{row['revision']}:{row['delivery'] or ''}",
    )
    from .message_review import display_state, review_record, retry_available, HANDOVER
    if source and platform != "zhihu":
        result.update(flow_state=None, platform_name=item.get("platform_name", ""))
    else:
        result["flow_state"] = display_state(result["kind"], row["state"], row["action_id"])
    if "phone_recheck" in row.keys() and row["phone_recheck"]:
        result["phone_recheck"] = True
        result["flow_state"] = "verify"
        result["reason"] = HANDOVER
        result["revision"] += f":phone-{row['phone_recheck']}"
    elif row["status"] == "review_verify" and json.loads(row["history"])[-1].get("web_recheck_at"):
        result["web_recheck"] = True
    if detailed and row["status"] in (
        "needs_answer", "follow_up", "review_pending",
        "review_approved",
        "review_queued",
        "review_verify",
        "handled",
    ):
        result["proposal"] = review_record(row) or None
        result["can_retry"] = retry_available(row)
    if "read_only" in row.keys():
        result.update(read_only=bool(row["read_only"]), owner_topic=row["owner_topic"])
    if row["kind"] == "follow":
        result.update(follows_me=item.get("follows_me"), already_following=item.get("already_following"))
    if detailed:
        result.update(history=_history(row), receipt=json.loads(row["receipt"] or "{}"))
    return result


def lookup(store, db, ident, *, account_view=False):
    source, args = account_query(store) if account_view else query(store)
    row = db.execute("SELECT *" + source + " AND id=?", (*args, ident)).fetchone()
    if not row:
        raise KeyError("当前主题没有这条消息")
    return row


def detail(store, ident, *, account_view=False):
    initialize(store)
    with store.connection() as db:
        if ident.startswith("transfer-"):
            from .message_actions import transfer_detail

            return transfer_detail(db, ident)
        try:
            row = lookup(store, db, ident, account_view=account_view)
        except KeyError:
            alias = legacy_id(store, ident)
            if not alias:
                raise
            row = lookup(store, db, alias, account_view=account_view)
        result = present(row, True)
        if result.get("read_only"):
            return result
        if account_view and result["platform"] not in ("xiaohongshu", "zhihu") and result["kind"] == "reply":
            from . import site_reply_checks, site_delivery
            if delivery := site_delivery.status(db, row):
                result["site_delivery"] = delivery
            from .site_reply import offer
            if suggestion := offer(store, db, row):
                result["site_reply"] = suggestion
            if any(item.get("event")=="site_conclude" for item in result["history"]):
                result["site_results"] = site_reply_checks.history(store,db,row)
        if result.get("proposal"):
            from .execution.lost_window import notification_offer
            from .execution.notification_quality import progress
            if steps := progress(store, db, row):
                result["review_steps"] = steps
            if lost := notification_offer(store, db, row):
                result["lost_window"] = lost
        if store.workspace and row["kind"] == "reply":
            result["observations"] = shared_inbox.sources(db, row)
            offer = phone_replies.offer(store, db, row, result["observations"])
            if offer:
                from . import phone_reply_checks
                result["phone_reply"] = offer
                result["reason"] = phone_reply_checks.reason(offer, result["reason"])
        if row['kind'] == 'follow':
            from .follower_messages import eligibility
            result['matching_terms'], result['follow_disabled_reason'] = eligibility(store, db, row, store.policy()[1])
        if row["action_id"]:
            from .execution import action_revisions
            action = db.execute(
                "SELECT * FROM actions WHERE id=?", (row["action_id"],)
            ).fetchone()
            fields = ("id", "kind", "version", "day", "state", "result")
            result["action"] = action_revisions.present(store, action, fields) if action else None
        return result


def admit(store, db, action, *, dm_request, follow_request):
    """Bind a manual reservation to the exact message seen by the operator."""
    if action["kind"] == "dm" and dm_request is None:
        raise ValueError("私信需要人工逐条确认")
    if dm_request is not None:
        from .direct_messages import require_match
        require_match(store, db, action, dm_request)
    elif follow_request is not None:
        from .follower_messages import check_revision
        check_revision(store, db, action, follow_request)
    else:
        return can_reserve(store, db, action)
    return True


def can_reserve(store, db, action, *, retry_id=None):
    if action["kind"] not in KINDS:
        return True
    ident = message_id(slot_for(store, db), action["account_id"], action["kind"], action["target"])
    row = db.execute(f"SELECT topic,status,action_id FROM {table(store)} WHERE id=?", (ident,)).fetchone()
    if not row:
        return retry_id is None
    if row["topic"] != owner(store):
        return False
    return (row["status"] == "action" and row["action_id"] == retry_id) if retry_id else row["status"] == "auto"


def legacy_id(store, ident):
    initialize(store)
    with store.connection() as db:
        row = db.execute(
            f"SELECT id FROM {table(store)} WHERE topic=? AND (id=? OR action_id=? OR EXISTS (SELECT 1 FROM "
            "json_each(history) WHERE json_extract(value,'$.event')='legacy' AND json_extract(value,'$.id')=?))",
            (owner(store), ident, ident, ident),
        ).fetchone()
    return row[0] if row else None


def inbox_records(store, day=None, limit=None):
    """Project the existing report/snapshot contract from canonical messages and other work items."""
    initialize(store)
    source, args = query(store)
    source += " AND kind!='dm'"
    with store.connection() as db:
        rows = db.execute(
            "SELECT *"
            + source
            + " AND (? IS NULL OR json_extract(item,'$.day')=?) ORDER BY cursor DESC LIMIT ?",
            (*args, day, day, -1 if limit is None else limit),
        ).fetchall()
        others = db.execute(
            "SELECT * FROM objects WHERE kind='inbox' AND json_extract(data,'$.kind') ='comment' "
            "AND (? IS NULL OR json_extract(data,'$.day')=?) ORDER BY rowid DESC LIMIT ?",
            (day, day, -1 if limit is None else limit),
        ).fetchall()
    result = [{**json.loads(r["data"]), "id": r["id"], "created": r["created"]} for r in others]
    for row in rows:
        state = "needs_review" if row["state"] in ("manual", "working", "phone_assigned", "phone_returned") else row["state"]
        result.append(
            {
                **json.loads(row["item"]),
                "id": row["id"],
                "state": state,
                "kind": row["kind"],
                "account_id": row["account"],
                "reason": row["reason"],
                "legacy_state": json.loads(row["item"]).get("state"),
                "created": row["created"],
            }
        )
    return sorted(result, key=lambda r: r["created"], reverse=True)[:limit]


def record_scheduled(store, db, site, account, groups, day):
    """Keep each verified site's categories and identity in the same transaction."""
    slot = slot_for(store, db)
    _notification_identity(db, site, slot, account)
    total, candidates = 0, []
    for source, items in groups.items():
        _, added = _record_items(store, db, slot, account, site + ":" + source, items, False, day,
                                 new_ids=candidates if source == "reply" else None)
        total += added
    return total, candidates
