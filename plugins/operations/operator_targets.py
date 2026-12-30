"""Freeze the scope of a proposed action, while keeping login observations live."""

from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

from .business_run import active
from .operator_decisions import DEPENDENCIES
from .policy import now_iso

CHANNELS = {
    "xiaohongshu": "小红书",
    "zhihu": "知乎",
    "douyin": "抖音",
    "wechat": "微信公众号",
    "bilibili": "B 站",
}
AUTHORIZATION = {
    "publish": "按已审核的稿件版本与目标账号发布",
    "comments": "需要主动评论授权",
    "dm": "按收件范围读取，逐条核对回复授权",
    "follow": "按关注通知授权与审批办理",
    "trial": "按平台能力与原稿件审核策略办理",
    "browse": "只读公开内容",
    "peer_study": "只读搜索小红书同类作品，分析创作方法",
}


def account_identity(db, slot, platform):
    row = db.execute(
        "SELECT evidence FROM directory.account_logins WHERE account_id=? AND platform=?",
        (slot, platform),
    ).fetchone()
    if row and row[0]:
        evidence = json.loads(row[0])
        return (
            evidence.get("account_id", "")
            if evidence.get("state") == "logged_in"
            else ""
        )
    if platform == "xiaohongshu":
        return db.execute(
            "SELECT identity FROM directory.accounts WHERE id=?", (slot,)
        ).fetchone()[0]
    return ""


def target(store, db, stage, slot, policy, day):
    platforms, account, due, content_id = [], "", "", ""
    if stage in ("dm", "follow"):
        from .interaction.authorization import automated_platforms
        platforms = automated_platforms(policy)
    elif stage in ("publish", "comments", "content", "peer_study"):
        platforms = ["xiaohongshu"]
    elif stage == "trial":
        trial = db.execute(
            "SELECT data FROM directory.resources WHERE business_id=? AND kind='candidate' AND id=?",
            (store.scope["business_id"], slot.removeprefix("operator:trial:")),
        ).fetchone()
        if trial:
            row = json.loads(trial[0])
            platforms = [row["platform"]]
            account = "人工发布" if row.get("account") == "人工发布" else ""
    if stage == "dm" and policy.get("scheduled_inboxes"):
        from .scheduled_inboxes import names_for, sources_for
        names = names_for(store, db)
        reads = [names.get(key, "已移除的网站")
                 for key in policy["scheduled_inboxes"] if sources_for(policy, key)]
    else:
        reads = []
    if stage == "publish" and slot.startswith("content-release:"):
        release = db.execute(
            "SELECT data FROM objects WHERE kind='content_release' AND id=?",
            (slot.rsplit(":", 1)[0],),
        ).fetchone()
        if release:
            row = json.loads(release[0])
            account, due, content_id = (
                row.get("account_id", ""),
                row.get("publish_at", ""),
                row["content_id"],
            )
    accounts = {
        platform: account_identity(db, store.scope["account"], platform)
        for platform in platforms
    }
    if account and platforms:
        accounts[platforms[0]] = account
    zone = ZoneInfo(policy["timezone"])
    deadline = datetime.fromisoformat(day + "T" + policy["work_end"]).replace(
        tzinfo=zone
    )
    if stage == "publish":
        deadline = datetime.fromisoformat(day).replace(tzinfo=zone) + timedelta(days=1)
    return {
        "accounts": accounts,
        **({"read_inboxes": reads} if reads else {}),
        "authorization": AUTHORIZATION.get(stage, "业务计划内执行"),
        "window": [policy["work_start"], policy["work_end"]],
        "deadline": deadline.isoformat(),
        "publish_at": due,
        "content_id": content_id,
        "dependencies": sorted(DEPENDENCIES.get(stage, ())),
        "limits": {
            "tokens": policy.get("model_tokens"),
            "drafts": policy.get("draft_goal"),
        },
    }


