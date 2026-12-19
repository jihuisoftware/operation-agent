"""Daily tasks link to source passages, manuscripts, review state and platform receipts."""

from collections import defaultdict
import json

from .publication_status import summary


def activity(db, day):
    by_run = defaultdict(list)
    for row in db.execute(
        """SELECT id,kind,data FROM events WHERE kind IN ('operator_evidence','content_reused')
           AND json_extract(data,'$.run_id') IN (SELECT id FROM runs WHERE day=?) ORDER BY id""",
        (day,),
    ):
        data = json.loads(row["data"])
        by_run[data["run_id"]].append(data)
    outputs = defaultdict(set)
    for row in db.execute(
        """SELECT id,json_extract(data,'$.run_id') AS run_id FROM objects
                            WHERE kind='content' AND json_extract(data,'$.run_id') IN
                            (SELECT id FROM runs WHERE day=?)""",
        (day,),
    ):
        outputs[row["run_id"]].add(row["id"])
    return by_run, outputs


def artifacts(db, task, events, outputs):
    references, experiences = {}, {}
    ids = set(outputs[task["run_id"]])
    if task.get("content_id"):
        ids.add(task["content_id"])
    for event in events[task["run_id"]]:
        if event.get("content_id"):
            ids.add(event["content_id"])
        for ref in event.get("references", []):
            references[(ref["id"], ref["section"])] = ref
        for ref in event.get("experiences", []):
            experiences[ref["id"]] = ref
    task["references"] = list(references.values())[:10]
    task["experience_refs"] = [
        ref
        for ref in experiences.values()
        if db.execute(
            "SELECT 1 FROM directory.resources WHERE business_id=? AND kind='experience' AND id=? "
            "AND json_extract(data,'$.status')!='removed'",
            (task["business_id"], ref["id"]),
        ).fetchone()
    ][:10]
    task["manuscripts"] = [manuscript(db, key) for key in sorted(ids)]


def manuscript(db, key):
    from .content_release import load
    from .content_edits import latest_action

    record = db.execute(
        "SELECT data FROM objects WHERE kind='content' AND id=?", (key,)
    ).fetchone()
    if not record:
        return {"id": key, "title": "历史稿件已移除", "tab": None}
    content = json.loads(record[0])
    release = load(db, key) or {}
    action = latest_action(db, key, content)
    tab = (
        "pending" if release.get("state") in ("scheduled", "waiting_slot", "awaiting_verification") else "drafts"
    )
    info = {
        "id": key,
        "title": content.get("title"),
        "revision": content.get("edit_revision", 0),
        "tab": tab,
        "reviewer": release.get("reviewer"),
        "publish_at": release.get("publish_at"),
        "account": release.get("account_id"),
        "detail": release.get("detail"),
    }
    if action:
        result = json.loads(action["result"])
        detail = {
            "queued": "等待桌面领取",
            "executing": "正在操作网页",
            "cancelled": "已取消",
            "failed": "发布失败",
            "blocked": "发布已暂停",
        }.get(action["state"])
        info.update(
            tab="published",
            action_id=action["id"],
            detail=detail or (summary(result) if result else "等待平台回执"),
        )
    return info


def briefing(tasks, reports):
    finished = sum(row["status"] == "completed" for row in tasks)
    waiting = sum(row["status"] == "review" for row in tasks)
    issues = sum(
        row["status"]
        in ("needs_attention", "failed", "interrupted", "expired", "manual")
        for row in tasks
    )
    return {
        "finished": finished,
        "waiting": waiting,
        "issues": issues,
        "reports": len(reports),
    }
