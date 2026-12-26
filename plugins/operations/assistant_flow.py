"""Versioned DAGs over the existing claim, quota, review and account execution paths."""

import json
import re

from .modules import TIMES
from .policy import now_iso
from .store import encoded

CUSTOM = {"analysis", "audit"}
INPUTS = {"source", "organized_source", "brief", "content"}


def validate(nodes):
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 32:
        raise ValueError("流程需要 1 至 32 个步骤")
    seen = set()
    normalized = []
    for node in nodes:
        if not isinstance(node, dict) or set(node) - {
            "id",
            "type",
            "after",
            "inputs",
            "instruction",
            "tokens",
            "output",
            "when",
            "on_failure",
        }:
            raise ValueError("未知流程字段")
        name = node.get("id", "")
        kind = node.get("type", name)
        deps = node.get("after", [])
        if (
            not isinstance(name, str)
            or name in seen
            or not isinstance(deps, list)
            or not set(deps) <= seen
        ):
            raise ValueError("节点重复、依赖缺失或顺序成环，请先列出依赖步骤")
        item = {"id": name, "type": kind, "after": deps}
        if kind in CUSTOM:
            if not re.fullmatch("custom_[a-z0-9_]{1,44}", name):
                raise ValueError("自定义节点使用 custom_ 开头的唯一标识")
            inputs = node.get("inputs", [])
            instruction = node.get("instruction", "")
            budget = node.get("tokens")
            if (
                not isinstance(inputs, list)
                or not set(inputs) <= INPUTS
                or not (inputs or deps)
            ):
                raise ValueError("自定义节点需要已登记的资料或前置产出")
            if (
                not isinstance(instruction, str)
                or not 1 <= len(instruction) <= 2000
                or type(budget) is not int
                or not 512 <= budget <= 16000
            ):
                raise ValueError("请填写指令及 512 至 16000 Token 的节点预算")
            output = node.get("output", "text")
            if output not in ("text", "items"):
                raise ValueError("输出格式为 text 或 items")
            when = node.get("when", "always")
            failure = node.get("on_failure", "block")
            if (
                when not in ("always", "has_inputs")
                or failure not in ("block", "continue")
                or (kind == "audit" and failure != "block")
            ):
                raise ValueError("无效的执行条件或失败策略")
            item.update(when=when, on_failure=failure)
            item.update(
                inputs=inputs, instruction=instruction, tokens=budget, output=output
            )
        elif name not in TIMES or kind != name or set(node) - {"id", "type", "after"}:
            raise ValueError("内置步骤类型无效")
        normalized.append(item)
        seen.add(name)
    if "publish" in seen and "content" in seen:
        ancestors = {}
        for n in normalized:
            ancestors[n["id"]] = set(n["after"]).union(
                *(ancestors[d] for d in n["after"])
            )
        if "content" not in ancestors["publish"]:
            raise ValueError("包含写稿和发布时，发布必须依赖写稿")
    return normalized


def current(db):
    row = db.execute(
        "SELECT data FROM objects WHERE kind='workflow_version' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    return json.loads(row[0]) if row else {"version": 0, "nodes": None}


def save(db, nodes, expected):
    previous = current(db)
    if previous["version"] != expected:
        raise ValueError("流程版本已变化，请重新预览")
    value = {
        "version": expected + 1,
        "nodes": validate(nodes) if nodes is not None else None,
    }
    db.execute(
        "INSERT INTO objects VALUES (?,'workflow_version',?,?)",
        (f"workflow:{value['version']}", encoded(value), now_iso()),
    )
    return value


def definition(db, day, batch, *, persist=False):
    key = "workflow-batch:" + batch
    row = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='workflow_batch'", (key,)
    ).fetchone()
    if row:
        version = json.loads(row[0])["version"]
    else:
        version = current(db)["version"]
        # Batches already underway before this capability keep their original behavior.
        pattern = "daily:%" if batch.startswith("day:") else batch
        if db.execute(
            "SELECT 1 FROM runs WHERE day=? AND (slot=? OR (? AND (slot LIKE 'daily:%' OR slot LIKE 'poll:%'))) LIMIT 1",
            (day, pattern, batch.startswith("day:")),
        ).fetchone():
            version = 0
        if persist:
            db.execute(
                "INSERT INTO objects VALUES (?,'workflow_batch',?,?)",
                (key, encoded({"version": version}), now_iso()),
            )
    saved = db.execute(
        "SELECT data FROM objects WHERE id=?", (f"workflow:{version}",)
    ).fetchone()
    return version, json.loads(saved[0])["nodes"] if saved else None


def pin(store, day, batch, *, persist=True):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if persist else "BEGIN")
        store.workflow_version, store.workflow_nodes = definition(db, day, batch, persist=persist)
    store.workflow_batch = batch


