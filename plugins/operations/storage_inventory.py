"""Bounded profile inventory. Uploaded originals are never cleanup candidates."""

import hashlib
import json
from hermes_platform.disk import available

LOW_SPACE = 256 * 1024 * 1024


def space(store):
    if not store.path:
        return {}
    free = available(store.path.parent)
    return {"free_bytes": free, "low_space": free is not None and free < LOW_SPACE}


def ensure_capacity(store):
    if space(store).get("low_space"):
        raise ValueError(
            "磁盘可用空间不足 256 MB，已暂停大文件生成。请在存储管理释放空间后重试"
        )


def folder_size(path):
    if path.is_symlink():
        return None
    if not path.exists():
        return 0
    try:
        return sum(
            item.stat().st_size
            for item in path.iterdir()
            if not item.is_symlink() and item.is_file()
        )
    except OSError:
        return None


def inventory(store):
    with store.connection() as db:
        files = db.execute(
            "SELECT DISTINCT json_extract(data,'$.file') FROM objects WHERE kind='asset'"
        ).fetchall()
    size = missing = 0
    seen = set()
    if store.workspace:
        import re

        for (file,) in files:
            if not isinstance(file, str) or not re.fullmatch(
                r"[a-f0-9]{64}\.(?:jpe?g|png|webp)", file
            ):
                missing += 1
                continue
            path = store.workspace.root / "assets" / file
            try:
                stat = path.stat(follow_symlinks=False)
            except OSError:
                missing += 1
                continue
            if path.is_symlink():
                missing += 1
                continue
            if (stat.st_dev, stat.st_ino) not in seen:
                seen.add((stat.st_dev, stat.st_ino))
                size += stat.st_size
    other = (
        {
            name: folder_size(store.workspace.root / name)
            for name in ("backups", "reference-images")
        }
        if store.workspace
        else {}
    )
    return {
        **space(store),
        "folders": other,
        "asset_bytes": size,
        "asset_count": len(seen),
        "missing": missing,
    }


def eligible(db, cutoff):
    steps = db.execute(
        """SELECT id,data FROM events WHERE kind='browser_step' AND at<?
        AND NOT EXISTS(SELECT 1 FROM actions WHERE actions.id=json_extract(events.data,'$.action_id')
        AND state NOT IN ('published','confirmed','confirmed_not_published','cancelled'))
        AND NOT EXISTS(SELECT 1 FROM commands WHERE commands.id=json_extract(events.data,'$.command_id')
        AND state IN ('queued','running')) ORDER BY id LIMIT 500""",
        (cutoff,),
    ).fetchall()
    ids = []
    for row in steps:
        data = json.loads(row["data"])
        ids.append(
            f"browser-step:{data['command_id']}:{data['sequence']}:{data['phase']}"
        )
    events = [r["id"] for r in steps]
    shots = [
        r[0]
        for r in db.execute(
            """SELECT id FROM objects AS shot WHERE kind='browser_evidence' AND created<?
        AND NOT EXISTS(SELECT 1 FROM events,json_tree(events.data) j WHERE j.value=shot.id AND events.id NOT IN (SELECT value FROM json_each(?)))
        AND NOT EXISTS(SELECT 1 FROM objects AS other,json_tree(other.data) j WHERE other.kind!='browser_evidence' AND j.value=shot.id
        AND NOT (other.kind='browser_step' AND other.id IN (SELECT value FROM json_each(?))))
        AND NOT EXISTS(SELECT 1 FROM actions,json_tree(actions.result) j WHERE j.value=shot.id)
        AND NOT EXISTS(SELECT 1 FROM commands WHERE state IN ('queued','running') AND id=json_extract(shot.data,'$.command_id'))
        AND NOT EXISTS(SELECT 1 FROM actions WHERE actions.id=json_extract(shot.data,'$.action_id')
        AND state NOT IN ('published','confirmed','confirmed_not_published','cancelled')) ORDER BY id LIMIT 500""",
            (cutoff, json.dumps(events), json.dumps(ids)),
        )
    ]
    return ids, events, shots


def preview(db, cutoff):
    ids, events, shots = eligible(db, cutoff)
    count = db.execute(
        "SELECT coalesce(sum(length(CAST(data AS BLOB))),0) FROM objects WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids + shots),),
    ).fetchone()[0]
    token = hashlib.sha256(json.dumps([ids, events, shots, count]).encode()).hexdigest()
    return (
        dict(token=token, steps=len(events), screenshots=len(shots), bytes=count),
        ids,
        events,
        shots,
    )
