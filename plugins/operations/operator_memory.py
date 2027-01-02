"""Evidence and operator choices shared by topics of a single business."""

import hashlib
import json
import re
from datetime import timedelta, date

from .business_run import active
from .policy import now_iso
from .store import encoded

CATEGORIES = {"行业知识", "受众反馈", "内容实验", "平台特点", "视觉风格", "长期偏好"}


def identity(*parts):
    return hashlib.sha256(encoded(parts).encode()).hexdigest()


def records(db, business, kind):
    if kind == "weekly":
        return [json.loads(row[0]) for row in db.execute(
            """SELECT CASE WHEN json_extract(w.data,'$.archived_evidence')=1
               THEN coalesce(a.data,w.data) ELSE w.data END
               FROM resources w LEFT JOIN resources a ON a.business_id=w.business_id
               AND a.kind='retired_weekly' AND a.id=w.id
               WHERE w.business_id=? AND w.kind='weekly' ORDER BY w.created DESC,w.id""", (business,))]
    return [
        json.loads(r[0])
        for r in db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind=? ORDER BY created DESC,id",
            (business, kind),
        )
    ]


def save(db, business, kind, row):
    if kind in {"experience", "candidate"}:
        db.execute(
            "INSERT OR IGNORE INTO resources(business_id,kind,id,data,created) "
            "SELECT business_id,kind||'_version',id||':'||json_extract(data,'$.revision'),data,created "
            "FROM resources WHERE business_id=? AND kind=? AND id=?",
            (business, kind, row["id"]),
        )
    db.execute(
        "INSERT INTO resources VALUES (?,?,?,?,?) ON CONFLICT(business_id,kind,id) "
        "DO UPDATE SET data=excluded.data,created=excluded.created",
        (business, kind, row["id"], encoded(row), now_iso()),
    )


def observation(store, category, statement, evidence, platform, assets, key):
    return {
        "id": key,
        "topic_id": store.scope["id"],
        "category": category,
        "statement": statement[:800],
        "evidence": evidence,
        "platform": platform,
        "assets": list(assets),
        "status": "observing",
        "revision": 1,
        "created": now_iso(),
    }


def remember(store, category, statement, evidence, *, platform="", assets=(), key=None):
    if (
        not store.workspace
        or not isinstance(category, str)
        or category not in CATEGORIES
        or not isinstance(statement, str)
        or not statement.strip()
    ):
        return
    business = store.scope["business_id"]
    key = key or identity(category, statement, evidence)
    row = observation(store, category, statement, evidence, platform, assets, key)
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if active(store, db):
            db.execute(
                "INSERT OR IGNORE INTO resources VALUES (?,?,?,?,?)",
                (business, "experience", key, encoded(row), row["created"]),
            )


def terms(text):
    text = text.lower()
    words = set(re.findall(r"[a-z0-9]+", text))
    for phrase in re.findall(r"[\u4e00-\u9fff]+", text):
        words.update(phrase[i : i + 2] for i in range(max(1, len(phrase) - 1)))
    return words


def retrieve(store, day, query, *, platform="", db=None, trial=None):
    if not store.workspace or (store.workspace.blocked(store.scope) if db is None else not active(store, db)):
        return []
    from .learning.index import candidates
    from .trial_periods import verified

    keywords = terms(query)
    for group in (("配色","色彩","颜色"),("排版","版式","布局"),("回访","复访"),("用户提问","顾客咨询","客户问题"),("口吻","语气","表达风格")):
        if any(word in query for word in group):
            for word in group:
                keywords.update(terms(word))
    review = identity("platform_review", trial["id"], trial["last_review"]) if trial and trial.get("metric_ids") and trial.get("last_review") else ""
    manual = bool(trial and trial["account"] == "人工发布")
    rows = candidates(store, day, query, platform, keywords, db=db, review=review, manual=manual)
    from .learning.evidence import conflicts, provenance

    disputed = conflicts(rows, day)
    matches = []
    for row in rows:
        if row["id"] in disputed or row.get("unverified_metric"):
            continue
        # Exact-match replies can only be used by the authorization check in faq().
        if row.get("question") or row["status"] in ("removed", "expired"):
            continue
        if row.get("valid_until") and row["valid_until"] < day:
            continue
        if row.get("topic_only") and row["topic_id"] != store.scope["id"]:
            continue
        if row["status"] != "adopted" and not (
            row.get("trial_task_id")
            and row.get("trial_day") == day
            and row["topic_id"] == store.scope["id"]
            and row.get("trial_task_id") == getattr(store, "plan_task_id", None)
        ):
            continue
        if row["platform"] and row["platform"] != platform:
            continue
        score = len(terms(row["statement"] + " " + row.get("question", "")) & keywords)
        if (
            score
            or row["id"] == review
            or row["category"] == "长期偏好"
            or (row["category"] == "视觉风格" and "封面" in query)
            or row.get("trial_day") == day
        ):
            source = provenance(row, day)
            if row.get("guidance") == "avoid" and row["category"] != "长期偏好" and verified(row):
                continue
            matches.append(
                (score * source["weight"] + source["weight"], {**row, **source})
            )
    matches.sort(key=lambda pair: (pair[1].get("trial_day") != day, pair[1]["id"] != review, -pair[0]))
    result = []
    for _, row in matches[:5]:
        item = {
            k: row[k]
            for k in (
                "id",
                "category",
                "statement",
                "platform",
                "assets",
                "revision",
                "source_type",
                "stale",
            )
        }
        item["evidence"] = row["evidence"][:4]
        item["choice_reason"] = row.get("choice_reason", "")
        for key in ("conditions", "counterexample"):
            if row.get(key):
                item[key] = row[key]
        if row.get("experiment") and row.get("trial_day") == day:
            item["experiment"] = row["experiment"]
        result.append(item)
    return result


