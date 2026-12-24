"""Recover a standalone DSML call from chat-completions routes that emit tool syntax as text."""

import json
import re
from uuid import uuid4

from agent.acp_openai_bridge import build_openai_tool_call

from ..agent_tools import _validate

_CALL = re.compile(
    r'<｜｜DSML｜｜ calls>\s*<｜｜DSML｜｜ invoke name="(ops_[a-z_]+)">\s*'
    r'(.*?)</｜｜DSML｜｜ invoke>\s*</｜｜DSML｜｜ calls>', re.DOTALL
)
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


def restore_call(response, tools, access):
    """Only translate an entire, authorized call. Normal Agent dispatch still owns execution."""
    choices = getattr(response, "choices", None)
    if not choices or len(choices) != 1 or choices[0].finish_reason != "stop":
        return
    message = choices[0].message
    text = message.content
    if message.tool_calls or getattr(message, "refusal", None) or not isinstance(text, str) or len(text) > 2048:
        return
    match = _CALL.fullmatch(text.strip())
    if not match:
        return
    name, body = match.groups()
    if name not in access.names or not any(t.get("function", {}).get("name") == name for t in tools):
        return
    args = _arguments(body)
    try:
        _validate(access._tools[name][1], args)
    except ValueError:
        return
    call = build_openai_tool_call(call_id="call_" + uuid4().hex, name=name, arguments=json.dumps(args))
    message.content = None
    message.tool_calls = [call]
    choices[0].finish_reason = "tool_calls"
