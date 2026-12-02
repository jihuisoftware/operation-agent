"""Operations commands bind to the actual chat, require host consent and fence old records."""

import json

import pytest

from plugins.operations import (
    assistant_flow,
    assistant_scope,
    assistant_tools,
    workspaces,
)
from state.store import SessionDB


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = workspaces.Workspaces()
    first = directory.create("门店")
    second = directory.create("另一个业务")
    with SessionDB() as history:
        history.create_session("owner", source="gui")
        history.create_session("narrow", source="gui")
    assistant_scope.bind(directory, "owner", [first["business_id"]], "business")
    with directory.connection() as db:
        db.execute(
            "INSERT INTO topic_chats VALUES ('narrow',?,'submission','旧背景')",
            (first["topic_id"],),
        )
    return directory, first, second


def test_real_plugin_handler_and_versioned_metadata(manager, monkeypatch):
    from plugins import operations
    from tools.approval_context import (
        set_current_observability_context,
        reset_current_observability_context,
    )

    directory, first, other = manager
    tools = {}

    class Ctx:
        def register_system_prompt_section(self, *args):
            pass

        def register_cli_command(self, **kwargs):
            pass

        def register_tool(self, **kwargs):
            tools[kwargs["name"]] = kwargs["handler"]

    operations.register(Ctx())
    host = set_current_observability_context(
        session_id="narrow", tool_call_id="call", turn_id="turn"
    )
    try:
        handler = tools["operations_configure"]
        args = {
            "action": "update_settings",
            "parameters": {"patch": {"audience": "职场人"}},
        }
        first_result = json.loads(handler(args, session_id="narrow"))
        assert first_result["results"][0]["state"] == "completed", first_result
        assert (
            json.loads(handler(args, session_id="narrow"))["results"][0]["result"][
                "version"
            ]
            == 1
        )
        with pytest.raises(ValueError):
            handler({**args, "topic_ids": [other["topic_id"]]}, session_id="narrow")
        with pytest.raises(ValueError):
            handler(
                {**args, "parameters": {"patch": {"enabled": True}}},
                session_id="narrow",
            )
        store = directory.store(first["business_id"], first["topic_id"])
        assert store.policy()[1]["audience"] == "职场人"
        assert {row["version"] for row in store.objects("policy")} == {0, 1}
    finally:
        reset_current_observability_context(host)


def test_create_retry_bulk_refusal_and_history(manager, monkeypatch):
    directory, first, _ = manager
    topic = first["topic_id"]
    call = lambda tool, args, id: assistant_tools.run(tool, args, "owner", id)
    create = {
        "action": "create_topic",
        "topic_ids": [topic],
        "parameters": {"name": "新品"},
    }
    result = call("configure", create, "first")["results"][0]["result"]
    assert not result["enabled"]
    assert call("configure", create, "first")["results"][0]["result"] == result
    ids = [topic, result["topic_id"]]
    change = {
        "action": "update_settings",
        "topic_ids": ids,
        "parameters": {"patch": {"goal": "共同目标"}},
    }
    monkeypatch.setattr(
        assistant_tools, "consent", lambda *a: (_ for _ in ()).throw(ValueError("取消"))
    )
    with pytest.raises(ValueError):
        call("configure", change, "batch")
    monkeypatch.setattr(assistant_tools, "consent", lambda *a: None)
    assert all(
        r["state"] == "completed"
        for r in call("configure", change, "new-batch")["results"]
    )
    store = directory.store(first["business_id"], topic)
    with store.connection() as db:
        db.execute(
            "INSERT INTO objects VALUES ('old','report','{}','2020-01-01T10:00:00+00:00')"
        )
    refused = call(
        "revise",
        {
            "action": "report",
            "topic_ids": [topic],
            "parameters": {"report_id": "old", "text": "改", "reason": "测试"},
        },
        "old",
    )["results"][0]
    assert refused["state"] == "refused"


def test_flow_version_is_pinned_and_dependencies_enforced(manager):
    directory, first, _ = manager
    store = directory.store(first["business_id"], first["topic_id"])
    steps = [
        {"id": "research"},
        {
            "id": "custom_compare",
            "type": "analysis",
            "inputs": ["source"],
            "after": ["research"],
            "instruction": "比较公开证据",
            "tokens": 2048,
        },
    ]
    with store.connection() as db:
        assistant_flow.save(db, steps, 0)
    assistant_flow.pin(store, "2026-12-02", "day:2026-12-02")
    assert [n["id"] for n in assistant_flow.eligible(store, "2026-12-02")] == [
        "research"
    ]
    with store.connection() as db:
        assistant_flow.save(db, None, 1)
    assistant_flow.pin(store, "2026-12-02", "day:2026-12-02")
    assert store.workflow_version == 1
    with pytest.raises(ValueError):
        assistant_flow.validate([{"id": "research", "after": ["research"]}])


