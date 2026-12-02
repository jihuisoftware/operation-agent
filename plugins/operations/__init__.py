"""Operations business plugin; no state or scheduler is started at import time."""
import json


def register(ctx):
    from .cli import configure, main
    from .assistant_tools import register as register_assistant
    from .kanban_publication import register as register_kanban_publication
    from .kanban_collection import register as register_kanban_collection
    register_kanban_collection(ctx)
    register_assistant(ctx)
    register_kanban_publication(ctx)
    ctx.register_cli_command(name="ops", help="每日自动运营", setup_fn=configure, handler_fn=main)
    ctx.register_tool(
        name="operations_status", toolset="operations",
        schema={"name": "operations_status", "description": "读取运营目标、任务、来源和日报；对话管理使用绑定会话的运营工具。",
                "parameters": {"type": "object", "properties": {"business_id": {"type": "string"}, "topic_id": {"type": "string"}}}},
        handler=status)


def status(args, **kwargs):
    from .workspaces import Workspaces
    directory = Workspaces()
    if kwargs.get('session_id'):
        from .assistant_scope import session_root,topics
        root=session_root(kwargs['session_id'])
        allowed=topics(directory,root)
        if args.get('business_id') or args.get('topic_id'):
            if not any(t['business_id']==args.get('business_id') and t['id']==args.get('topic_id') for t in allowed):
                raise ValueError('主题不属于当前对话授权范围')
        elif len(allowed)==1:
            args={'business_id':allowed[0]['business_id'],'topic_id':allowed[0]['id']}
        else:
            return json.dumps({'topics':allowed},ensure_ascii=False)
    catalog = directory.catalog()
    scoped = args.get('business_id') or args.get('topic_id') or len([t for t in catalog['topics'] if not t['archived']]) == 1
    value = directory.store(args.get('business_id'), args.get('topic_id')).snapshot() if scoped else catalog
    return json.dumps(value, ensure_ascii=False)
