"""Model-facing conversational operations. Authorization comes from the host turn, not tool arguments."""

import json
import time

from . import assistant_commands as commands
from . import assistant_scope as scopes
from .workspaces import Workspaces, bind_scope
from .policy import local_day

READS = (
    "scope",
    "bind",
    "extend_scope",
    "topics",
    "plan",
    "today",
    "runs",
    "upcoming",
    "content",
    "report",
    "actions",
    "versions",
    "flow",
    "budget",
    "receipts",
    "inbox",
    "assets",
)


def consent(title, value):
    from tools.approval_prompt import request_elicitation_consent

    result = request_elicitation_consent(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True),
        title,
        surface="operations",
        title=title,
    )
    if result != "accept":
        raise ValueError("本次操作未获用户确认")


def inspect_notifications(store, args):
    from . import messages

    if args.get("id"):
        detail = messages.detail(store, args["id"])
        if detail["kind"] == "dm":
            raise ValueError("请在互动页查看私信")
        return detail
    page = messages.listing(store, state=args.get("state", ""), before=args.get("before", 0))
    return {**page, "items": [item for item in page["items"] if item["kind"] != "dm"]}


def inspect(store, action, args):
    from . import daily_tasks, upcoming, assistant_flow, model_budget_settings

    if action == "plan":
        version, policy = store.policy()
        from .login_status import catalog

        login = next(
            row for row in catalog(store)["platforms"] if row["id"] == "xiaohongshu"
        )
        return {
            "version": version,
            "policy": policy,
            "account": {
                key: login[key]
                for key in ("account_id", "state", "account_mismatch", "confirmed_at")
            },
        }
    if action == "budget":
        return model_budget_settings.read_topic(store)
    if action == "today":
        today = daily_tasks.today(store)
        if store.workspace:
            from .operator_plan import snapshot
            from .operator_memory import retrieve
            plan = snapshot(store.workspace,store.scope["business_id"],card_only=True)
            today["plan_id"] = plan["plan_id"]
            today["strategy"] = [topic for topic in plan["strategy"].get("topics",[]) if topic["topic_id"]==store.scope["id"]]
            today["tasks"] = [{k:t[k] for k in ("id","stage","status","reason","question","expected_output","deadline") if k in t}
                              for t in plan["tasks"] if t["topic_id"]==store.scope["id"]][:24]
            today["experience"] = retrieve(store,today["day"],store.policy()[1]["goal"])
        return today
    if action == "upcoming":
        return upcoming.upcoming(store)
    if action == "inbox":
        return inspect_notifications(store,args)
    with store.connection() as db:
        if action == "flow":
            from .modules import TIMES

            saved = assistant_flow.current(db)
            _, policy = store.policy()
            return {
                **saved,
                "enabled_builtin_order": [
                    stage for stage in TIMES if policy["modules"][stage]
                ],
            }
        since = scopes.cutoff(store.workspace)
        where = []
        params = []
        if action in ("actions", "runs"):
            if action == "actions":
                where.append("kind!='dm'")
            field = "created" if action == "actions" else "started"
            columns = (
                "id,kind,target,state,day,created"
                if action == "actions"
                else "id,stage,slot,state,day,detail,started"
            )
            table = action
            for key in ("day", "state", "id"):
                if args.get(key):
                    where.append(key + "=?")
                    params.append(args[key])
        else:
            kinds = {
                "assets": ["asset"],
                "content": ["content", "writing_draft", "content_release"],
                "report": [
                    "report",
                    "analytics_report",
                    "industry_report",
                    "report_revision",
                ],
                "versions": ["policy", "workflow_version", "workflow_output"],
            }[action]
            field = "created"
            columns = "id,kind,data,created"
            table = "objects"
            where = ["kind IN (" + ",".join("?" * len(kinds)) + ")"]
            params = list(kinds)
            for key, column in [
                ("id", "id"),
                ("day", "json_extract(data,'$.day')"),
                ("state", "json_extract(data,'$.state')"),
            ]:
                if args.get(key):
                    where.append(column + "=?")
                    params.append(args[key])
        where.append("rowid<?")
        params.extend([int(args.get("before") or 2**63 - 1), 25])
        rows = db.execute(
            "SELECT rowid AS cursor,"
            + columns
            + " FROM "
            + table
            + " WHERE "
            + " AND ".join(where)
            + " ORDER BY rowid DESC LIMIT ?",
            params,
        )
        result = []
        for row in rows:
            item = dict(row)
            item["readonly"] = item[field] < since
            if "data" in item:
                value = json.loads(item.pop("data"))
                if args.get("id") and row["kind"] in (
                    "analytics_report",
                    "industry_report",
                ):
                    from .analysis_views import export

                    item["record"] = export(store, item["id"], "markdown", public=True)[
                        "content"
                    ]
                elif args.get("id") and row["kind"] in (
                    "content",
                    "report",
                    "report_revision",
                    "writing_draft",
                    "asset",
                    "workflow_version",
                    "policy",
                ):
                    item["record"] = value
                    if row["kind"] == "content":
                        from .content_release import load
                        from .content_edits import latest_action

                        item["release"] = load(db, item["id"])
                        attempt = latest_action(db, item["id"], value)
                        item["publication_action"] = (
                            {k: attempt[k] for k in ("id", "state", "created")}
                            if attempt
                            else None
                        )
                else:
                    item.update(
                        {
                            k: value[k]
                            for k in (
                                "title",
                                "name",
                                "content_id",
                                "publish_at",
                                "day",
                                "state",
                                "revision",
                                "version",
                            )
                            if k in value
                        }
                    )
            result.append(item)
        return result