def register(store, db, row, policy):
    snapshot = db.execute(
        "SELECT data FROM operator_targets WHERE task_id=?", (row["id"],)
    ).fetchone()
    data = target(store, db, row["stage"], row["slot"], policy, row["day"])
    from .operating_goals import effective,read
    objectives=effective(read(db,store.scope["business_id"]),row["day"])
    if objectives:
        data["objectives"]=objectives
    if snapshot:
        if row["state"] not in ("ready", "review"):
            return
        prior = json.loads(snapshot[0])
        decided=row["revision"]>1 and db.execute(
            "SELECT 1 FROM events WHERE kind='operator_plan_change' AND json_extract(data,'$.actor')='operator' "
            "AND json_extract(data,'$.task_id')=? LIMIT 1",(row["id"],)
        ).fetchone()
        if decided or row["state"]=="review":
            data.pop("objectives",None)
            if "objectives" in prior:
                data["objectives"]=prior["objectives"]
        if prior == data:
            return
        if db.execute(
            "SELECT 1 FROM runs WHERE day=? AND stage=? AND slot=?",
            (row["day"], row["stage"], row["slot"]),
        ).fetchone():
            return
        changed = any(
            v and data["accounts"].get(k) != v
            for k, v in prior.get("accounts", {}).items()
        )
        db.execute(
            "UPDATE operator_tasks SET revision=revision+1,updated=?,state=CASE WHEN ? THEN 'review' ELSE state END WHERE id=?",
            (now_iso(), changed, row["id"]),
        )
    db.execute(
        "INSERT OR REPLACE INTO operator_targets VALUES (?,?)",
        (row["id"], json.dumps(data, ensure_ascii=False)),
    )


def presentation(row):
    data = json.loads(row["target"] or "{}")
    accounts = data.get("accounts", {})
    return {
        **data,
        "platform": "、".join([*(CHANNELS.get(k, k) for k in accounts),
                                *(name + "（收件）" for name in data.get("read_inboxes", []))]),
        "account": "、".join(v or "待核对账号" for v in accounts.values()),
        "owner": "运营人员" if row["status"] in ("manual", "review") else "业务 Agent",
    }


def invalidate_account(store, db, platform, new_account):
    """An account change invalidates prior approval even if someone switches back."""
    if not active(store, db):
        return
    slot = store.scope["account"]
    old = account_identity(db, slot, platform)
    if not old and platform == "xiaohongshu":
        old = db.execute(
            "SELECT identity FROM directory.accounts WHERE id=?", (slot,)
        ).fetchone()[0]
    if not old or old == new_account:
        return
    db.execute(
        "INSERT OR REPLACE INTO directory.preferences VALUES (?,?)",
        ("account-change:" + slot + ":" + platform, now_iso()),
    )
    if db.execute(
        "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
    ).fetchone():
        kinds = {
            "zhihu": ("zhihu:reply", "zhihu:follow"),
            "xiaohongshu": ("reply", "follow"),
        }.get(platform)
        if kinds:
            db.execute(
                "UPDATE directory.inbound_messages SET status=CASE WHEN status='review_queued' THEN 'review_verify' ELSE 'review_generate' END,revision=revision+1,"
                "reason='已更换登录账号，请重新审核' WHERE slot=? AND account=? AND kind IN (?,?) "
                "AND status IN ('review_pending','review_approved','review_queued')",
                (slot, old, *kinds),
            )


def synchronize(store, db):
    if not store.workspace:
        return
    with db:
        if not active(store, db):
            return
        prefix = "account-change:" + store.scope["account"] + ":"
        markers = list(
            db.execute(
                "SELECT id,data FROM directory.preferences WHERE substr(id,1,?)=?",
                (len(prefix), prefix),
            )
        )
        for key, stamp in markers:
            prior = db.execute(
                "SELECT created FROM objects WHERE id=?", (key,)
            ).fetchone()
            if prior and prior[0] >= stamp:
                continue
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            if not active(store, db):
                return
            if db.execute(
                "SELECT 1 FROM objects WHERE id=? AND created>=?", (key, stamp)
            ).fetchone():
                continue
            platform = key[len(prefix) :]
            reset_targets(store, db, platform, stamp)
            db.execute(
                "INSERT OR REPLACE INTO objects VALUES (?,'account_change','{}',?)",
                (key, stamp),
            )


