"""Only propose patterns supported by multiple independently edited manuscripts."""

from datetime import date, timedelta
import re

PATTERNS = {
    "标题优先用简短表述": ("title", lambda a, b: len(b) + 4 <= len(a)),
    "标题少用感叹号": (
        "title",
        lambda a, b: bool(re.search("[！!]", a)) and not re.search("[！!]", b),
    ),
    "正文倾向拆成短段落": ("body", lambda a, b: b.count("\n") >= a.count("\n") + 2),
    "正文少用营销催促语": (
        "body",
        lambda a, b: (
            bool(re.search("赶快|速冲|手慢无|千万别错过", a))
            and not re.search("赶快|速冲|手慢无|千万别错过", b)
        ),
    ),
    "正文偏好精简表达": (
        "body",
        lambda a, b: len(a) >= 100 and 0 < len(b) <= len(a) * 0.75,
    ),
}


def learn_from_edits(store, day):
    from ..operator_memory import remember, identity

    with store.connection() as db:
        rows = db.execute(
            """SELECT coalesce(json_extract(c.data,'$.revision_root_id'),c.id) AS root,c.id,
              json_extract(c.data,'$.title') AS title,json_extract(c.data,'$.body') AS body,
              json_extract(h.data,'$.content.title') AS old_title,json_extract(h.data,'$.content.body') AS old_body,
              substr(h.created,1,10) AS changed
              FROM objects h JOIN objects c ON c.id=json_extract(h.data,'$.content_id')
              WHERE h.kind='content_edit_history' AND c.kind='content' AND json_extract(c.data,'$.manual_revision')=1
              AND json_extract(c.data,'$.debug_id') IS NULL AND substr(h.created,1,10) BETWEEN ? AND ?
              ORDER BY h.created DESC LIMIT 120""",
            ((date.fromisoformat(day) - timedelta(days=29)).isoformat(), day),
        ).fetchall()
    originals = {r["root"]: r for r in rows}
    for statement, (field, applies) in PATTERNS.items():
        changes = [
            r
            for r in originals.values()
            if r[field] and r["old_" + field] and r[field] != r["old_" + field]
        ]
        matching = [r for r in changes if applies(r["old_" + field], r[field])]
        if (
            len(matching) < 3
            or len({r["changed"] for r in matching}) < 2
            or len(matching) * 2 <= len(changes)
        ):
            continue
        remember(
            store,
            "长期偏好",
            statement,
            [
                {"id": r["id"], "title": r["title"], "day": r["changed"]}
                for r in matching[:5]
            ],
            key=identity("preference", statement, store.scope["id"]),
        )
