"""Structured provider boundary shared by operations workflow tests."""


def organized_response(data):
    return {'items': [{'source_id': s['id'], 'category': '方法教程', 'relevant': True,
                       'summary': '来源方法摘要', 'facts': ['原文记录的方法'], 'opinions': [],
                       'uncertainties': ['尚未独立核实'], 'keywords': ['方法']} for s in data['sources']]}


def prepare_materials(store, policy, day, monkeypatch):
    from plugins.operations import organization
    with monkeypatch.context() as scoped:
        scoped.setattr(organization, 'generate', lambda *args: organized_response(args[-1]))
        return organization.organize(store, policy, day, store.policy()[0])


def industry_response(data):
    return {'findings': [{'view': 'content', 'dimension': '需求', 'title': '关注具体使用需求', 'text': '样本提示可验证这一方向',
                         'evidence_ids': [data['evidence'][0]['id']], 'scope': '本次样本', 'counter': '未找到反向证据', 'unknowns': '不能外推全行业'}]}


def passing_cover_review():
    return {"pass": True, "issues": [], "suggestions": [], "reason": "文字清晰、排版合理",
            "scores": {"readability": 95, "layout": 93, "relevance": 96, "consistency": 92}}


def install_test_designer(monkeypatch):
    """Emulate the optional plugin at its exchange boundary for manuscript workflow tests."""
    from contextlib import contextmanager
    import hashlib
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from PIL import Image
    from plugins.operations import designer_render

    @contextmanager
    def exchange(spec, source=None):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            phase = spec['phase']
            if phase == 'design':
                title = spec['brief']['title']
                result = {'design': {'template': 'editorial', 'title': title}, 'panel': 'bottom',
                          'reason': '适合稿件', 'background_prompt': '', 'usage': {'total_tokens': 10}}
            elif phase == 'review':
                result = {'review': passing_cover_review(), 'usage': {'total_tokens': 10}}
            else:
                color = '#' + hashlib.sha256(spec['title'].encode()).hexdigest()[:6]
                Image.new('RGB', (1080, 1440), color).save(folder / ('cover.jpg' if source else 'cover.png'))
                result = {}
            yield folder, result
    monkeypatch.setattr(designer_render, 'check_plugin', lambda: None)
    monkeypatch.setattr(designer_render, 'exchange', exchange)


def editorial_outline(data):
    return {'question': '读者应如何选择？', 'angle': '比较来源中的条件', 'points': [
        {'claim': '来源记录的做法', 'use': '按条件试用', 'limit': '仅限当前样本',
         'source_ids': [row['id'] for row in data['sources']]}]}


def mock_content_model(monkeypatch, respond):
    from plugins.operations import content, content_writer

    def editorial(store, policy, day, instruction, data, **kwargs):
        if data.get('writing_stage') == 'writing_outline':
            return editorial_outline(data)
        return respond(store, policy, day, instruction, data)

    monkeypatch.setattr(content_writer, 'generate', editorial)
    monkeypatch.setattr(content, 'generate', respond)


def mock_writing_session(monkeypatch, provider):
    from unittest.mock import Mock
    from plugins.operations import content

    monkeypatch.setattr(content, 'PlanningSession', lambda access: Mock(history=None, side_effect=provider))


def mock_industry_transport(monkeypatch, provider):
    from unittest.mock import Mock
    from plugins.operations import industry_batches

    monkeypatch.setattr(industry_batches, 'TextSession', lambda access: Mock(history=None, followups=0, side_effect=provider))


def mock_writer_transport(monkeypatch, provider):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock
    from plugins.operations import comment_generation, topic_agent

    def respond(**kwargs):
        data = json.loads(kwargs['messages'][1]['content'])
        if data.get('writing_stage') != 'writing_outline':
            return provider(**kwargs)
        outline = editorial_outline(data)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(outline)))],
                               usage={'total_tokens': 20})

    monkeypatch.setattr(topic_agent, "PlanningSession", lambda access: Mock(side_effect=provider))
    mock_writing_session(monkeypatch, respond)
    mock_industry_transport(monkeypatch, provider)
    monkeypatch.setattr(comment_generation, 'complete', provider)


def approved_image(store, name="原创文字封面.png"):
    from io import BytesIO
    from PIL import Image

    data = BytesIO()
    Image.new("RGB", (32, 32), "white").save(data, "PNG")
    return store.add_asset(name, data.getvalue(), True)


def approve_due(store, identity):
    """Use the normal human review gate with an elapsed, account-assigned time slot."""
    from datetime import datetime, timedelta, UTC
    from plugins.operations import content_release

    version, _ = store.policy()
    draft = content_release.manuscript(store, identity)
    store.execution_now = datetime.now(UTC) - timedelta(days=2)
    release = content_release.review(store, identity, {
        "version": version, "expected_revision": 0,
        "content_revision": content_release.fingerprint(draft),
    })
    store.execution_now = datetime.now(UTC)
    assert release["reviewer"] == "human"
    assert datetime.fromisoformat(release["publish_at"]) <= store.execution_now
    return release


def record_agent_requests(monkeypatch, respond, *, expected_tools=(), tool_choices=None):
    """Run real Hermes turns with a local simulated transport and capture wire messages."""
    import json
    from plugins.operations import writing_agent
    from openai.types.chat import ChatCompletion

    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"model": {"default": "fixture"}})
    monkeypatch.setattr("hermes_cli.runtime_provider.resolve_runtime_provider", lambda **_: {
        "provider": "custom", "api_mode": "chat_completions", "api_key": "fixture", "base_url": "http://127.0.0.1:1/v1",
    })
    requests = []

    def transport(request):
        names = {tool["function"]["name"] for tool in request.get("tools", [])}
        if callable(expected_tools):
            assert names == expected_tools(request["messages"])
        else:
            assert names == set(expected_tools)
        messages = request["messages"]
        if tool_choices is not None:
            tool_choices.append(request.get("tool_choice"))
        requests.append(json.loads(json.dumps(messages)))
        data = json.loads(messages[-1]["content"])
        result = respond(data)
        message = {"role": "assistant", "content": result if isinstance(result, str) else json.dumps(result)}
        if isinstance(result, tuple) or (isinstance(result, list) and result and isinstance(result[0], tuple)):
            calls = [result] if isinstance(result, tuple) else result
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"call_{len(requests)}_{index}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            } for index, (name, args) in enumerate(calls)]}
        return ChatCompletion(
            id="fixture", model="fixture", created=0, object="chat.completion",
            choices=[{"index": 0, "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                      "message": message}],
            usage={"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        )

    original = writing_agent._create

    def create(*args):
        agent = original(*args)
        agent._disable_streaming = True
        agent._interruptible_api_call = transport
        return agent

    monkeypatch.setattr(writing_agent, "_create", create)
    return requests
