"""Offline paired measurement of actual requests, with a deterministic local extraction fixture."""

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import paired

BASELINE = "d42adec6dd8fd86da345b33e677062f301d0a762"
URL = "https://docs.invalid/guide"
CASES = (
    ("initial", ()),
    ("tail", (8,)),
    ("middle", (2,)),
    ("two_groups", (1, 6)),
    ("all_changed", tuple(range(9))),
    ("new_title", (8,)),
    ("unchanged", ()),
    ("edited_after_unchanged", (8,)),
)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def portion(data):
    rows = []
    for source in data["sources"]:
        body = source["text"]
        if data["task"] == "organize_merge":
            headings = [r["summary"] for r in json.loads(body)]
            summary = "；".join(headings)
        else:
            summary = body.splitlines()[0]
        rows.append(
            dict(
                source_id=source["id"],
                category="方法教程",
                relevant=True,
                summary=summary,
                facts=[summary],
                opinions=[],
                uncertainties=[],
                keywords=["手册"],
            )
        )
    return {"items": rows}


def measure(store, day, name, text, title, *, expected_segments=9):
    from plugins.operations import collection, organization, run_receipts
    from plugins.operations.collection_revisit import snapshot
    from plugins.operations.outcomes import describe

    version, policy = store.policy()
    history, earlier, known = snapshot(store, policy["topic"], day)
    calls = []

    async def extract(urls, **_):
        enforce(urls == [URL], "出现额外网页请求")
        return json.dumps({"results": [dict(title=title, author="本机演练", content=text)]})

    def transport(**kwargs):
        messages = kwargs["messages"]
        data = json.loads(messages[1]["content"])
        calls.append(dict(request=digest(messages), characters=sum(len(m["content"]) for m in messages)))
        result = json.dumps(portion(data), ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=result))], usage=None)

    with (
        patch("tools.web_tools.web_extract_tool", extract),
        patch("agent.auxiliary_client.call_llm", transport),
    ):
        collection.read(store, policy, day, URL, {}, 1, earlier.get(URL), known, history.get(URL))
        (source,) = store.objects("source", day)
        run = store.start_run(day, "organize", "manual:" + name, version)
        result = organization.organize(store, policy, day, version)
        state, detail = describe("organize", result)
        store.finish_run(run, state, detail, result=result)

    receipt = run_receipts.read(store, run)["run"]
    usage = receipt["usage"]
    if name == "unchanged":
        enforce(not calls and usage is None and result["reused"] == 1, "重复采集未复用整篇或出现额外用量")
    else:
        enforce(usage["requests"] == len(calls), "计费预留与模型调用数量不一致")
        enforce(usage["unpriced"] and usage["tokens"] is None, "缺失的用量或费用被当作已确认")
    (row,) = store.objects("organized_source", day)
    enforce(receipt["state"] == "completed" and result["pending"] == 0, "资料未完整整理")
    enforce(row["coverage"]["complete"] and row["coverage"]["segments_completed"] == expected_segments, "没有覆盖全部分段")
    enforce(
        row["source_id"] == source["id"]
        and row["source_signature"] == organization.material_id(policy, source),
        "资料关联错误",
    )
    expected = "；".join(block.splitlines()[0] for block in text.split("\n\n"))
    enforce(row["summary"] == expected, "更新的条款缺失或顺序改变")
    fields = (
        "source_id",
        "category",
        "relevant",
        "summary",
        "facts",
        "opinions",
        "uncertainties",
        "keywords",
    )
    return {
        "calls": calls,
        "product": digest([row[key] for key in fields]),
        "reuse": result.get("reused_segments", 0),
    }


def stage(store, operation, sample):
    if operation == "seed":
        version, policy = store.policy()
        policy.update(enabled=True, topic="工程手册", goal="保留原文顺序和修订内容")
        policy["modules"].update(research=True, organize=True)
        store.configure(policy, version)
        return {"topic": store.scope["id"]}
    enforce(store.scope["id"] == sample["topic"], "样本主题不一致")
    result = {}
    sections = [f"## 条款{i} 初稿\n" + str(i) * 5000 for i in range(9)]
    title = "手册"
    for index, (name, changed) in enumerate(CASES, 1):
        for pos in changed:
            sections[pos] = f"## 条款{pos} 第{index}版\n" + str(pos) * 5000
        if name == "new_title":
            title = "新版手册"
        result[name] = measure(store, f"2026-12-{index:02d}", name, "\n\n".join(sections), title)
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "产生了外部动作",
        )
    return result


def compare(before, after):
    for name, changed in CASES:
        old, new = before[name], after[name]
        enforce(old["product"] == new["product"], "整理字段不同")
        previous = 0 if name == "unchanged" else 4
        expected = previous if not changed or name == "new_title" else len({n // 4 for n in changed}) + 1
        enforce(len(old["calls"]) == previous and len(new["calls"]) == expected, "请求数量不符")
        if name == "edited_after_unchanged":
            enforce(new["reuse"] == 8, "跨日未延续原有分段")
        enforce(all(c in old["calls"] for c in new["calls"]), "保留请求的模型输入发生变化")
        print(name, "requests", len(old["calls"]), "->", len(new["calls"]), "reused parts", new["reuse"])
    for key, group in (("baseline", before), ("current", after)):
        calls = [c for row in group.values() for c in row["calls"]]
        print(
            key,
            "completed",
            len(group),
            "requests",
            len(calls),
            "input characters",
            sum(c["characters"] for c in calls),
        )
    print("Synthetic documents and output oracle. No provider token or price measurements.")


if __name__ == "__main__":
    paired(__file__, "operations-organization-pair-", BASELINE, "organization_segments", stage, compare)
