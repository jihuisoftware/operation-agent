"""Recover a standalone DSML call from chat-completions routes that emit tool syntax as text."""

import json
import re
from uuid import uuid4

from agent.acp_openai_bridge import build_openai_tool_call

from ..agent_tools import _validate

_CALLS = re.compile(r'<｜｜DSML｜｜ calls>\s*(.*?)</｜｜DSML｜｜ calls>', re.DOTALL)
_INVOKE = re.compile(r'<｜｜DSML｜｜ invoke name="(ops_[a-z_]+)">\s*(.*?)</｜｜DSML｜｜ invoke>\s*', re.DOTALL)
_PARAMETER = re.compile(
    r'<｜｜DSML｜｜ parameter name="(id|query)" string="true">([^<>]{1,160})</｜｜DSML｜｜ parameter>\s*'
)


def _arguments(body):
    args = {}
    offset = 0
    while offset < len(body):
        match = _PARAMETER.match(body, offset)
        if not match or match[1] in args:
            return None
        args[match[1]] = match[2]
        offset = match.end()
    return args


def parsed_calls(text, access):
    if not isinstance(text, str) or len(text) > 2048:
        return []
    envelope = _CALLS.fullmatch(text.strip())
    if not envelope:
        return []
    body = envelope[1]
    calls = []
    offset = 0
    limit = access.tool_limit if access.role == "topics" else 1
    while offset < len(body):
        match = _INVOKE.match(body, offset)
        if not match or match[1] not in access.names or len(calls) >= limit:
            return []
        name = match[1]
        args = _arguments(match[2])
        try:
            _validate(access._tools[name][1], args)
        except ValueError:
            return []
        calls.append((name, args))
        offset = match.end()
    return calls


def restore_call(response, tools, access):
    """Only translate an entire, authorized batch. Normal Agent dispatch still owns execution."""
    choices = getattr(response, "choices", None)
    if not choices or len(choices) != 1 or choices[0].finish_reason != "stop":
        return
    message = choices[0].message
    if message.tool_calls or getattr(message, "refusal", None):
        return
    calls = parsed_calls(message.content, access)
    available = {tool.get("function", {}).get("name") for tool in tools}
    if not calls or len(calls) > access.remaining or any(name not in available for name, _ in calls):
        return
    message.content = None
    message.tool_calls = [
        build_openai_tool_call(call_id="call_" + uuid4().hex, name=name, arguments=json.dumps(args))
        for name, args in calls
    ]
    choices[0].finish_reason = "tool_calls"
