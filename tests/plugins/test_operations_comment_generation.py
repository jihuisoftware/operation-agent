from copy import deepcopy

import pytest

from plugins.operations import comment_generation, workflow
from plugins.operations.policy import DEFAULT
from plugins.operations.store import Store
from plugins.operations.writing_agent import complete


def test_generation_uses_the_authorized_interaction_policy_and_candidate(monkeypatch):
    observed = {}
    authorized_policy = {"allowed": {"comment": True}}

    def authorize(store, policy, kind):
        observed["authorization"] = (store, policy, kind)
        return authorized_policy

    def generate(store, policy, day, instruction, data, *, completion):
        assert completion.func is complete
        assert completion.keywords["access"].role == "comment"
        observed["generation"] = (store, policy, day, instruction, data)
        return {"actions": []}

    monkeypatch.setattr(
        "plugins.operations.debug_authorization.model_policy",
        authorize,
    )
    monkeypatch.setattr(workflow, "generate", generate)
    store = object()
    policy = {"topic": "生活经验"}
    candidate = {"id": "note-1", "text": "一条原创样本。"}

    result = comment_generation.generate_proposals(
        store, policy, "2026-11-09", "comment", [candidate]
    )

    assert result == {"actions": []}
    assert observed["authorization"] == (store, policy, "comment")
    _, sent_policy, sent_day, _, data = observed["generation"]
    assert sent_policy is policy
    assert sent_day == "2026-11-09"
    assert data == {
        "kind": "comment",
        "policy": authorized_policy,
        "candidates": [candidate],
    }


@pytest.mark.parametrize("invalid_id", ["one", "note:other", ["note:one"]])
def test_unmatched_proposal_never_reserves_or_submits_a_comment(tmp_path, monkeypatch, invalid_id):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="散步", goal="交流路线", account_id="me")
    policy["allowed"]["comment"] = True
    policy["modules"]["comments"] = True
    store.configure(policy, 0)

    def read_only(store, kind, payload):
        assert kind == "inbox"
        if payload.get("read_comment"):
            return {"target": "note:one", "account_id": "me", "ready": True, "body": "沿江散步"}
        return {"items": [{"id": "note:one", "text": "沿江散步"}]}

    monkeypatch.setattr(workflow, "browser", read_only)
    monkeypatch.setattr(workflow, "generate", lambda *args, **kwargs: {
        "actions": [{"id": invalid_id, "text": "想看看傍晚的江面"}],
    })
    result = workflow.interact(store, policy, "2026-12-22", 1)
    assert result[0]["state"] == "skipped" and "候选编号" in result[0]["reason"]
    assert not store.snapshot()["actions"]
    assert store.objects("inbox")[0]["state"] == "needs_review"


@pytest.mark.parametrize(("code", "expected"), [
    ("PAGE_NOT_READY", "completed"),
    ("COMMENT_CONTEXT_CHANGED", "completed"),
    ("COMMENT_EDITOR_NOT_OPEN", "completed"),
    ("COMMENT_DRAFT_PRESENT", "completed"),
    ("COMMENT_LAYOUT_CHANGED", "completed"),
    ("AUTH_REQUIRED", "paused"),
    ("VERIFICATION_REQUIRED", "paused"),
])
def test_debug_skips_a_bad_note_but_stops_for_account_checks(tmp_path, monkeypatch, code, expected):
    from devtools.operations_debug import invoke
    from tests.plugins.test_operations import enable

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    version, policy = enable(store, limits={**DEFAULT["limits"], "comment": 2})
    store.start_preflight_done = True
    monkeypatch.setattr(store, "online", lambda: True)
    items = [{"id": "note:one", "text": "沿江步道"}, {"id": "note:two", "text": "滨江夜景"}]
    monkeypatch.setattr(workflow, "generate", lambda *args, **kwargs: {
        "actions": [{"id": args[4]["candidates"][0]["id"], "text": "想去散步"}],
    })
    original = store.command
    attempts = []

    def consume(identity):
        command = store.claim("desktop")
        assert command["id"] == identity
        if command["payload"].get("read_comment"):
            result = {"target": command["payload"]["target"], "account_id": "me", "ready": True, "body": "沿江散步"}
        elif command["kind"] == "inbox":
            result = {"items": items}
        else:
            attempts.append(command["payload"]["target"])
            result = ({"state": "blocked", "submitted": False, "dispatch_state": "read_only",
                       "error_code": code, "error": "模拟网页检查失败"} if len(attempts) == 1 else
                      {"state": "confirmed", "evidence": "模拟评论回执"})
        store.acknowledge(identity, "desktop", result)
        return original(identity)

    monkeypatch.setattr(store, "command", consume)
    result = invoke(store, "comment", policy, "2026-12-22", version)
    assert result["state"] == expected, result["detail"]
    if expected == "completed":
        assert attempts == ["note:one", "note:two"]
        assert "已确认 1 条" in result["detail"] and "跳过 1 条" in result["detail"]
        if code == "COMMENT_CONTEXT_CHANGED":
            assert "目标笔记内容或评论状态已变化" in result["detail"]
    else:
        assert attempts == ["note:one"]


