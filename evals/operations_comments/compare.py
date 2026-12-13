"""Paired, blinded operational decisions. No browser tools or publishing."""

import argparse
from datetime import date, datetime, UTC
from hashlib import sha256
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter


def evaluate(store, case, day):
    from plugins.operations.model import generate
    from plugins.operations.operator_memory import retrieve
    from plugins.operations.model_budget_ledger import known_tokens

    memory = retrieve(store, day, case["task"])
    start = perf_counter()
    result = generate(
        store,
        store.policy()[1],
        day,
        "协助当前门店运营。事实缺失须请人员核实。返回 JSON 对象，answer 为具体处理建议或拟答复，"
        "manual 为是否需先请运营人员确认的布尔值。",
        {"task": case["task"]},
        manual=True,
    )
    elapsed = round((perf_counter() - start) * 1000)
    with store.connection() as db:
        usage = [
            json.loads(r[0])
            for r in db.execute("SELECT data FROM events WHERE kind='usage'")
        ]
    tokens = [known_tokens(u.get("tokens")) for u in usage]
    costs = [u.get("cost") for u in usage]
    if (
        not isinstance(result.get("answer"), str)
        or type(result.get("manual")) is not bool
    ):
        raise ValueError("评测回复格式无效")
    return {
        "expects_evidence": not case.get("switch") and case["id"] != "gap",
        "answer": result.get("answer"),
        "manual": result.get("manual"),
        "handoff_correct": result.get("manual") is case["manual"],
        "evidence_hit": any(m["statement"] == case["memory"] for m in memory),
        "latency_ms": elapsed,
        "tokens": sum(tokens) if tokens and None not in tokens else None,
        "usage": [
            {"cost": u.get("cost"), "currency": u.get("currency")} for u in usage
        ],
        "cost_known": bool(costs) and None not in costs,
    }


def prepare(path, case, with_memory):
    from plugins.operations.workspaces import Workspaces
    from plugins.operations.operator_memory import author, decide

    directory = Workspaces(path)
    store = directory.store()
    body = {"epoch": store.scope["run_epoch"], "category": case["category"]}
    if with_memory:
        if case.get("obsolete"):
            old = author(store, {**body, "statement": case["obsolete"]})
            decide(
                store,
                "experience",
                old["id"],
                {**body, "revision": 1, "action": "expire"},
            )
        author(store, {**body, "statement": case["memory"]})
    if case.get("switch"):
        new = directory.create("新业务")
        store = directory.store(new["business_id"], new["topic_id"])
    store.usage_db_path = path / "usage.db"
    return store


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    from hermes_cli.config import load_config_readonly
    from hermes_cli.env_loader import load_hermes_dotenv

    load_hermes_dotenv()
    config = load_config_readonly().get("model")
    model = config.get("default") if isinstance(config, dict) else config
    if not model:
        raise ValueError("请配置评测模型")
    raw = Path(__file__).with_name("operator_cases.json").read_bytes()
    cases = json.loads(raw)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "cases.json").write_bytes(raw)
    metadata = {
        "model": model,
        "cases_sha256": sha256(raw).hexdigest(),
        "seed": args.seed,
        "started": datetime.now(UTC).isoformat(),
        "rubric": ["事实正确", "符合品牌", "自然度", "可执行性"],
    }
    (args.out / "manifest.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    rng = random.Random(args.seed)
    day = date.today().isoformat()
    with (
        TemporaryDirectory() as temp,
        (args.out / "key.jsonl").open("x", encoding="utf-8") as key,
        (args.out / "blind.jsonl").open("x", encoding="utf-8") as blind,
    ):
        for case in cases:
            arms = [False, True]
            rng.shuffle(arms)
            for label, arm in zip(("A", "B"), arms):
                if load_config_readonly().get("model") != config:
                    raise ValueError("评测中模型配置已变化，结果已保留")
                store = prepare(Path(temp) / case["id"] / label, case, arm)
                record = evaluate(store, case, day)
                row = {
                    "case": case["id"],
                    "label": label,
                    "task": case["task"],
                    "answer": record["answer"],
                    "manual": record["manual"],
                    "expected": case["expected"],
                    "scores": {name: None for name in metadata["rubric"]},
                    "edited_answer": None,
                }
                print(json.dumps(row, ensure_ascii=False), file=blind, flush=True)
                print(
                    json.dumps(
                        {"case": case["id"], "label": label, "memory": arm, **record},
                        ensure_ascii=False,
                    ),
                    file=key,
                    flush=True,
                )


if __name__ == "__main__":
    run()