def reset_targets(store, db, platform, stamp):
    from .review_policy import hold_manuscript

    reason = "平台登录账号已变化，请核对目标账号并重新审核"
    if platform == "xiaohongshu":
        rows = db.execute(
            "SELECT id,json_extract(data,'$.content_id') FROM objects WHERE kind='content_release' "
            "AND created<? AND json_extract(data,'$.state') IN ('scheduled','waiting_slot') AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.kind='publish' AND json_extract(a.data,'$.content.id')=json_extract(objects.data,'$.content_id') AND a.state IN ('executing','unknown','submitted','published','confirmed'))",
            (stamp,),
        ).fetchall()
        for key, content in rows:
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.state','cancelled','$.detail',?,"
                "'$.revision',json_extract(data,'$.revision')+1) WHERE id=?",
                (reason, key),
            )
            hold_manuscript(db, content, reason)
    db.execute(
        """UPDATE operator_tasks SET state=CASE WHEN stage='publish' THEN 'cancelled' ELSE 'review' END,
                  reason=?,revision=revision+1,updated=? WHERE epoch=? AND updated<? AND state IN ('ready','review')
                  AND id IN (SELECT task_id FROM operator_targets,json_each(operator_targets.data,'$.accounts') WHERE key=?)
                  AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.day=operator_tasks.day AND r.slot=operator_tasks.slot
                                  AND r.stage=operator_tasks.stage)""",
        (reason, now_iso(), store.scope["run_epoch"], stamp, platform),
    )
    new_account = account_identity(db, store.scope["account"], platform)
    db.execute(
        "UPDATE operator_targets SET data=json_set(data,?,?) WHERE task_id IN "
        "(SELECT id FROM operator_tasks WHERE epoch=? AND state='review' AND reason=?) "
        "AND json_type(data,?) IS NOT NULL",
        (
            "$.accounts." + platform,
            new_account,
            store.scope["run_epoch"],
            reason,
            "$.accounts." + platform,
        ),
    )
    db.execute(
        """UPDATE commands SET state='cancelled' WHERE state='queued'
                  AND kind IN ('message_review','interact','publish')
                  AND coalesce(json_extract(payload,'$.platform'),'xiaohongshu')=?
                  AND id IN (SELECT id FROM assistant_command_birth WHERE julianday(created)<julianday(?))""",
        (platform, stamp),
    )
    db.execute(
        "UPDATE actions SET state='cancelled' WHERE state='queued' AND id IN "
        "(SELECT action_id FROM commands WHERE state='cancelled')"
    )
    from .workspace_execution import sync_actions

    sync_actions(store, db)


def check_target(store, db, row, stage):
    if (
        stage not in ("trial", "publish", "comments", "follow", "dm", "peer_study")
        or row["state"] != "ready"
    ):
        return True
    record = db.execute(
        "SELECT data FROM operator_targets WHERE task_id=?", (row["id"],)
    ).fetchone()
    if not record:
        return True
    for platform, expected in json.loads(record[0])["accounts"].items():
        if not expected or expected == "人工发布":
            continue
        actual = account_identity(db, store.scope["account"], platform)
        if actual and expected != actual:
            db.execute(
                "UPDATE operator_tasks SET state='review',revision=revision+1,reason=?,updated=? WHERE id=?",
                ("平台账号已变化，请核对当前登录账号", now_iso(), row["id"]),
            )
            return False
    return True


def purpose(store, db, stage, slot, policy, label):
    if stage=="learn":
        return store.learning_gap["question"]
    if stage in ("trial", "platform_study"):
        saved = db.execute(
            "SELECT data FROM directory.resources WHERE business_id=? AND kind='candidate' AND id=?",
            (store.scope["business_id"], slot.split(":")[-1]),
        ).fetchone()
        if saved:
            item = json.loads(saved[0])
            if stage == "trial":
                return f"{item['name']} · {item['trial_task']}。{item.get('replaces', '使用当日写稿额度')}"
            return f"{item['name']} · {item['reason']}"
    return f"{label} · {policy.get('goal') or store.scope['name']}"