def test_alias_and_queue_survive_metadata_edit(manager):
    from plugins.operations import collection_ledger

    directory, scope, _ = manager
    store = directory.store(scope["business_id"], scope["topic_id"])
    store.put("source", {"scope_topic": "门店", "text": "证据"}, "source")
    with store.connection() as db:
        db.execute(
            "INSERT INTO collection_read_claims VALUES ('门店','url','token',1000)"
        )
        db.execute(
            "INSERT INTO commands VALUES ('q',NULL,'account','{}','queued',NULL,1000,'{}')"
        )
    result = assistant_tools.run(
        "configure",
        {
            "action": "rename_topic",
            "parameters": {"name": "品牌"},
            "topic_ids": [scope["topic_id"]],
        },
        "owner",
        "rename",
    )
    assert result["results"][0]["state"] == "completed"
    assert store.objects("source")[0]["scope_topic"] == "品牌"
    with store.connection() as db:
        assert (
            json.loads(
                db.execute("SELECT data FROM objects WHERE id='source'").fetchone()[0]
            )["scope_topic"]
            == "门店"
        )
        assert collection_ledger.release_read(db, "品牌", "url", "token")
        assert (
            db.execute("SELECT state FROM commands WHERE id='q'").fetchone()[0]
            == "queued"
        )


def test_generic_session_cannot_self_confirm_and_plan_changes_stale(
    manager, monkeypatch
):
    directory, scope, _ = manager
    args = {
        "action": "strategy",
        "parameters": {"patch": {"priority": 4}},
        "topic_ids": [scope["topic_id"]],
    }

    def change_during_confirmation(title, request):
        store = directory.store(scope["business_id"], scope["topic_id"])
        v, policy = store.policy()
        store.configure({**policy, "style": "新的"}, v)

    monkeypatch.setattr(assistant_tools, "consent", change_during_confirmation)
    result = assistant_tools.run("configure", args, "owner", "stale")
    assert result["results"][0]["state"] == "refused"
    assert (
        directory.store(scope["business_id"], scope["topic_id"]).policy()[1]["priority"]
        != 4
    )


def test_workflow_custom_node_runs_only_with_real_predecessor(manager, monkeypatch):
    from datetime import datetime, UTC
    from plugins.operations import runtime, model

    directory, scope, _ = manager
    store = directory.store(scope["business_id"], scope["topic_id"])
    version, policy = store.policy()
    policy.update(enabled=True, goal="核对资料", work_start="00:01", work_end="23:59")
    policy["modules"] = {k: k == "research" for k in policy["modules"]}
    store.configure(policy, version)
    nodes = [
        {"id": "research"},
        {
            "id": "custom_compare",
            "type": "analysis",
            "inputs": ["source"],
            "after": ["research"],
            "instruction": "比较来源",
            "output": "text",
            "tokens": 2048,
        },
    ]
    with store.connection() as db:
        assistant_flow.save(db, nodes, 0)
    monkeypatch.setattr(runtime.workflow, "research", lambda *a: "资料已检查")
    captured = []

    def generate(store, policy, day, instruction, data, **opts):
        captured.append((data, opts))
        return {"text": "比较结果"}

    monkeypatch.setattr(model, "generate", generate)
    now = datetime(2026, 12, 2, 3, tzinfo=UTC)
    runtime.tick(store, now, scheduled=True)
    runtime.tick(store, now, scheduled=True)
    (row,) = store.objects("workflow_output")
    assert row["output"] == "比较结果" and row["version"] == 1
    assert 0 < captured[0][1]["output_limit"] < 2048


