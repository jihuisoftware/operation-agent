"""Read-only decision tools. Tool arguments cannot expand the planner's evidence set."""

from dataclasses import dataclass

from ..agent_evidence import source_in
from ..metric_basis import Readings, basis
from ..model_inputs import fields
from ..outcomes import StageSkipped


@dataclass(frozen=True)
class Sources:
    policy: dict
    references: dict

    def check(self, db):
        for item in self.references.values():
            try:
                source_in(db, self.policy, item)
            except ValueError as exc:
                raise StageSkipped("经营研读资料已变更或撤回，保留原计划") from exc


def admitted_sources(store, policy, sources, excerpts):
    """Pin the full document associated with each excerpt without sending local signatures."""
    from ..organization import material_id

    shown = {item["id"] for item in excerpts}
    references = {}
    with store.connection() as db:
        db.execute("BEGIN")
        for row in sources:
            if row["id"] not in shown:
                continue
            item = {"id": row["id"], "organization_id": material_id(policy, row)}
            try:
                source_in(db, policy, item)
            except ValueError:
                continue
            references[row["id"]] = item
    return Sources(policy, references)


def feedback(access, args):
    from ..operator_feedback import decisions
    from ..operator_planning import eligible_tasks

    task = next((t for t in access.data["tasks"] if t["id"] == args["id"]), None)
    if not task:
        raise ValueError
    with access.store.connection() as db:
        db.execute("BEGIN")
        if not any(t["id"] == task["id"] and t["revision"] == task["revision"]
                   for t in eligible_tasks(access.store, db, access.day)):
            raise ValueError
        return {"stage": task["stage"], "feedback": decisions(db, access.day, stage=task["stage"])}


def compare(access, args):
    # Keep publication keys local. The model sees only IDs in its compact brief.
    visible = {row["id"] for row in access.data["metrics"]}
    rows = {row["id"]: row for row in access.metrics if row["id"] in visible}
    anchor = rows.get(args["id"])
    if not anchor or not (key := basis(anchor)):
        raise ValueError
    samples = Readings()
    for row in rows.values():
        if basis(row) == key:
            samples.add(row)
    valid = samples.valid
    if valid.get(anchor["content_id"]) != anchor:
        return {"error": "该读数缺失、冲突或已被新读数替代，不能比较"}
    columns = ("id", "day", "value")
    peers = [fields(row, columns) for row in valid.values() if row["id"] != anchor["id"]]
    return {"metric": fields(anchor, columns), "peers": peers[:8], "total_peers": len(peers),
            "missing": samples.missing}
