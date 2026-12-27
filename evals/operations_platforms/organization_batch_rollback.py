"""Alternate v1 proofs and new batch layouts without changing historical classifications."""

from organization_batch_pair import BASELINE, section
from organization_pair import measure, stage as configure
from organization_rollback import evidence
from package_upgrade import enforce
from version_steps import replay


def stage(store, operation, data):
    if operation == "seed":
        return {**configure(store, operation, data), "records": {}}
    enforce(data["topic"] == store.scope["id"], "主题不一致")
    for day, fingerprint in data["records"].items():
        enforce(evidence(store, day) == fingerprint, "历史依据或检查点发生变化")
    if operation == "audit":
        with store.connection() as db:
            enforce(not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(), "产生了外部动作")
        return data

    # day, first edition, expanded, last edition, expected requests, expected reused segments
    number, first, wider, tail, calls, reused = {
        "original": (1, 1, False, 1, 6, 0),
        "expand": (2, 2, True, 1, 3, 13),
        "old_edit": (3, 2, True, 2, 5, 3),
        "reduce": (4, 3, False, 2, 2, 14),
        "after_restart": (5, 4, False, 2, 2, 14),
    }[operation]
    blocks = [section(letter, 1) for letter in "ABCDEFGHIJKLMNOPQ"]
    blocks[0] = section("A", first, example=wider)
    blocks[-1] = section("Q", tail)
    day = f"2026-12-{number:02d}"
    result = measure(store, day, operation, "\n\n".join(blocks), "示例手册", expected_segments=len(blocks))
    enforce((len(result["calls"]), result["reuse"]) == (calls, reused), f"{operation} 跨版本复用不符")
    data["records"][day] = evidence(store, day)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-batch-layout-rollback-", BASELINE, "organization_checkpoints",
           dict(seed="legacy", original="legacy", expand="active", old_edit="legacy",
                reduce="active", after_restart="active", audit="legacy"), stage)
