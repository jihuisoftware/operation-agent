"""Exercise actual plugin upgrades across documents with and without batch proofs."""

from organization_pair import BASELINE, digest, measure, stage as paired_stage
from package_upgrade import enforce
from version_steps import replay

# Day, tail revision, requests, reused segments. The old plugin writes a whole
# copy on day four and produces new unproved checkpoints on day six.
CASES = {
    "original": (1, 1, 4, 0),
    "upgrade": (2, 2, 4, 0),
    "revision": (3, 3, 2, 8),
    "rollback": (4, 3, 0, 0),
    "resume": (5, 4, 2, 8),
    "legacy_edit": (6, 5, 4, 0),
    "verify": (7, 6, 4, 0),
}


def evidence(store, day):
    from plugins.operations import organization

    (row,) = store.objects("organized_source", day)
    sources, items = organization.production_evidence(store, store.policy()[1], day)
    enforce(len(items) == len(sources) == 1, "写作依据条数不符")
    enforce(
        items[0]["organization_id"] == row["id"] and items[0]["id"] == row["source_id"],
        "写作依据所属版本变化",
    )
    return digest([row, items, store.objects("organization_part", day)])


def stage(store, operation, sample):
    if operation == "seed":
        return dict(paired_stage(store, operation, sample), records={})
    enforce(store.scope["id"] == sample["topic"], "主题发生变化")
    number, change, expected, reused = CASES[operation]
    sections = [f"## 条款{i} 初稿\n" + str(i) * 5000 for i in range(8)]
    sections.append(f"## 条款8 第{change}版\n" + "8" * 5000)
    day = f"2026-12-{number:02d}"
    name = "unchanged" if operation == "rollback" else operation
    result = measure(store, day, name, "\n\n".join(sections), "手册")
    enforce(len(result["calls"]) == expected and result["reuse"] == reused, "跨版本断点使用不符")
    for previous, fingerprint in sample["records"].items():
        enforce(evidence(store, previous) == fingerprint, "原有分类、分段或写作依据被更改")
    sample["records"][day] = evidence(store, day)
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "产生了外部动作",
        )
    return sample


if __name__ == "__main__":
    replay(
        __file__,
        "operations-organization-rollback-",
        BASELINE,
        "organization_segments",
        {
            "seed": "legacy",
            "original": "legacy",
            "upgrade": "active",
            "revision": "active",
            "rollback": "legacy",
            "resume": "active",
            "legacy_edit": "legacy",
            "verify": "active",
        },
        stage,
    )