def authorize_targets(directory, root, ids):
    allowed = scopes.topics(directory, root)
    by_id = {r["id"]: r for r in allowed}
    if ids is None:
        return allowed
    if (
        not isinstance(ids, list)
        or not ids
        or len(ids) != len(set(ids))
        or any(i not in by_id for i in ids)
    ):
        raise ValueError("目标不存在、重复或超出会话授权")
    return [by_id[i] for i in ids]


def read_tool(directory, root, args, call_id, turn_id):
    action = args.get("action", "scope")
    if action == "extend_scope":
        kind, previous, _ = scopes.resolve(directory, root)
        if kind != "management":
            raise ValueError("扩大范围请使用运营管理对话")
        ids = args.get("businesses")
        catalog = directory.catalog()["businesses"]
        if (
            not isinstance(ids, list)
            or not ids
            or not set(ids) <= {b["id"] for b in catalog}
        ):
            raise ValueError("请指定新增的业务")
        updated = sorted(set(previous) | set(ids))
        approve(
            directory,
            root,
            call_id,
            [
                {
                    "action": action,
                    "businesses": [
                        {"id": b["id"], "name": b["name"]}
                        for b in catalog
                        if b["id"] in updated
                    ],
                }
            ],
            turn_id,
            title="扩大本次管理对话的业务范围",
        )
        with directory.connection() as db:
            if not db.execute(
                "UPDATE assistant_chats SET businesses=? WHERE session_id=? AND kind='management' AND businesses=?",
                (json.dumps(updated), root, json.dumps(previous)),
            ).rowcount:
                raise ValueError("授权范围发生变化，请刷新")
        return {"scope": kind, "businesses": updated}
    if action == "bind":
        ids = args.get("businesses")
        with directory.connection() as db:
            bound = db.execute(
                "SELECT 1 FROM assistant_chats WHERE session_id=? UNION SELECT 1 FROM topic_chats WHERE session_id=?",
                (root, root),
            ).fetchone()
        if bound:
            raise ValueError("本对话已有运营范围，可通过 scope 查看")
        if not ids:
            return {
                "choose_businesses": [
                    {k: r[k] for k in ("id", "name")}
                    for r in directory.catalog()["businesses"]
                ]
            }
        chosen = [
            {"id": r["id"], "name": r["name"]}
            for r in directory.catalog()["businesses"]
            if r["id"] in ids
        ]
        if not isinstance(ids, list) or {r["id"] for r in chosen} != set(ids):
            raise ValueError("业务范围无效")
        approve(
            directory,
            root,
            call_id,
            [{"action": action, "businesses": chosen}],
            turn_id,
            title="确认本对话可管理的业务",
        )
        return scopes.bind(
            directory, root, ids, "business" if len(ids) == 1 else "management"
        )
    targets = authorize_targets(directory, root, args.get("topic_ids"))
    if action in ("scope", "topics"):
        kind,businesses,_=scopes.resolve(directory,root)
        result={"scope":kind,"topics":targets}
        if kind=="business":
            from .business_assistant import describe
            with directory.connection() as db:
                result["business"]=describe(directory,db,businesses[0])
        return result
    if action == "receipts":
        with directory.connection() as db:
            return [
                {"id": r["id"], "topic_id": r["topic_id"], **scopes.receipt_value(r)}
                for r in db.execute(
                    "SELECT * FROM assistant_receipts WHERE session_id=? ORDER BY rowid DESC LIMIT 50",
                    (root,),
                )
            ]
    if action not in READS:
        raise ValueError("未知查询")
    return [
        {
            "topic_id": t["id"],
            "business_id": t["business_id"],
            "name": t["name"],
            "records": inspect(
                directory.store(t["business_id"], t["id"]), action, args
            ),
        }
        for t in targets
    ]


