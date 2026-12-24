"""Summarize operational corrections without sending message bodies to the planner."""

from collections import Counter
from datetime import date, timedelta


def decisions(db, day, *, stage=None):
    start = (date.fromisoformat(day) - timedelta(days=6)).isoformat()
    suggestions = {}
    for task, actor, action, state, evidence in db.execute(
        """
        SELECT json_extract(data,'$.task_id'),json_extract(data,'$.actor'),
               json_extract(data,'$.action'),json_extract(data,'$.state'),
               json_array_length(data,'$.evidence')
        FROM events WHERE kind='operator_plan_change'
        AND json_extract(data,'$.day') BETWEEN ? AND ?
        AND (? IS NULL OR json_extract(data,'$.task_id') IN
             (SELECT id FROM operator_tasks WHERE stage=?))
        ORDER BY id""",
        (start, day, stage, stage),
    ):
        if actor == "agent":
            suggestions[task] = [
                "pending" if state == "review" else "automatic",
                bool(evidence),
            ]
        elif (
            task in suggestions
            and actor == "operator"
            and action in ("approve", "edit", "skip", "take", "undo")
        ):
            # Approving the corrected version does not erase the preceding correction.
            if action != "approve" or suggestions[task][0] not in (
                "edit",
                "skip",
                "take",
                "undo",
            ):
                suggestions[task][0] = action
    counts = Counter(status for status, _ in suggestions.values())
    return {
        "start": start,
        "end": day,
        "total": len(suggestions),
        "with_evidence": sum(attached for _, attached in suggestions.values()),
        **{
            state: counts[state]
            for state in ("automatic", "pending", "approve", "edit", "skip", "take", "undo")
        },
    }


def summary(values):
    return (
        f"近七天改排 {values['total']} 项，有依据 {values['with_evidence']} 项，"
        f"自动安排 {values['automatic']} 项，提请确认后未记录决定 {values['pending']} 项，"
        f"人工批准 {values['approve']} 项、修改 {values['edit']} 项、跳过 {values['skip']} 项、接手 {values['take']} 项、撤销调整 {values['undo']} 项"
    )
