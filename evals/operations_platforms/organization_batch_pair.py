"""Offline comparison of request boundaries after a manual grows, shrinks or gains appendices."""
import sys
from unittest.mock import patch

from organization_pair import BASELINE as BEFORE_GROUPS, digest, measure, stage as configure
from package_upgrade import enforce
from version_steps import paired

BASELINE = "4c83ddd2b96f23473fbbd5b0866e4ba3eaf9e5fa"


def section(letter, revision, *, example=False):
    text = ('["","",""],' * 480) if example else letter * 5000
    return f"## {letter}{revision}\n{text}"


def cases():
    # The headings are the checked facts. Quoted configuration examples change
    # the JSON size without changing the number or order of the sections.
    blocks = [section(letter, 1) for letter in "ABCDEFGHIJKLMNOPQ"]
    title = "示例手册"
    yield "initial", title, "\n\n".join(blocks)
    blocks[0] = section("A", 2, example=True)
    yield "front_expanded", title, "\n\n".join(blocks)
    blocks[0] = section("A", 3)
    yield "front_reduced", title, "\n\n".join(blocks)
    blocks += [section("R", 1), section("S", 1)]
    yield "append", title, "\n\n".join(blocks)
    blocks[1] = section("B", 2)
    yield "edit_after_append", title, "\n\n".join(blocks)
    blocks[4] = section("E", 2, example=True)
    yield "middle_expanded", title, "\n\n".join(blocks)
    blocks[3], blocks[16] = section("D", 2), section("Q", 2)
    yield "separate_edits", title, "\n\n".join(blocks)
    blocks[4] = section("E", 3)
    yield "middle_reduced", title, "\n\n".join(blocks)
    blocks.pop()
    yield "remove_tail", title, "\n\n".join(blocks)
    title = "更新的手册"
    blocks[9] = section("J", 2)
    yield "metadata", title, "\n\n".join(blocks)
    blocks.insert(0, section("X", 1))
    yield "shifted_positions", title, "\n\n".join(blocks)
    blocks = [section(letter, 4) for letter in "XABCDEFGHIJKLMNOPQR"]
    yield "rewrite", title, "\n\n".join(blocks)
    yield "unchanged", title, "\n\n".join(blocks)


def stage(store, operation, sample):
    from plugins.operations import organization
    from plugins.operations.organization_reuse import FIELDS

    if operation == "seed":
        return configure(store, operation, sample)
    enforce(sample["topic"] == store.scope["id"], "对照的主题发生变化")
    results = {}
    for index, (name, title, text) in enumerate(cases(), 1):
        day = f"2026-12-{index:02d}"
        count = len(text.split("\n\n"))
        # The capture timestamp is part of the evidence given to the writer.
        # Both runs observe the same input document at the same instant.
        with patch("plugins.operations.collection.now_iso", return_value=day + "T01:00:00+00:00"):
            item = measure(store, day, name, text, title, expected_segments=count)
        sources, evidence = organization.production_evidence(store, store.policy()[1], day)
        enforce(len(evidence) == len(sources) == 1, "写作依据不完整")
        item["writing"] = digest(evidence)
        if name != "unchanged":
            parts = sorted(store.objects("organization_part", day), key=lambda r: int(r["segment_id"].rsplit(":", 1)[1]))
            enforce(len(parts) == count, "缺少分段检查点")
            for pos, row in enumerate(parts):
                enforce(row["source_id"] == sources[0]["id"] and row["segment_id"].endswith(f":{pos}"), "原文位置不匹配")
            item["parts"] = digest([{k: p.get(k) for k in FIELDS} for p in parts])
        results[name] = item
    with store.connection() as db:
        for table in ("commands", "actions", "write_permits"):
            enforce(not db.execute(f"SELECT 1 FROM {table}").fetchone(), "发生外部操作")
    return results


def compare(before, after):
    enforce(before.keys() == after.keys(), "缺少文档版本")
    for name, old in before.items():
        new = after[name]
        for key in ("product", "writing", "parts"):
            enforce(old.get(key) == new.get(key), f"{name} 的 {key} 结果不一致")
        prior, current = old["calls"], new["calls"]
        enforce(len(current) <= len(prior), f"{name} 调用次数增加")
        if prior:
            enforce(current and current[-1] == prior[-1], f"{name} 汇总输入不一致")
        if name in {"initial", "metadata", "shifted_positions", "rewrite"}:
            enforce(current == prior and not new["reuse"], "不应跨版本沿用分段")
        if name in {"front_expanded", "middle_expanded", "middle_reduced"}:
            enforce(len(current) < len(prior), "未减少容量变化导致的请求")
        print(name, len(prior), "->", len(current), "reused parts", new["reuse"])
    for name, data in (("before", before), ("after", after)):
        requests = [call for sample in data.values() for call in sample["calls"]]
        print(name, "completed", len(data), "requests", len(requests), "input characters",
              sum(row["characters"] for row in requests))
    print("Local deterministic transport. No provider quality, token usage or pricing measured.")


if __name__ == "__main__":
    revision = BASELINE
    if sys.argv[1:] == ["--before-groups"]:
        revision = BEFORE_GROUPS
        sys.argv.pop()
    if len(sys.argv) == 1:
        print("Comparing current plugin against", revision, flush=True)
    paired(__file__, "operations-organization-batches-", revision, "organization_segments", stage, compare)
