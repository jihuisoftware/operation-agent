"""Hand a claimed card's manuscript to the owning profile's embedded publisher."""
import hashlib
import json
import os
from pathlib import Path

from . import writing_drafts
from .assistant_execute import writing_copy
from .business_folders import rooted
from .folder_library import LIMIT
from .store import encoded
from .workspaces import Workspaces, bind_scope


def guidance(session):
    from agent.delegation_context import owned_kanban_task
    if not owned_kanban_task():
        return ""
    return ("看板任务要求发布小红书时，必须使用 operations_kanban_publication 交给运营端内嵌窗口。"
            "先查 topics，按卡片明确的业务和主题选择，不能确定请阻塞询问。复用工作目录已有正文与获授权封面。"
            "交接待办使用 kanban_block 等待运营审核及发布回执；仅在返回 published 时报告已发布。不要另开 Chrome、调用通用浏览器发帖或复制登录状态。"
            "工具不可用时在卡片报告原因。")


def register(ctx):
    from tools.kanban_tools import _check_kanban_mode
    name = "operations_kanban_publication"
    ctx.register_system_prompt_section("operations.kanban-publication", guidance)
    ctx.register_tool(name=name, toolset="kanban", handler=handle, check_fn=_check_kanban_mode, schema={
        "name": name, "description": "把当前看板任务的小红书图文交给指定主题的运营端审核与内嵌窗口发布。topics 查业务主题，sources 查公开来源，submit 提交或读回原交接。",
        "parameters": {"type": "object", "required": ["action"], "additionalProperties": False,
                       "properties": {
                           "action": {"type": "string", "enum": ["topics", "sources", "submit"]},
                           "business_id": {"type": "string"}, "topic_id": {"type": "string"},
                           "title": {"type": "string"}, "text": {"type": "string", "description": "最终帖子正文"},
                           "cover": {"type": "string", "description": "任务目录内已获使用授权的封面相对路径"},
                           "source_ids": {"type": "array", "items": {"type": "string"},
                                          "description": "实际引用的本主题公开来源；缺少来源时保存可编辑草稿"}
                       }}})


def public_sources(store):
    with store.connection() as db:
        return [dict(r) for r in db.execute(
            "SELECT id,json_extract(data,'$.title') AS title,json_extract(data,'$.url') AS url "
            "FROM objects WHERE kind='source' AND coalesce(json_extract(data,'$.visibility'),'public')='public' "
            "ORDER BY created DESC LIMIT 200")]


def handle(args, **kwargs):
    from agent.delegation_context import owned_kanban_task
    from gateway.session_kanban import _bound_claim_is_live
    task = owned_kanban_task()
    context = {"task_id": task, "db": os.environ.get("HERMES_KANBAN_DB", ""),
               "run_id": os.environ.get("HERMES_KANBAN_RUN_ID", ""), "claim_lock": os.environ.get("HERMES_KANBAN_CLAIM_LOCK", "")}
    if not task or not _bound_claim_is_live(context):
        raise ValueError("当前会话没有此看板任务的有效执行权")
    directory = Workspaces()
    if args["action"] == "topics":
        catalog = directory.catalog()
        businesses = {b["id"]: b["name"] for b in catalog["businesses"] if not b["archived"]}
        result = [{**t, "business": businesses[t["business_id"]]} for t in catalog["topics"]
                  if not t["archived"] and t["business_id"] in businesses]
    else:
        store = directory.store(args.get("business_id"), args.get("topic_id"))
        if directory.blocked_by_archive(store.scope):
            raise ValueError("业务或主题已归档")
        with bind_scope(store.scope["business_id"], store.scope["id"]):
            if args["action"] == "sources":
                result = public_sources(store)
            elif args["action"] == "submit":
                result = submit(store, task, args)
            else:
                raise ValueError("未知看板发布操作")
    return json.dumps(result, ensure_ascii=False)


def submit(store, task, args):
    from .kanban_receipts import sync, account_target, receipt
    from .writing_submission import submit as submit_manuscript
    board_db = str(Path(os.environ["HERMES_KANBAN_DB"]).resolve(strict=True))
    key = "kanban-publication:" + hashlib.sha256(encoded([board_db, task]).encode()).hexdigest()
    with store.connection() as db:
        previous = db.execute("SELECT data FROM directory.preferences WHERE id=?", (key,)).fetchone()
        target = account_target(db, store.scope["business_id"])
    if previous:
        link = json.loads(previous[0])
        if link["topic"] != store.scope["id"]:
            raise ValueError("此卡片已交给其他主题，不能重复提交")
    else:
        if not all(isinstance(args.get(k), str) and args[k].strip() for k in ("text", "title", "cover")):
            raise ValueError("请提供标题、正文和获授权封面")
        sources = args.get("source_ids", [])
        if not isinstance(sources, list) or any(not isinstance(item, str) for item in sources):
            raise ValueError("引用来源格式无效")
        with store.connection() as db:
            available = db.execute("SELECT id FROM objects WHERE kind='source' AND id IN "
                                   "(SELECT value FROM json_each(?)) AND coalesce(json_extract(data,'$.visibility'),'public')='public'",
                                   (encoded(sources),)).fetchall()
        if set(sources) != {r["id"] for r in available}:
            raise ValueError("请选择当前主题实际引用的公开来源")
        file = rooted(Path(os.environ["HERMES_KANBAN_WORKSPACE"]).resolve(strict=True), args["cover"])
        if not file.is_file() or file.stat().st_size > LIMIT:
            raise ValueError("请选择任务目录内不超过 20 MB 的封面")
        with file.open("rb") as image:
            asset = store.add_asset(file.name, image.read(LIMIT + 1), True)
        data = {"text": args["text"], "title": args["title"], "cover_asset_id": asset, "source_ids": sources}
        link = {"task": task, "board_db": board_db, "topic": store.scope["id"], "target": target}
        result = writing_copy(store, data, key, kanban_link=link)
        link["draft"] = result["draft_id"]
    with store.connection() as db:
        draft = writing_drafts.read(db, link["draft"])
    if not draft.get("last_submission") and draft["revision"] == 1 and draft["source_ids"] and not draft["archived"]:
        version = store.policy()[0]
        submit_manuscript(store, draft["id"], {"request_id": f"board-{draft['id']}-{version}",
                                               "expected_revision": 1, "version": version})
    sync(store, [key])
    with store.connection() as db:
        detail, state = receipt(db, {**link, "business_id": store.scope["business_id"]})
    return {"draft_id": draft["id"], "detail": detail, "state": state}