def test_report_and_draft_are_separate_artifacts(manager):
    from plugins.operations import report_reader, writing_drafts

    directory, scope, _ = manager
    store = directory.store(scope["business_id"], scope["topic_id"])
    report_id = store.put("report", {"day": "2026-12-02", "markdown": "原日报"})
    call = lambda action, data, id: assistant_tools.run(
        "revise",
        {"action": action, "topic_ids": [scope["topic_id"]], "parameters": data},
        "owner",
        id,
    )
    revised = call(
        "report",
        {"report_id": report_id, "reason": "补充依据", "text": "修订说明"},
        "report",
    )
    assert revised["results"][0]["state"] == "completed", revised
    report = report_reader.reader(store, record=report_id)["report"]
    assert report["revisions"][0]["markdown"] == "修订说明"
    assert store.objects("report")[0]["markdown"] == "原日报"
    content = store.put(
        "content",
        {
            "title": "原稿",
            "body": "正文",
            "source_ids": [],
            "asset_ids": [],
            "state": "needs_review",
        },
    )
    result = call("draft", {"content_id": content, "text": "新正文"}, "draft")[
        "results"
    ][0]
    assert result["state"] == "completed", result
    assert (
        writing_drafts.detail(store, result["result"]["draft_id"])["origin"][
            "content_id"
        ]
        == content
    )
    assert store.objects("content")[0]["body"] == "正文"


def test_declined_turn_cannot_retry_with_another_call(manager, monkeypatch):
    directory, first, _ = manager
    refused = []

    def deny(*args):
        refused.append(args)
        raise ValueError("没有用户确认")

    monkeypatch.setattr(assistant_tools, "consent", deny)
    args = {
        "action": "strategy",
        "topic_ids": [first["topic_id"]],
        "parameters": {"patch": {"priority": 2}},
    }
    with pytest.raises(ValueError):
        assistant_tools.run("configure", args, "owner", "call-a", "turn")
    with pytest.raises(ValueError, match="本轮确认未通过"):
        assistant_tools.run("configure", args, "owner", "call-b", "turn")
    assert len(refused) == 1
    assert (
        directory.store(first["business_id"], first["topic_id"]).policy()[1]["priority"]
        == 1
    )


def test_host_confirmation_fences_exact_account_content_and_slot(tmp_path, monkeypatch):
    from datetime import UTC, datetime
    from io import BytesIO
    from PIL import Image
    from plugins.operations import content_release

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = workspaces.Workspaces()
    scope = directory.create("确认范围")
    store = directory.store(scope["business_id"], scope["topic_id"])
    v, p = store.policy()
    p.update(enabled=True, goal="图文测试", account_id="acceptance")
    p["modules"]["publish"] = True
    store.configure(p, v)
    pic = BytesIO()
    Image.new("RGB", (6, 6)).save(pic, "PNG")
    image = store.add_asset("test.png", pic.getvalue(), True)
    store.put("source", {"title": "来源", "text": "可核对"}, "source")
    post = store.put(
        "content",
        {
            "title": "确认稿件",
            "body": "可核对",
            "asset_ids": [image],
            "source_ids": ["source"],
        },
    )
    with SessionDB() as history:
        history.create_session("posting", source="gui")
    assistant_scope.bind(directory, "posting", [scope["business_id"]], "business")
    cards = []
    monkeypatch.setattr(assistant_tools, "consent", lambda title, c: cards.append(c))
    args = {
        "action": "schedule",
        "topic_ids": [scope["topic_id"]],
        "parameters": {"content_id": post},
    }
    result = assistant_tools.run("control", args, "posting", "approve-test")["results"][
        0
    ]
    assert result["state"] == "accepted", result
    frozen = cards[0][0]["publication"]
    assert (
        frozen["account"] == "acceptance"
        and frozen["images"] == [image]
        and frozen["text"] == "可核对"
    )
    with store.connection() as db:
        release = content_release.load(db, post)
        assert release["publish_at"] == frozen["publish_at"]
        assert datetime.fromisoformat(release["publish_at"]) > datetime.now(UTC)
        assert not db.execute("SELECT 1 FROM actions WHERE kind='publish'").fetchone()
    again = assistant_tools.run("control", args, "posting", "approve-test")["results"][
        0
    ]
    assert again["state"] == "accepted" and len(cards) == 1
    lookup = assistant_tools.run(
        "inspect", {"action": "content", "id": post}, "posting", "read-release"
    )
    record = lookup[0]["records"][0]
    assert (
        record["release"]["publish_at"] == frozen["publish_at"]
        and record["publication_action"] is None
    )
    from plugins.operations import automatic_schedule

    monkeypatch.setattr(automatic_schedule, "capacity", lambda *args, **kwargs: 0)
    assert automatic_schedule.defer_for_capacity(
        store, release, p, datetime.fromisoformat(frozen["publish_at"])
    )
    with store.connection() as db:
        deferred = content_release.load(db, post)
        assert (
            deferred["state"] == "needs_attention"
            and deferred["publish_at"] == frozen["publish_at"]
        )


