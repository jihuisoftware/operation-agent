"""Operator observations tied to one verified publication, never to a browser counter."""
from datetime import UTC, date, datetime
import json
import re
from zoneinfo import ZoneInfo

from . import feedback, metric_basis, publication_subject, trial_attribution
from .metric_corrections import retire_advice
from .metric_samples import instant
from .operator_memory import identity
from .policy import local_day, now_iso, stored_policy
from .session_authority import revision
from .store import encoded
from .topic_feedback_metrics import readings
from .writing_drafts import DraftConflict

FIELDS = {"key", "day", "time", "name", "definition", "unit", "value", "window_hours"}
STALE = "账号、运营规则或原发布记录已变化，请刷新原记录后重新核对"
CONFLICT = "同一作品、口径和采样时刻已有不同读数。请核对原记录，如有更新请填写新的实际采样时刻。"


def authority(store, db, version):
    return (store.scope["run_epoch"], version, revision(db, "binding", store.scope["business_id"]),
            revision(db, "login", store.scope["account"]))


def _binding(store, db, post, version):
    return identity("publication-measurement", post["key"], *authority(store, db, version))


def entry_key(store, db, row, version):
    post = publication_subject.verified(store, db, row)
    return _binding(store, db, post, version) if post else None


def observation_start(db, action, post, zone):
    # A scheduled action can cross midnight. Its first local permit gives a
    # lower bound, not the publication time. Legacy confirmations may lack it.
    issued = db.execute("""SELECT min(p.consumed) FROM commands c
        JOIN write_attempts w ON w.command_id=c.id
        JOIN write_permits p ON p.attempt=w.id AND p.operation='publish.post'
        WHERE c.action_id=? AND c.kind='publish' AND w.platform='xiaohongshu' AND w.principal=?""",
                        (action, post["account"])).fetchone()[0]
    if issued is not None:
        local = datetime.fromtimestamp(issued, ZoneInfo(zone))
        if local.date().isoformat() >= post["day"]:
            return local.date().isoformat(), local.strftime("%H:%M")
    return post["day"], ""


def target(store, db, action):
    row = db.execute("SELECT * FROM actions WHERE id=? AND kind='publish'", (action,)).fetchone()
    post = publication_subject.verified(store, db, row)
    if not post:
        raise DraftConflict(STALE)
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    return post, view_for(db, post, policy, _binding(store, db, post, version))


def view_for(db, post, policy, key):
    note = post["note_id"]
    if note and (not isinstance(note, str) or not re.fullmatch("[a-fA-F0-9]{24}", note)):
        raise DraftConflict("原作品编号不可核对，请先核对发布记录")
    day, earliest = observation_start(db, post["origin"]["action_id"], post, policy["timezone"])
    return {"key": key, "day": day, "earliest_time": earliest, "timezone": policy["timezone"],
            "today": local_day(policy), "has_post_id": bool(note)}


def reading_key(binding, item):
    return identity("publication-reading", binding, item["name"], item["definition"], item["unit"], item["window_hours"])


def catalog(store, action):
    from .weekly_measurements import closed_week, preset

    with store.connection() as db:
        db.execute("BEGIN")
        post, view = target(store, db, action)
        if goal := preset(store, db, post, view["today"]):
            view["review_metric"] = goal
        elif prior := closed_week(db, store.scope["business_id"], view["today"], post["day"]):
            view["publication_week"] = prior
        view["items"] = readings(db, [post], limit=12).get(post["key"], [])
        for item in view["items"]:
            item["evidence_key"] = reading_key(view["key"], item)
        return view


def _observed_at(view, day, clock):
    if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError("请填写有效观察日期")
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise ValueError("请填写有效观察日期") from exc
    if not view["day"] <= day <= view["today"]:
        raise ValueError(f"观察日期应在 {view['day']} 至今天之间")
    if clock == "":
        return {}
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
        raise ValueError("请填写有效采样时刻")
    local = datetime.fromisoformat(day + "T" + clock).replace(tzinfo=ZoneInfo(view["timezone"]))
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("该时刻在主题时区不存在或有歧义，请核对实际采样时间")
    if day == view["day"] and clock < view["earliest_time"]:
        raise ValueError("采样时刻早于原作品取得发布许可的时间")
    if local > datetime.now(UTC):
        raise ValueError("采样时刻不能晚于现在")
    return {"observed_at": local.isoformat()}


