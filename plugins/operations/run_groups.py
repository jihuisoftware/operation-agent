"""The same durable batch boundaries for single run receipts and stage comparisons."""
from .manual import LABELS

SCHEDULED = ("daily:", "poll:", "operator:")


def _manual_slot(row, declared, by_id, pairs):
    slot = row["slot"]
    if slot in declared:
        return slot
    # Only recognise suffixes emitted by the retry and resume handlers. A user
    # request ID can itself contain colons, percent signs or underscores.
    base, _, attempt = slot.rpartition(":resume:")
    if attempt.isdecimal() and (base, row["stage"]) in pairs:
        slot = base
    base, _, parent = slot.rpartition(":retry:")
    original = by_id.get(parent)
    if original and original["stage"] == row["stage"] and original["slot"].split(":retry:", 1)[0] == base:
        return base
    return slot


COLUMNS = "rowid AS seq,id,day,stage,slot,version,state,started,ended"


def group_for(db, identity, *, stage_only=False):
    anchor = db.execute(f"SELECT {COLUMNS} FROM runs WHERE id=?", (identity,)).fetchone()
    if not anchor:
        raise KeyError("原始任务不存在或不属于当前主题")
    day, version = anchor["day"], anchor["version"]
    slot = anchor["slot"]
    if not slot.startswith((*SCHEDULED, "manual:")):
        return anchor, "single", [anchor]
    predicate, args = (" AND stage=?", (anchor["stage"],)) if stage_only else ("", ())
    rows = db.execute(f"SELECT {COLUMNS} FROM runs WHERE day=? AND version=?{predicate} ORDER BY rowid",
                      (day, version, *args)).fetchall()
    if slot.startswith(SCHEDULED):
        return anchor, "scheduled", [row for row in rows if row["slot"].startswith(SCHEDULED)]
    declared = {r[0] for r in db.execute("SELECT id FROM objects WHERE kind='manual_run' AND json_extract(data,'$.day')=?",
                                        (day,))}
    by_id = {r["id"]: r for r in rows}
    pairs = {(r["slot"], r["stage"]) for r in rows}
    batch = _manual_slot(anchor, declared, by_id, pairs)
    return anchor, "manual", [r for r in rows if _manual_slot(r, declared, by_id, pairs) == batch]


KINDS = {
    "quick": ("manual:quick:",),
    "rerun": ("manual:rerun:",),
    "manual": ("manual:",),
    "scheduled": SCHEDULED,
    "individual": ("topic-generation:", "content-generation:", "analysis:"),
}
PAGE = 8


def family(row):
    if row["stage"] not in LABELS:
        return None
    return next((name for name, prefixes in KINDS.items() if row["slot"].startswith(prefixes)), None)


def stage_group(db, identity):
    anchor, _, rows = group_for(db, identity, stage_only=True)
    if not family(anchor):
        raise ValueError("该任务没有可核对的同类批次")
    return rows


def _earlier(db, first):
    mode = family(first)
    prefixes = KINDS[mode]
    slots = " OR ".join("slot GLOB ?" for _ in prefixes)
    args = (first["stage"], *(p + "*" for p in prefixes), first["seq"])
    if mode == "scheduled":
        # Each scheduled day and plan version forms one group. A later retry
        # must not become a newer baseline or a second selectable batch.
        return db.execute(f"""SELECT {COLUMNS} FROM runs WHERE rowid IN (
            SELECT min(rowid) FROM runs WHERE stage=? AND ({slots}) GROUP BY day,version
            HAVING min(rowid) < ? ORDER BY min(rowid) DESC LIMIT ?
        ) ORDER BY rowid DESC""", (*args, PAGE + 1))

    return db.execute(f"SELECT {COLUMNS} FROM runs WHERE stage=? AND ({slots}) AND rowid<? ORDER BY rowid DESC", args)


def previous_page(db, first):
    target = family(first)
    result = []
    for candidate in _earlier(db, first):
        if family(candidate) != target:
            continue
        slot = candidate["slot"]
        if slot.startswith("manual:") and (":retry:" in slot or ":resume:" in slot):
            if stage_group(db, candidate["id"])[0]["id"] != candidate["id"]:
                continue
        if len(result) == PAGE:
            return result, True
        result.append(candidate)
    return result, False


def cursor(db, current, before):
    if not before:
        return current
    earlier = stage_group(db, before)[0]
    if (earlier["id"] != before or earlier["seq"] >= current["seq"] or earlier["stage"] != current["stage"]
            or family(earlier) != family(current)):
        raise KeyError("对照批次不属于当前步骤的历史范围")
    return earlier
