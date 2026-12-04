"""Resolve a live board claim and list its active operations destinations."""
import os


def current_task():
    from agent.delegation_context import owned_kanban_task
    from gateway.session_kanban import _bound_claim_is_live
    task = owned_kanban_task()
    context = {"task_id": task, "db": os.environ.get("HERMES_KANBAN_DB", ""),
               "run_id": os.environ.get("HERMES_KANBAN_RUN_ID", ""), "claim_lock": os.environ.get("HERMES_KANBAN_CLAIM_LOCK", "")}
    if not task or not _bound_claim_is_live(context):
        raise ValueError("当前会话没有此看板任务的有效执行权")
    return task


def topics(directory):
    catalog = directory.catalog()
    businesses = {b["id"]: b["name"] for b in catalog["businesses"] if not b["archived"]}
    return [{**t, "business": businesses[t["business_id"]]} for t in catalog["topics"]
              if not t["archived"] and t["business_id"] in businesses]