def _change_experience(row, action, body, day):
    if row["status"] == "removed":
        raise ValueError("该经验已删除")
    if action == "remove":
        return {k: row[k] for k in ("id", "revision", "topic_id")} | {
            "status": "removed"
        }
    if action == "expire":
        row.update(status="expired", trial_day=None, trial_task_id=None)
    elif action == "edit":
        statement = body.get("statement")
        limit = 500 if row.get("question") else 800
        if not isinstance(statement, str) or not 1 <= len(statement.strip()) <= limit:
            raise ValueError(f"请输入 1 至 {limit} 字的有效内容")
        if statement.strip() != row["statement"]:
            row.update(observations=[], guidance="observe", comparisons=[])
            row.pop("experiment", None)
            row.pop("outcome", None)
            row.update(trial_task_id=None, trial_day=None, metric_ids=[], conclusion="")
        row["statement"] = statement.strip()
        if row.get("question"):
            row["status"] = "observing"
        if "valid_until" in body:
            row["valid_until"] = expiry(body)
        if "choice_reason" in body:
            row["choice_reason"] = str(body["choice_reason"])[:400]
    elif action in ("adopt", "observe", "trial"):
        if action == "trial" and row.get("trial_day") == day:
            raise ValueError("今天已有这条经验的试验，请先核对原安排")
        if action != "observe" and row.get("valid_until") and row["valid_until"] < day:
            raise ValueError("请先核对过期经验并更新有效期")
        row.update(
            status="adopted" if action == "adopt" else "observing",
            trial_day=day if action == "trial" else None,
            trial_task_id=None if action == "trial" else row.get("trial_task_id"),
            review_on=row.get("review_on")
            or (date.fromisoformat(day) + timedelta(days=7)).isoformat(),
        )
        if action == "adopt":
            row["confirmed_at"] = now_iso()
        if action == "observe":
            row["guidance"] = "observe"
        if action == "trial":
            from .learning.account_scope import owner
            from .operator_experiments import specification

            # A repeat trial starts a fresh observation series, not a new author.
            if account := owner(row):
                row["trial_account"] = account
            row["trial_epoch"] = body["epoch"]
            row["experiment"] = specification(row, body, day)
            row.update(
                observations=[],
                guidance="observe",
                comparisons=[],
                metric_ids=[],
                conclusion="",
            )
            row.pop("last_review", None)
            row.pop("outcome", None)
    else:
        raise ValueError("请选择有效操作")
    return row


def experience_owner(store, key):
    with store.workspace.connection() as db:
        row = db.execute(
            "SELECT json_extract(data,'$.topic_id') FROM resources "
            "WHERE business_id=? AND kind='experience' AND id=?",
            (store.scope["business_id"], key),
        ).fetchone()
    if not row:
        raise ValueError("当前业务没有此经验")
    return store.workspace.store(store.scope["business_id"], row[0])