def run(tool, args, session_id, call_id, turn_id=None):
    from .assistant_execute import execute

    root = scopes.session_root(session_id)
    directory = Workspaces()
    if turn_id and (
        tool != "inspect" or args.get("action") in ("bind", "extend_scope")
    ):
        with directory.connection() as db:
            if db.execute(
                "SELECT 1 FROM assistant_declined_turns WHERE session_id=? AND turn_id=?",
                (root, turn_id),
            ).fetchone():
                raise ValueError(
                    "本轮确认未通过，已停止后续写操作。等待用户新的明确指令"
                )
    if tool == "inspect":
        return read_tool(directory, root, args, call_id, turn_id)
    if not call_id:
        raise ValueError("缺少宿主工具调用标识")
    action = args["action"]
    data = args.get("parameters", {})
    commands.checked_args(tool, action, data)
    targets = authorize_targets(directory, root, args.get("topic_ids"))
    if not args.get("topic_ids") and len(targets) != 1:
        raise ValueError("请从 operations_inspect 返回的主题中明确选择目标")
    authorize_action(directory, root, action, data, targets)
    pending, results = prepare_targets(
        directory,
        root,
        tool,
        action,
        data,
        targets,
        call_id,
        args.get("expected_versions", {}),
    )
    if args.get("preview_only"):
        return {"preview": [item[3] for item in pending], "results": results}
    needs_consent = bool(
        len(targets) > 1
        or action not in commands.LOW
        or data.get("original")
        or data.get("recalculate")
        or any(view.get("previous_release") for _, _, _, view in pending)
    )
    until = time.time() + 600
    if pending and needs_consent:
        until = approve(directory, root, call_id, [p[3] for p in pending], turn_id)
    for topic, key, sig, view in pending:
        try:
            if needs_consent and time.time() >= until:
                raise ValueError("用户确认已过期")
            fresh = authorize_targets(directory, root, [topic["id"]])
            authorize_action(directory, root, action, data, fresh)
            store = directory.store(topic["business_id"], topic["id"])
            if store.scope["archived"] or store.scope["business_archived"]:
                raise ValueError("目标已归档")
            with bind_scope(topic["business_id"], topic["id"]):
                from .business_run import validate_epoch
                validate_epoch(store, view["run_epoch"])
                result = execute(store, view, key, root, sig)
            results.append(
                {
                    "topic_id": topic["id"],
                    "state": result.get("operation_state", "completed"),
                    "receipt_id": key,
                    "result": result,
                }
            )
        except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
            with directory.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                saved = scopes.receipt(db, key, sig)
                if saved is None:
                    scopes.record(
                        db,
                        "assistant_receipts",
                        key,
                        root,
                        topic["id"],
                        sig,
                        "refused",
                        {"detail": str(exc)},
                    )
            results.append(
                {
                    "topic_id": topic["id"],
                    "state": saved["state"] if saved else "refused",
                    "detail": str(exc),
                    "receipt_id": key,
                }
            )
    return {"results": results}


def authorize_action(directory, root, action, data, targets):
    scope = scopes.resolve(directory, root)[0]
    if action == "create_topic" and scope == "topic":
        raise ValueError("新建同业务主题请使用业务助手或管理对话")
    if action == "shared_budget":
        businesses = {b["id"] for b in directory.catalog()["businesses"]}
        if (
            scope != "management"
            or set(scopes.resolve(directory, root)[1]) != businesses
            or len(targets) != 1
        ):
            raise ValueError(
                "共享额度需要选择全部业务的管理对话，指定一个主题作为操作入口"
            )
    if action in ("link_account", "calendar"):
        catalog = directory.catalog()
        slot = next(
            b["account"]
            for b in catalog["businesses"]
            if b["id"] == targets[0]["business_id"]
        )
        affected = {
            b["id"]
            for b in catalog["businesses"]
            if b["account"] in (slot, data.get("account"))
        }
        if not affected <= set(scopes.resolve(directory, root)[1]):
            raise ValueError("该账号涉及本对话范围以外的业务")
    if action in ("link_account", "calendar") and scope == "topic":
        raise ValueError("需要业务或管理对话")
    if action in ("link_account", "calendar") and len(targets) != 1:
        raise ValueError("共享账号设置每次只处理一个目标")


