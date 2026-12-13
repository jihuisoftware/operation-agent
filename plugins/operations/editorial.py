"""Topic-local editorial comparison; never establishes ownership or publication success."""

import json
import re

from .operator_targets import account_identity


def phrases(line):
    clean = re.sub(r"[\W_]+", "", line.casefold())
    return {clean[i : i + 5] for i in range(len(clean) - 4)}


def overlap(body, history):
    rows = [(r, phrases(str(r.get("body") or ""))) for r in history[:15]]
    warnings = []
    for line in body.splitlines()[:80]:
        words = phrases(line)
        if len(words) < 15:
            continue
        for row, prior in rows:
            match = len(words & prior) / len(words)
            if match >= 0.7:
                warnings.append(
                    {
                        "title": str(row.get("title") or "")[:80],
                        "quote": line.strip()[:96],
                        "match": round(match, 2),
                    }
                )
                break
        if len(warnings) >= 3:
            break
    return warnings


def signature(raw):
    from .image_comparison import decode
    from PIL import Image

    small = decode(raw).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    return sum(
        (small.getpixel((x, y)) > small.getpixel((x + 1, y))) << (8 * y + x)
        for y in range(8)
        for x in range(8)
    )


def covers(store, db, account):
    from .publication_snapshot import asset_bytes
    from .business_run import active

    if (
        not active(store, db)
        or account_identity(db, store.scope["account"], "xiaohongshu") != account
    ):
        raise ValueError("当前登录身份已变化，请重新检查")
    rows = db.execute(
        """SELECT json_extract(data,'$.content.asset_ids[0]') AS asset,
        json_extract(data,'$.content.title') AS title FROM actions
        WHERE kind='publish' AND state IN ('published','confirmed')
        AND json_extract(data,'$.account_id')=?
        AND coalesce(json_extract(data,'$.platform'),'xiaohongshu')='xiaohongshu'
        AND json_extract(data,'$.content.asset_ids[0]') IS NOT NULL
        ORDER BY created DESC,rowid DESC LIMIT 8""",
        (account,),
    )
    for row in rows:
        record = authorized(db, row["asset"])
        if record:
            try:
                thumb = signature(asset_bytes(record, store))
            except (ValueError, OSError, KeyError):
                continue
            yield row["asset"], row["title"], thumb


def authorized(db, asset):
    row = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='asset'", (asset,)
    ).fetchone()
    if row:
        data = json.loads(row[0])
        if data.get("authorized") and not data.get("revoked"):
            return {**data, "id": asset}
    return None


def grid(store, identity):
    from .publication_snapshot import asset_bytes

    with store.connection() as db:
        account = account_identity(db, store.scope["account"], "xiaohongshu")
        if not account:
            raise ValueError("请先确认当前小红书账号")
        content = db.execute(
            "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
        ).fetchone()
        if not content:
            raise ValueError("请选择本主题的稿件")
        item = json.loads(content[0])
        if item.get("target_account") and item["target_account"] != account:
            raise ValueError("稿件的目标账号已变化，请重新确认")
        record = authorized(db, (item.get("asset_ids") or [""])[0])
        if not record:
            raise ValueError("请先选择可用封面")
        candidate = signature(asset_bytes(record, store))
        recent = [
            dict(
                asset=asset,
                title=title,
                similar=(candidate ^ previous).bit_count() <= 7,
            )
            for asset, title, previous in covers(store, db, account)
        ]
        return {"account": account, "candidate": record["id"], "recent": recent}