def decide(store, kind, key, body):
    from .policy import local_day
    from . import experiment_assignment

    business = store.scope["business_id"]
    action = body.get("action")
    trial = kind == "experience" and action == "trial"
    if kind == "experience" and action in ("trial", "cancel_trial", "refresh_metrics"):
        store = experience_owner(store, key)
    day = local_day(store.policy()[1])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db) or body.get("epoch") != store.scope["run_epoch"]:
            raise ValueError("业务已切换，请刷新")
        saved = db.execute(
            "SELECT data FROM directory.resources WHERE business_id=? AND kind=? AND id=?",
            (business, kind, key),
        ).fetchone()
        if not saved:
            raise ValueError("当前业务没有此记录")
        row = json.loads(saved[0])
        if row["revision"] != body.get("revision"):
            raise ValueError("记录已变化，请刷新")
        if row.get("unverified_metric") and action in ("adopt", "trial"):
            raise ValueError("原指标依据已失效，请先核对新读数")
        if trial:
            from .learning import account_scope

            if not account_scope.matches(row, account_scope.current(db, store.scope, row.get("platform"))):
                raise ValueError("尚未核对原试验账号，请先在运营平台核对登录身份")
        if kind == "candidate":
            from .platform_discovery import transition

            transition(row, action, day)
        elif action == "cancel_trial":
            row = experiment_assignment.cancel(store, db, row, body, day)
        elif action == "refresh_metrics":
            from .learning import daily_comparisons
            row = daily_comparisons.refresh(store, db, row, body)
        else:
            row = _change_experience(row, action, body, day)
        row.update(revision=row["revision"] + 1, last_action=action)
        save(db, business, kind, row)
        if action == "remove":
            db.execute(
                "DELETE FROM directory.resources WHERE business_id=? AND kind='experience_version' "
                "AND json_extract(data,'$.id')=?",
                (business, key),
            )
        if trial:
            experiment_assignment.attach(store, db, day, store.scope["run_epoch"], key=key)
            row = json.loads(
                db.execute(
                    "SELECT data FROM directory.resources WHERE business_id=? "
                    "AND kind='experience' AND id=?",
                    (business, key),
                ).fetchone()[0]
            )
    if kind == "candidate" and action == "enroll":
        from .login_status import catalog
        from .platform_discovery import login_ready

        login = next(
            (r for r in catalog(store)["platforms"] if r["id"] == row["platform"]), None
        )
        if (
            login
            and login.get("observed_state") == "logged_in"
            and not login.get("account_mismatch")
        ):
            login_ready(store, row["platform"], login["account_id"])
    return row


def expiry(body):
    value = body.get("valid_until")
    return date.fromisoformat(value).isoformat() if value else None


def author(store, body):
    category = body.get("category")
    statement = body.get("statement")
    if (
        not isinstance(category, str)
        or category not in CATEGORIES
        or not isinstance(statement, str)
        or not 1 <= len(statement.strip()) <= 800
    ):
        raise ValueError("请选择类别并填写 1 至 800 字的经验")
    question = body.get("question", "")
    if not isinstance(question, str) or len(question) > 200:
        raise ValueError("自动回复问题最多 200 字")
    if question.strip() and len(statement.strip()) > 500:
        raise ValueError("授权答复最多 500 字")
    key = identity("author", category, question.strip(), statement.strip())
    if body.get("topic_only") is True:
        key = identity(key, store.scope["id"])
    scope = store.scope
    row = {
        "id": key,
        "topic_id": scope["id"],
        "category": category,
        "statement": statement.strip(),
        "platform": "",
        "question": question.strip(),
        "valid_until": expiry(body),
        "topic_only": body.get("topic_only") is True,
        "assets": [],
        "evidence": [{"title": "运营人员确认"}],
        "status": "adopted",
        "created": now_iso(),
        "revision": 1,
    }
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db) or body.get("epoch") != scope["run_epoch"]:
            raise ValueError("业务已切换，请刷新")
        prior = db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind='experience' AND id=?",
            (scope["business_id"], key),
        ).fetchone()
        if prior:
            old = json.loads(prior[0])
            if old.get("status") == "adopted":
                return old
            row["revision"] = old["revision"] + 1
        save(db, scope["business_id"], "experience", row)
    return row


def faq(store, db, item, policy, row, *, report_conflict=False):
    if (
        not store.workspace
        or row["status"] == "working"
        or row["kind"] not in ("reply", "zhihu:reply")
        or not policy["allowed"]["reply"]
    ):
        return None
    content = str(item.get("content") or "").strip()
    if not content:
        return None
    match = db.execute(
        "SELECT data FROM directory.resources WHERE business_id=? AND kind='experience' "
        "AND json_extract(data,'$.status')='adopted' AND json_extract(data,'$.question')=?",
        (store.scope["business_id"], content),
    ).fetchall()
    from .policy import local_day

    day = local_day(policy)
    answers = [json.loads(r[0]) for r in match]
    usable = [
        r
        for r in answers
        if (not r.get("valid_until") or r["valid_until"] >= day)
        and (not r.get("topic_only") or r["topic_id"] == store.scope["id"])
    ]
    if len({r["statement"] for r in usable}) > 1:
        return {"conflict": True} if report_conflict else None
    return min(usable, key=lambda r: r["id"], default=None)
