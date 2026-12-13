"""Offline retrieval contract benchmark for the operating assistant."""

from datetime import date, timedelta, datetime, UTC
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from plugins.operations.operator_memory import author, decide, retrieve
from plugins.operations.workspaces import Workspaces


def evaluate(root):
    directory = Workspaces(root)
    store = directory.store()
    epoch = store.scope["run_epoch"]
    day = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    def save(text, category):
        return author(store, {"epoch": epoch, "category": category, "statement": text})

    previous = save("雨天露台开放", "行业知识")
    decide(
        store,
        "experience",
        previous["id"],
        {"epoch": epoch, "revision": 1, "action": "remove"},
    )
    current = save("雨天露台关闭", "行业知识")
    style = save("聊天短句可用空格", "长期偏好")
    sample = save("本次指南采用自然光", "视觉风格")
    decide(
        store,
        "experience",
        sample["id"],
        {"epoch": epoch, "revision": 1, "action": "trial"},
    )
    from plugins.operations.operator_plan import scheduled

    version, policy = store.policy()
    slot = "daily:visual-sample"
    list(scheduled(store, policy, datetime.now(UTC), [(day, "content", slot)]))
    store.usage_db_path = root / "usage.db"
    run = store.start_run(day, "content", slot, version)
    trials = [
        ("更新门店规则", store, day, "雨天露台", {current["id"]}, {previous["id"]}),
        ("长期偏好", store, tomorrow, "评论", {style["id"]}, set()),
        ("今天试一次", store, day, "指南", {sample["id"]}, set()),
        ("次日恢复", store, tomorrow, "指南", set(), {sample["id"]}),
        (
            "缺少营业时间资料",
            store,
            day,
            "今晚几点关门",
            set(),
            {previous["id"], current["id"]},
        ),
    ]

    def measure(name, target, when, question, required, excluded):
        start = perf_counter()
        found = {r["id"] for r in retrieve(target, when, question)}
        return {
            "case": name,
            "passed": required <= found and not excluded & found,
            "retrieved": len(found),
            "latency_ms": round((perf_counter() - start) * 1000, 2),
        }

    results = [measure(*trial) for trial in trials]
    store.finish_run(run, "completed")
    results.append(measure("同日其他任务", store, day, "指南", set(), {sample["id"]}))
    other = directory.create("另一业务")
    second = directory.store(other["business_id"], other["topic_id"])
    results.append(
        measure(
            "业务隔离",
            second,
            day,
            "露台指南",
            set(),
            {style["id"], current["id"], sample["id"]},
        )
    )
    return results


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        results = evaluate(Path(tmp))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(case["passed"] for case in results) else 1)