def test_workflow_rejects_permission_escalation_and_runs_in_new_batches_only(manager):
    d, s, _ = manager
    store = d.store(s["business_id"], s["topic_id"])
    with pytest.raises(ValueError):
        assistant_flow.validate([{"id": "content"}, {"id": "publish", "after": []}])
    with pytest.raises(ValueError):
        assistant_flow.validate(
            [
                {
                    "id": "custom_gate",
                    "type": "audit",
                    "on_failure": "continue",
                    "inputs": ["source"],
                    "instruction": "核查",
                    "tokens": 1024,
                }
            ]
        )
    flow = [
        {
            "id": "custom_gate",
            "type": "analysis",
            "when": "has_inputs",
            "on_failure": "continue",
            "inputs": ["source"],
            "instruction": "核查",
            "tokens": 1024,
        },
        {"id": "topics", "after": ["custom_gate"]},
    ]
    assistant_flow.pin(store, "2026-12-03", "day:2026-12-03")
    with store.connection() as db:
        assistant_flow.save(db, flow, 0)
    assistant_flow.pin(store, "2026-12-03", "day:2026-12-03")
    assert store.workflow_nodes is None
    assistant_flow.pin(store, "2026-12-04", "day:2026-12-04")
    assert store.workflow_nodes[0]["when"] == "has_inputs"


def test_batch_conflict_keeps_successful_sibling_and_rejects_later_version(
    manager, monkeypatch
):
    d, s, _ = manager
    second = d.create("新品", business=s["business_id"])

    def approve(title, targets):
        t = d.store(second["business_id"], second["topic_id"])
        v, p = t.policy()
        t.configure({**p, "style": "已由另一个窗口编辑"}, v)

    monkeypatch.setattr(assistant_tools, "consent", approve)
    args = {
        "action": "update_settings",
        "parameters": {"patch": {"goal": "活动"}},
        "topic_ids": [s["topic_id"], second["topic_id"]],
    }
    rows = assistant_tools.run("configure", args, "owner", "request")["results"]
    assert [r["state"] for r in rows] == ["completed", "refused"]
    assert d.store(s["business_id"], s["topic_id"]).policy()[1]["goal"] == "活动"
    assert (
        d.store(second["business_id"], second["topic_id"]).policy()[1]["goal"] != "活动"
    )


def test_assistant_generation_stores_operator_release_requirement(manager, monkeypatch):
    from plugins.operations import content_runs

    directory, topic, _ = manager

    def produce(store, body):
        identity = store.put("content", {"title": "候选稿", "body": "待用户确认"})
        return {"content_id": identity}

    monkeypatch.setattr(content_runs, "generate", produce)
    outcome = assistant_tools.run(
        "revise",
        {"action": "generate", "topic_ids": [topic["topic_id"]]},
        "owner",
        "draft",
    )
    assert outcome["results"][0]["state"] == "completed"
    store = directory.store(topic["business_id"], topic["topic_id"])
    assert store.objects("content")[0]["require_operator_release"] is True


def test_lost_receipt_never_repeats_an_operation(manager):
    from datetime import UTC, datetime, timedelta

    directory, topic, _ = manager
    key = assistant_scope.fingerprint(["owner", "interrupted", topic["topic_id"]])
    sig = assistant_scope.fingerprint(["control", "pause", {}])
    with directory.connection() as db:
        assistant_scope.record(
            db,
            "assistant_receipts",
            key,
            "owner",
            topic["topic_id"],
            sig,
            "executing",
            {"action": "pause"},
        )
        db.execute(
            "UPDATE assistant_receipts SET created=? WHERE id=?",
            ((datetime.now(UTC) - timedelta(hours=1)).isoformat(), key),
        )
    outcome = assistant_tools.run(
        "control",
        {"action": "pause", "topic_ids": [topic["topic_id"]]},
        "owner",
        "interrupted",
    )
    assert outcome["results"][0]["state"] == "needs_review"
    assert not directory.store(topic["business_id"], topic["topic_id"]).policy()[1][
        "paused"
    ]
