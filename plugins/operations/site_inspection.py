"""Inspect an editor in place without handing a manuscript, asset or write grant to the browser."""

import json
import time
from uuid import uuid4

from . import phone_control, site_manuscript, web_control
from .execution_pause import ExecutionPaused
from .store import encoded
from .workspace_execution import check_running

RESULTS = {
    "ready": "空白编辑区和发布按钮可识别，仍需提交前复核",
    "entry": "已找到新建入口，尚未进入编辑器",
    "occupied": "页面已有输入或素材，请先手动处理",
    "length": "稿件超过网页长度上限",
    "upload": "未找到适合本次文件类型和数量的上传入口",
    "login": "请核实当前账号和登录状态",
    "unsupported": "暂未识别所需控件，请先打开空白新建作品页",
    "expired": "未收到有效检查结果，请确认执行窗口在线后重试",
}
STALE = "稿件、平台、账号或本次检查范围已变化"


def _shape(edition, video):
    return {
        "title": len(edition["title"].encode("utf-16-le")) // 2,
        "body": len(edition["body"].encode("utf-16-le")) // 2,
        "media": 1 if video else len(edition["files"]),
        "formats": site_manuscript.formats(edition, video),
        "video": video,
    }


def _recent(db, identity, review):
    now = time.time()
    rows = db.execute(
        """SELECT state,expires,payload,result FROM commands
        WHERE kind='account' AND json_extract(payload,'$.readonly_inventory')='site_editor'
        AND json_extract(payload,'$.content_id')=? AND json_extract(payload,'$.review')=?
        AND json_extract(payload,'$.requested') BETWEEN ? AND ? ORDER BY rowid DESC""",
        (identity, review, now - 300, now),
    )
    seen = set()
    for row in rows:
        payload = json.loads(row["payload"])
        key = (payload["platform"], payload["shape"]["video"])
        if key in seen:
            continue
        seen.add(key)
        if row["state"] in ("queued", "running") and row["expires"] > now:
            state = "pending"
        else:
            state = json.loads(row["result"]).get("editor", "expired")
        yield payload, state


def results(db, identity, review, options):
    bindings = {o["site"]: o["binding"] for o in options}
    return [
        dict(
            site=p["platform"],
            video=p["shape"]["video"],
            state=state,
            requested=p["requested"],
            detail=RESULTS.get(state, "正在只读检查当前网页…"),
        )
        for p, state in _recent(db, identity, review)
        if bindings.get(p["platform"]) == p["offer"]
    ]


def enqueue(store, db, identity, body):
    from .site_publications import _enabled, selected_destinations

    if (
        set(body) != {"action", "review", "targets", "video_mode"}
        or type(body["video_mode"]) is not bool
    ):
        raise ValueError(STALE)
    version, policy = site_manuscript.policy_for(store, db)
    _enabled(policy)
    check_running(store, web=True, db=db)
    current = site_manuscript.edition(store, db, identity, version, policy)
    if current["review"] != body["review"]:
        raise ValueError(STALE)
    selected, options, _ = selected_destinations(store, db, identity, body)
    shape = _shape(current, body["video_mode"])
    pending = {
        (p["offer"], p["shape"]["video"])
        for p, state in _recent(db, identity, current["review"])
        if state == "pending"
    }
    for site, token in selected.items():
        if (token, shape["video"]) in pending:
            continue
        option = options[site]
        now = time.time()
        payload = dict(
            readonly_inventory="site_editor",
            platform=site,
            account_id=option["account_id"],
            origin=option["origin"],
            business_id=store.scope["business_id"],
            topic_id=store.scope["id"],
            run_epoch=store.scope["run_epoch"],
            policy_version=version,
            content_id=identity,
            review=current["review"],
            offer=token,
            requested=now,
            shape=shape,
        )
        db.execute(
            "INSERT INTO commands VALUES (?,NULL,'account',?,'queued',NULL,?,'{}')",
            (uuid4().hex, encoded(phone_control.stamp(store, db, payload)), now + 120),
        )


def verify(store, db, payload):
    from .site_publications import _entries, _offer, _enabled

    version, policy = site_manuscript.policy_for(store, db)
    _enabled(policy)
    check_running(store, web=True, db=db)
    if version != payload.get("policy_version") or web_control.interruption(
        store, db, payload
    ):
        raise ValueError(STALE)
    identity = payload["content_id"]
    option = next(
        (
            o
            for o in site_manuscript.options(store, db)
            if o["site"] == payload["platform"]
        ),
        None,
    )
    if (
        not option
        or option["origin"] != payload["origin"]
        or option["account_id"] != payload["account_id"]
    ):
        raise ValueError(STALE)
    current = site_manuscript.edition(store, db, identity, version, policy)
    if (
        current["review"] != payload["review"]
        or _offer(option, _entries(db, identity), web_control.revision(store, db)) != payload["offer"]
        or _shape(current, payload["shape"]["video"]) != payload["shape"]
    ):
        raise ValueError(STALE)


def receipt(store, db, payload, result):
    try:
        verify(store, db, payload)
    except (ValueError, OSError, ExecutionPaused):
        return {"state": "cancelled", "editor": "expired"}
    code = result.get("editor")
    if (
        not isinstance(code, str)
        or code not in RESULTS
        or result.get("state") != "confirmed"
    ):
        return {"state": "failed", "editor": "expired"}
    return {"state": "confirmed", "editor": code}