def prepare_targets(
    directory, root, tool, action, data, targets, call_id, expected_versions
):
    pending = []
    results = []
    for topic in targets:
        identity = topic["id"]
        key = scopes.fingerprint([root, call_id, identity])
        sig = scopes.fingerprint([tool, action, data])
        try:
            with directory.connection() as db:
                saved = scopes.receipt(db, key, sig)
            if saved:
                results.append({"topic_id": identity, **saved})
                continue
            store = directory.store(topic["business_id"], identity)
            if store.scope["archived"] or store.scope["business_archived"]:
                raise ValueError("归档目标只读")
            with bind_scope(topic["business_id"], identity):
                view = commands.preview(store, action, data)
            if (
                identity in expected_versions
                and expected_versions[identity] != view["version"]
            ):
                raise ValueError("当前版本与预期不一致")
            pending.append((topic, key, sig, view))
        except (TypeError, KeyError, ValueError) as exc:
            results.append(
                {"topic_id": identity, "state": "refused", "detail": str(exc)}
            )
    return pending, results


def approve(directory, root, call_id, views, turn_id=None, *, title="确认运营变更"):
    if not call_id:
        raise ValueError("缺少宿主工具调用标识")
    proposal = scopes.fingerprint([root, call_id])
    expires = time.time() + 600
    with directory.connection() as db:
        db.execute(
            "INSERT INTO assistant_approvals VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
            (
                proposal,
                root,
                "pending",
                json.dumps(views, ensure_ascii=False),
                expires,
                scopes.now_iso(),
            ),
        )
        prior = db.execute(
            "SELECT * FROM assistant_approvals WHERE id=?", (proposal,)
        ).fetchone()
    if (
        prior["expires"] < time.time()
        or json.loads(prior["previews"]) != views
        or prior["decision"] == "declined"
    ):
        raise ValueError("确认已失效或被拒绝，请重新发起变更")
    if prior["decision"] != "approved":
        try:
            consent(title, views)
        except ValueError:
            with directory.connection() as db:
                if turn_id:
                    db.execute(
                        "INSERT OR IGNORE INTO assistant_declined_turns VALUES (?,?,?)",
                        (root, turn_id, scopes.now_iso()),
                    )
                db.execute(
                    "UPDATE assistant_approvals SET decision='declined',updated=? WHERE id=?",
                    (scopes.now_iso(), proposal),
                )
            raise
        with directory.connection() as db:
            if not db.execute(
                "UPDATE assistant_approvals SET decision='approved',updated=? WHERE id=? AND expires>? AND decision='pending'",
                (scopes.now_iso(), proposal, time.time()),
            ).rowcount:
                raise ValueError("确认已过期，请重新预览")
    return prior["expires"]


def register(ctx):
    descriptions = {
        "inspect": "读取授权范围、主题、计划、今日任务、运行、资料产出和回执。未绑定普通会话可用 bind 选择业务并请用户确认。",
        "configure": "在会话授权范围内设置主题。update_settings 的 patch 仅含 goal、audience、style、keywords；create_topic 和 rename_topic 使用 name。",
        "control": "管理指定的运行、排期和外部动作。先查真实记录 ID；有外部效果的操作会向用户展示一次性确认。",
        "workflow": "预览、发布和恢复流程版本。nodes 按拓扑顺序，含 id,type,after。自定义 analysis/audit 需 inputs,instruction,tokens,output。",
        "revise": "创建独立稿件、提交待审版本、生成封面、修订报告。用 content_id 或 report_id 指定已定位的新记录。",
    }

    def handler(tool):
        def invoke(args, session_id=None, **kwargs):
            from tools.approval_context import _approval_tool_call_id, _approval_turn_id

            return json.dumps(
                run(
                    tool,
                    args,
                    session_id,
                    _approval_tool_call_id.get(),
                    _approval_turn_id.get(),
                ),
                ensure_ascii=False,
            )

        return invoke

    for tool, description in descriptions.items():
        actions = READS if tool == "inspect" else list(commands.FIELDS[tool])
        fields = {
            "action": {"type": "string", "enum": list(actions)},
            "topic_ids": {"type": "array", "items": {"type": "string"}},
        }
        if tool == "inspect":
            fields.update({k: {"type": "string"} for k in ("id", "day", "state")})
            fields.update(
                before={"type": "integer"},
                businesses={"type": "array", "items": {"type": "string"}},
            )
        else:
            fields.update(
                expected_versions={
                    "type": "object",
                    "additionalProperties": {"type": "integer"},
                },
                preview_only={"type": "boolean"},
                parameters={
                    "type": "object",
                    "description": "; ".join(
                        f"{a}: {', '.join(sorted(v))}"
                        for a, v in commands.FIELDS[tool].items()
                    ),
                },
            )
        name = "operations_" + tool
        ctx.register_tool(
            name=name,
            toolset="operations",
            handler=handler(tool),
            schema={
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "required": ["action"],
                    "properties": fields,
                    "additionalProperties": False,
                },
            },
        )