def measurement(post, view, body):
    if set(body) != FIELDS:
        raise ValueError("请只填写原作品的指标和观察信息")
    if body["key"] != view["key"]:
        raise DraftConflict(STALE)
    fields = {name: body[name] for name in ("name", "definition", "unit")}
    if any(not isinstance(text, str) or len(text) > 200 for text in fields.values()):
        raise ValueError("名称、口径和单位应为不超过 200 字的文本")
    if not fields["name"].strip() or not fields["definition"].strip():
        raise ValueError("请填写指标名称与统计口径")
    if type(body["window_hours"]) is not int:
        raise ValueError("观察时长应为正整数小时")
    if not metric_basis.numeric(body["value"]) or abs(body["value"]) >= 2**53:
        raise ValueError("请填写有效读数，未知时请勿填零")
    return metric_basis.normalized({
        **fields, **_observed_at(view, body["day"], body["time"]),
        **({"publication_id": post["note_id"]} if post["note_id"] else {}),
        "day": body["day"], "window_hours": body["window_hours"], "value": body["value"],
        "account_id": post["account"], "platform": "xiaohongshu", "content_id": post["article"],
        "action_id": post["origin"]["action_id"],
        "source": "原发布记录人工登记", "visibility": "public", "origin": "operator",
    })


def existing(db, sample, *, rows=None):
    eligible = trial_attribution.eligible("incoming")
    if not db.execute(f"SELECT 1 FROM (SELECT ? AS data) incoming WHERE {eligible}", (encoded(sample),)).fetchone():
        raise DraftConflict("作品归属仍有差异，请先核对原作")
    stamp = instant(sample.get("observed_at"))
    post = sample.get("publication_key")
    found = later = False
    if rows is None:
        rows = (row for _, row in feedback.samples(db, sample["day"], only=metric_basis.basis(sample)))
    for row in rows:
        if row["content_id"] != sample["content_id"]:
            if post and post == row.get("publication_key"):
                raise DraftConflict("同一平台作品已关联其他稿件，请先核对原记录")
            continue
        if row.get("publication_key") and row["publication_key"] != post:
            raise DraftConflict("同稿的公开作品编号不一致，请先核对原记录")
        if row.get("action_id") and row["action_id"] != sample["action_id"]:
            raise DraftConflict("同一稿件的读数已关联其他发布记录，请先核对原记录")
        observed = instant(row.get("observed_at"))
        if observed != stamp:
            if observed and (not stamp or observed > stamp):
                later = True
            continue
        if row.get("value") != sample["value"]:
            raise DraftConflict(CONFLICT)
        found = True
    return found, later


def _entry(store, db, action, body):
    post, view = target(store, db, action)
    fields = dict(body)
    if "after" in fields:
        snapshot = fields.pop("after")
        if not isinstance(snapshot, str) or not re.fullmatch("[a-f0-9]{64}", snapshot):
            raise ValueError("请重新查看采样明细")
    return post, view, measurement(post, view, fields)


def check(store, action, body):
    with store.connection() as db:
        db.execute("BEGIN")
        _, _, sample = _entry(store, db, action, body)
        found, later = existing(db, sample)
        return {"state": "recorded" if found else "missing", "later_sample": later}


def save(store, action, body):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        post, view, sample = _entry(store, db, action, body)
        found, later = existing(db, sample)
        if found:
            return {"state": "recorded", "later_sample": later}
        if "after" in body:
            from .measurement_evidence import require_newer
            require_newer(db, post, sample, body["after"], view["today"], view["timezone"], review=False)
        insert(store, db, sample)
        return {"state": "saved", "later_sample": later}


def record_key(sample):
    return "metric:publication:" + identity(sample["content_id"], sample.get("publication_key"),
                                             metric_basis.basis(sample), sample["day"], sample.get("observed_at"))


def insert(store, db, sample):
    # The public post and sampling moment identify an observation. A changed
    # value at the same moment cannot silently replace the earlier evidence.
    key = record_key(sample)
    if not db.execute("INSERT OR IGNORE INTO objects VALUES (?,'metric',?,?)",
                      (key, encoded(sample), now_iso())).rowcount:
        raise DraftConflict("原读数已存在，请先核对来源")
    retire_advice(store, db, sample, key)