def test_note_decision_uses_actual_pictures_and_comments_then_submits_only_the_selected_note(tmp_path, monkeypatch):
    import json
    from io import BytesIO
    from types import SimpleNamespace

    from PIL import Image
    from agent import auxiliary_client
    from plugins.operations import publication_images
    from tests.plugins.test_operations import enable

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    version, policy = enable(store, limits={**DEFAULT["limits"], "comment": 1})
    cards = [{"id": f"note:{n}", "text": "搜索摘要"} for n in range(4)]
    events = []
    image = BytesIO()
    Image.new("RGB", (24, 32), "green").save(image, "PNG")
    monkeypatch.setattr(publication_images, "download", lambda *args, **kwargs: image.getvalue())

    def respond(**request):
        assert request["task"] == "vision"
        message, picture = request["messages"][1]["content"]
        assert picture["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert "private" not in str(request)
        candidate, = json.loads(message["text"])["candidates"]
        assert candidate["body"] == "海边步道日落时关门"
        assert candidate["comments"] == ["想去看日落"]
        target = candidate["id"]
        events.append(("model", target))
        output = ({"actions": [], "skip_reason": "已有评论表达了相同想法"} if target == "note:0" else
                  {"actions": [{"id": target, "text": "夏天也按日落时间关门吗？"}]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(output)))],
                               usage=SimpleNamespace(model_dump=lambda: {"total_tokens": 20}))

    def browser(owner, operation, payload, action_id=None):
        if operation == "interact":
            events.append(("submit", payload["target"]))
            assert action_id and payload["comment_context"]["body"] == "海边步道日落时关门"
            return {"state": "confirmed", "evidence": "模拟回执"}
        if not payload.get("read_comment"):
            return {"items": cards}
        target = payload["target"]
        events.append(("read", target))
        return {"ready": True, "target": target, "account_id": "me", "body": "海边步道日落时关门",
                "images": ["https://img.xhscdn.com/photo?token=private"], "comments": ["想去看日落"],
                "already_commented": target == "note:1"}

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(auxiliary_client, "call_llm", respond)
    results = workflow.interact(store, policy, "2026-12-22", version)
    assert events == [("read", "note:0"), ("model", "note:0"), ("read", "note:1"),
                      ("read", "note:2"), ("model", "note:2"), ("submit", "note:2")]
    assert "已有评论表达了相同想法" in results[0]["reason"]
    assert "当前账号" in results[1]["reason"] and "上限" in results[3]["reason"]
    with store.connection() as db:
        skipped = [json.loads(row[0])["target"] for row in db.execute(
            "SELECT data FROM events WHERE kind='comment_skipped' ORDER BY id")]
    assert skipped == ["note:0", "note:1", "note:3"]


def test_incomplete_or_mismatched_details_cannot_trigger_a_comment(tmp_path, monkeypatch):
    from tests.plugins.test_operations import enable

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    version, policy = enable(store, limits={**DEFAULT["limits"], "comment": 1})
    details = {
        "note:one": {"target": "note:other", "body": "另一篇笔记"},
        "note:two": {"account_id": "other", "body": "账号不匹配"},
        "note:three": {"title": "只有标题", "images": ["https://example.org/photo"]},
    }

    def read_only(owner, kind, payload):
        assert kind == "inbox"
        if not payload.get("read_comment"):
            return {"items": [{"id": key, "text": "搜索摘要"} for key in details]}
        target = payload["target"]
        return {"ready": True, "target": target, "account_id": "me", **details[target]}

    monkeypatch.setattr(workflow, "browser", read_only)
    monkeypatch.setattr(workflow, "generate", lambda *args, **kwargs: pytest.fail("不能根据摘要生成评论"))
    results = workflow.interact(store, policy, "2026-12-22", version)
    assert len(results) == 3 and all(row["state"] == "skipped" for row in results)
    assert "正文或图片" in results[-1]["reason"]
    assert not store.snapshot()["actions"]
