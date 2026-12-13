"""Summarize paired operator decisions after the blinded reviewer has rated both arms."""

import argparse
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import json
from pathlib import Path
from statistics import mean


def summary(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    cases = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    expected = {(case["id"], arm) for case in cases for arm in ("A", "B")}

    def indexed(filename):
        rows = [
            json.loads(line)
            for line in (folder / filename).read_text(encoding="utf-8").splitlines()
        ]
        indexed_rows = {(r["case"], r["label"]): r for r in rows}
        if set(indexed_rows) != expected or len(rows) != len(expected):
            raise ValueError("请先完成所有成对样本，题号和组别须唯一")
        return indexed_rows

    key = indexed("key.jsonl")
    ratings = indexed("blind.jsonl")
    groups = defaultdict(lambda: defaultdict(list))
    cost = defaultdict(Counter)
    for identity, record in key.items():
        review = ratings[identity]
        if review["answer"] != record["answer"]:
            raise ValueError("原始回复已变化，请将人工定稿填入 edited_answer")
        name = "本地经验检索" if record["memory"] else "空经验"
        group = groups[name]
        for field in ("handoff_correct", "latency_ms", "tokens"):
            if record[field] is not None:
                group[field].append(record[field])
        if record["expects_evidence"]:
            group["evidence_hit"].append(record["evidence_hit"])
        if record["cost_known"]:
            for receipt in record["usage"]:
                cost[name][receipt["currency"] or "未知币种"] += receipt["cost"]
        else:
            group["unknown_cost"].append(1)
        for field in manifest["rubric"]:
            score = review["scores"][field]
            if type(score) is not int or not 1 <= score <= 5:
                raise ValueError(f"请完成 {identity} 的 {field} 评分")
            group[field].append(score)
        edited = review["edited_answer"]
        if isinstance(edited, str):
            group["修改比例"].append(
                1 - SequenceMatcher(None, review["answer"], edited).ratio()
            )
    return {
        name: {
            "均值": {
                k: round(mean(v), 4) for k, v in group.items() if k != "unknown_cost"
            },
            "用量有回执的调用数": len(group.get("tokens", [])),
            "已知费用合计": dict(cost[name]),
            "费用未知样本": len(group.get("unknown_cost", [])),
        }
        for name, group in groups.items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(summary(parser.parse_args().folder), ensure_ascii=False, indent=2))
