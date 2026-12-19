"""Measure operating outcomes from recorded facts. Missing receipts stay unknown."""

from datetime import date, timedelta
from ..operator_feedback import decisions
from ..model_budget_ledger import prefix, topic_id


def evaluate(store, db, day):
    feedback = decisions(db, day)
    first = feedback["start"]
    last = (date.fromisoformat(first) - timedelta(days=1)).isoformat()
    previous = decisions(db, last)
    runs = db.execute(
        """SELECT state FROM runs WHERE day BETWEEN ? AND ? AND
            (slot LIKE 'daily:%' OR slot LIKE 'operator:%') AND state IN ('failed','completed')
            ORDER BY rowid DESC""",
        (first, day),
    ).fetchall()
    actions = ("edit", "take", "skip", "undo")
    corrections = sum(feedback[k] for k in actions)
    decisions_count = feedback["approve"] + corrections
    repeated = corrections >= 3 and corrections * 2 >= decisions_count
    failures = len(runs) >= 3 and all(r[0] == "failed" for r in runs[:3])
    usage = db.execute(
        f"""SELECT coalesce(sum(tokens),0),count(*),coalesce(sum(state!='confirmed'),0)
       FROM {prefix(store)}model_budget_usage WHERE exempt=0 AND topic_id=? AND day BETWEEN ? AND ?""",
        (topic_id(store), first, day),
    ).fetchone()
    unresolved = db.execute(
        "SELECT count(*) FROM actions WHERE day BETWEEN ? AND ? AND state IN ('unknown','submitted')",
        (first, day),
    ).fetchone()[0]
    return {
        **feedback,
        "corrections": corrections,
        "previous_corrections": sum(previous[k] for k in actions),
        "completed": sum(r[0] == "completed" for r in runs),
        "failed": sum(r[0] == "failed" for r in runs),
        "tokens": usage[0],
        "calls": usage[1],
        "unknown_usage": usage[2],
        "unresolved": unresolved,
        "caution": repeated or failures,
        "reason": "最近三项任务均失败"
        if failures
        else "七天内至少三项计划被人工调整，且占已决定事项一半以上"
        if repeated
        else "",
    }


def describe(report):
    return (
        f"最近七天任务完成 {report['completed']} 项、失败 {report['failed']} 项，"
        f"人工纠正 {report['corrections']} 项（前七天 {report['previous_corrections']} 项），"
        f"待核对动作 {report['unresolved']} 项。模型调用记录 {report['calls']} 条，"
        f"已记录 {report['tokens']} Token，用量未核实 {report['unknown_usage']} 条。"
        + (report["reason"] + "，新的自动改排需人工确认。" if report["caution"] else "")
    )