def eligible(store, day):
    with store.connection() as db:
        return eligible_nodes(db, day, store.workflow_batch, store.workflow_nodes)


def eligible_nodes(db, day, batch, nodes):
    if batch.startswith("day:"):
        rows = db.execute(
            "SELECT stage,state FROM runs WHERE day=? AND (slot LIKE 'daily:%' OR slot LIKE 'poll:%') ORDER BY rowid",
            (day,),
        )
    else:
        rows = db.execute(
            "SELECT stage,state FROM runs WHERE day=? AND (slot=? OR substr(slot,1,?)=?) ORDER BY rowid",
            (day, batch, len(batch) + 7, batch + ":retry:"),
        )
    states = dict(rows)
    nodes_by_id = {n["id"]: n for n in nodes}

    def satisfied(dependency):
        state = states.get(dependency)
        return state == "completed" or (
            nodes_by_id[dependency].get("on_failure") == "continue"
            and state in ("failed", "skipped", "needs_attention")
        )

    return [node for node in nodes if all(satisfied(d) for d in node["after"])]


def ordered(store, day, steps, *, custom_allowed=True):
    nodes = getattr(store, "workflow_nodes", None)
    if nodes is None:
        yield from steps
        return
    steps = list(steps)
    for node in eligible(store, day):
        if node["type"] in CUSTOM:
            if not custom_allowed:
                continue
            slot = "daily:workflow:" + str(store.workflow_version)
            with store.connection() as db:
                claimed = db.execute(
                    "SELECT 1 FROM runs WHERE day=? AND stage=? AND slot=?",
                    (day, node["id"], slot),
                ).fetchone()
            if not claimed:
                yield day, node["id"], slot
        else:
            yield from (s for s in steps if s[1] == node["id"])


def queue_view(store, day, batch):
    from copy import copy

    view = copy(store)
    pin(view, day, batch, persist=False)
    return view


def daily_steps(store, policy, now):
    from .daily_tasks import available, period

    local, opened = period(policy, now)
    day = local.date().isoformat()
    candidates = list(available(store, policy, now))
    days = dict.fromkeys([*(entry[0] for entry in candidates), day])
    from .plan_reruns import day_owner
    with store.connection() as db:
        days = [date for date in days if not day_owner(db, date)]
    for date in days:
        view = (
            store
            if getattr(store, "workflow_batch", None) == "day:" + date
            else queue_view(store, date, "day:" + date)
        )
        custom_allowed = (
            date == day
            and opened
            and not policy["paused"]
            and (not policy["deadline"] or date <= policy["deadline"][:10])
        )
        yield from ordered(
            view,
            date,
            (entry for entry in candidates if entry[0] == date),
            custom_allowed=custom_allowed,
        )


def previous_outputs(store, node):
    return [
        r["output"]
        for r in store.objects("workflow_output")
        if r["batch"] == store.workflow_batch and r["node"] in node["after"]
    ]


def execute_custom(store, policy, day, node):
    from .model import generate

    inputs = {"previous": previous_outputs(store, node), "records": []}
    for kind in node["inputs"]:
        for row in store.objects(kind, day, limit=8):
            if (
                row.get("debug_id")
                or row.get("visibility", "public") != "public"
                or row.get("analysis_context")
            ):
                continue
            inputs["records"].append(
                {
                    "id": row["id"],
                    "text": str(row.get("summary") or row.get("title") or "")[:160],
                }
            )
    if node.get("when") == "has_inputs" and not any(inputs.values()):
        from .outcomes import StageSkipped

        raise StageSkipped("当前批次没有符合条件的输入")
    instruction = (
        node["instruction"]
        + "。只返回 JSON，字段 "
        + node["output"]
        + (" 为字符串。" if node["output"] == "text" else " 为字符串数组。")
    )
    remaining = node["tokens"] - len((encoded(inputs) + instruction).encode()) - 256
    if remaining < 32:
        raise ValueError("节点输入已超出预算，请减少输入或提高节点额度")
    result = generate(
        store, policy, day, instruction, inputs, output_limit=min(remaining, 4000)
    )
    value = result.get(node["output"])
    if (
        node["output"] == "text"
        and not isinstance(value, str)
        or node["output"] == "items"
        and not (isinstance(value, list) and all(isinstance(v, str) for v in value))
    ):
        raise ValueError("自定义步骤返回的格式与流程定义不一致")
    saved = store.put(
        "workflow_output",
        {
            "day": day,
            "batch": store.workflow_batch,
            "node": node["id"],
            "version": store.workflow_version,
            "input_ids": [i["id"] for i in inputs["records"]],
            "output": value,
        },
    )
    return "已保存步骤产出 " + saved
