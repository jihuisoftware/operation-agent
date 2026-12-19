"""A claimed board card hands off to the topic ledger and receives embedded-worker receipts."""
from datetime import UTC, datetime
import io
import json
import os

import pytest
from PIL import Image

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from plugins.operations import content_release, login_status, workspace_broker
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def card(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))
    kb.init_db()
    with connect_closing() as db:
        task = kb.create_task(db, title="用内嵌窗口发小红书", assignee="default")
        claim = kb.claim_task(db, task)
        with kb.write_txn(db):
            kb._append_event(db, task, "worker_bound", {"pid": os.getpid(), "claim_lock": claim.claim_lock},
                             run_id=claim.current_run_id)
    workspace = tmp_path / "work"
    workspace.mkdir()
    image = io.BytesIO()
    Image.new("RGB", (10, 10)).save(image, "PNG")
    (workspace / "cover.png").write_bytes(image.getvalue())
    for key, value in {"TASK": task, "DB": kb.kanban_db_path(), "BOARD": "default",
                       "CLAIM_LOCK": claim.claim_lock, "RUN_ID": claim.current_run_id,
                       "WORKSPACE": workspace}.items():
        monkeypatch.setenv("HERMES_KANBAN_" + key, str(value))
    directory = Workspaces()
    store = directory.store()
    store.put("source", {"text": "官方活动日期", "url": "", "title": "活动公告"}, "source")
    return task, directory, store


def handoff(store, **changes):
    from plugins.operations.kanban_publication import handle
    return json.loads(handle({"action": "submit", "business_id": store.scope["business_id"],
                              "topic_id": store.scope["id"], "title": "冬季游戏活动", "text": "活动介绍",
                              "cover": "cover.png", "source_ids": ["source"], **changes}))


def comments(task):
    with connect_closing() as db:
        return [r[0] for r in db.execute("SELECT body FROM task_comments WHERE task_id=? ORDER BY id", (task,))]


@pytest.mark.parametrize("mode, changed_login", [("manual", None), ("manual", "other"), ("manual", "logged_out"),
                                                   ("automatic", None), ("score", None)])
def test_claimed_card_uses_topic_review_and_receives_publication(card, monkeypatch, mode, changed_login):
    from plugins.operations import review_policy, automatic_schedule
    task, directory, store = card
    account = store.scope["account"]
    version, policy = store.policy()
    policy.update(enabled=True, topic="游戏", goal="发布游戏推荐", account_id="owner")
    policy["modules"]["publish"] = True
    store.configure(policy, version)

    def poll():
        return workspace_broker.poll(directory, account, "desktop", True)

    poll()

    def login(identity):
        login_status.observe(store, {"platform": "xiaohongshu", "worker": "desktop",
                                    "state": "logged_out" if identity == "logged_out" else "logged_in", "account_id": identity})
    login("owner")
    review_policy.update(store, {"mode": mode, "threshold": 85, "expected_revision": 0})
    checks = []

    def inspect(store, policy, day, instruction, data, **options):
        if options.get("image_parts"):
            assert options["image_parts"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            checks.append("封面")
        else:
            assert data["content"]["body"] == "活动介绍"
            assert data["sources"][0]["text"] == "官方活动日期"
            checks.append("正文")
        return {"pass": True, "issues": []}

    monkeypatch.setattr("plugins.operations.content.generate", inspect)
    monkeypatch.setattr("plugins.operations.model.generate", inspect)
    result = handoff(store)
    assert handoff(store)["draft_id"] == result["draft_id"]
    content, = store.objects("content")
    assert content["asset_ids"]
    assert not store.objects("content_release")
    approval = {"version": store.policy()[0], "expected_revision": 0,
                "content_revision": content_release.fingerprint(content)}
    if changed_login:
        login(changed_login)
        poll()
        reason = "登录" if changed_login == "logged_out" else "账号不一致"
        assert reason in comments(task)[-1]
        with pytest.raises(ValueError, match=reason):
            content_release.review(store, content["id"], approval)
        assert not store.objects("content_release")
        return
    automatic_schedule.schedule_pending(store, datetime.now(UTC))
    automatic_schedule.schedule_pending(store, datetime.now(UTC))
    if mode == "manual":
        assert not checks
        assert "人工审核" in result["detail"]
        release = content_release.review(store, content["id"], approval)
    else:
        assert checks == ["正文", "封面"]
        assert "等待自动审核" in result["detail"]
        if mode == "score":
            assert not store.objects("content_release")
            assert "评分缺失" in handoff(store)["detail"]
            return
        release, = store.objects("content_release")
        assert release["reviewer"] == "automatic"
    assert release["account_id"] == "owner"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands WHERE kind='publish'").fetchone()
    from plugins.operations import publication_plan, service
    from plugins.operations.store import Store
    monkeypatch.setattr(Store, "execution_now", datetime.fromisoformat(release["publish_at"]), raising=False)
    original = Store.command
    submitted = []

    def embedded_worker(self, identity):
        command = workspace_broker.poll(directory, account, "desktop", False)["command"]
        assert command["id"] == identity and command["kind"] == "publish"
        assert command["payload"]["account_id"] == "owner"
        assert command["payload"]["content"]["id"] == content["id"]
        self.acknowledge(identity, "desktop", {"state": "submitted", "evidence": "模拟平台已接收"})
        receipt = original(self, identity)
        submitted.append(receipt["action_id"])
        return receipt

    monkeypatch.setattr(Store, "command", embedded_worker)
    assert publication_plan.publish_due(store, store.execution_now)
    poll()
    assert "待核对" in comments(task)[-1]
    service.resolve_action(store, submitted[0], "published", "人工核对模拟作品")
    assert not publication_plan.publish_due(store, store.execution_now)
    poll()
    poll()
    assert sum("已发布" in c for c in comments(task)) == 1
    assert handoff(store)["state"] == "published"


@pytest.mark.parametrize("held", [False, True])
def test_replayed_legacy_submission_preserves_operator_hold(card, monkeypatch, held):
    from plugins.operations import automatic_review, review_policy, writing_submission

    _, _, store = card
    review_policy.update(store, {"mode": "automatic", "threshold": 85, "expected_revision": 0})
    original_submit = writing_submission.submit
    with monkeypatch.context() as patch:
        # Populate an old handoff using the ordinary, operator-only submission path.
        patch.setattr(writing_submission, "submit", lambda *args, **kw: original_submit(*args))
        first = handoff(store)
    before, = store.objects("content")
    if held:
        automatic_review.require_manual(store, before["id"], {"content_revision": content_release.fingerprint(before)})
    result = handoff(store)
    assert result["draft_id"] == first["draft_id"]
    assert ("等待人工审核" if held else "等待自动审核") in result["detail"]
    after, = store.objects("content")
    assert after["id"] == before["id"]
    assert content_release.fingerprint(after) == content_release.fingerprint(before)


def test_unclaimed_or_ambiguous_handoff_never_selects_another_account(card, monkeypatch):
    _, directory, store = card
    other = directory.create("其他业务")
    with pytest.raises(ValueError):
        handoff(store, business_id=None, topic_id=None)
    with pytest.raises(ValueError):
        handoff(store, cover="../cover.png")
    draft = handoff(store, source_ids=[])
    assert draft["draft_id"] and not store.objects("content")
    with pytest.raises(ValueError):
        handoff(directory.store(other["business_id"], other["topic_id"]), source_ids=[])
    monkeypatch.setenv("HERMES_KANBAN_RUN_ID", "9999")
    with pytest.raises(ValueError, match="执行权"):
        handoff(store)


@pytest.mark.parametrize("tool", ["operations_kanban_publication", "operations_kanban_collection"])
def test_operations_tools_are_discoverable_in_a_dispatched_workers_toolset(card, tmp_path, tool):
    from hermes_cli.plugins import PluginManager
    from tools.registry import registry
    from toolsets import resolve_toolset

    (tmp_path / "config.yaml").write_text("plugins:\n  enabled: [operations]\n", encoding="utf-8")
    manager = PluginManager()
    manager.discover_and_load()
    entry = registry.get_entry(tool, scope=manager.scope_key)
    assert entry and entry.name in resolve_toolset("kanban")
    topics = json.loads(entry.handler({"action": "topics"}))
    assert [t["id"] for t in topics] == [card[2].scope["id"]]


@pytest.mark.parametrize("action", ["search", "read"])
def test_embedded_collection_card(card, monkeypatch, action):
    from plugins.operations.kanban_collection import handle
    from plugins.operations.store import Store
    task, directory, store = card
    destination = {'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}
    account = store.scope['account']
    version, policy = store.policy()
    policy.update(enabled=True, topic='游戏', goal='收集游戏资料', account_id='owner')
    policy['modules']['research'] = True
    store.configure(policy, version)
    note = 'https://www.xiaohongshu.com/explore/abc123abc123abc123abc123'
    request = {'action': action, 'keyword': '独立游戏', 'url': note + '?xsec_token=example', **destination}
    assert json.loads(handle(request))['state'] == 'blocked'
    assert '离线' in comments(task)[-1]
    workspace_broker.poll(directory, account, 'desktop', True)
    original, operations = Store.command, []

    def login(state, identity):
        login_status.observe(store, {'platform': 'xiaohongshu', 'worker': 'desktop', 'state': state, 'account_id': identity})

    login('logged_in', 'owner')

    def worker(self, command_id):
        command = workspace_broker.poll(directory, account, 'desktop', False)['command']
        assert command['id'] == command_id and command['kind'] == 'account'
        payload = command['payload']
        assert payload['readonly_inventory'] == 'xiaohongshu_collection' and payload['account_id'] == 'owner'
        operations.append(payload['operation'])
        if payload['operation'] == 'search':
            assert payload['keyword'] == '独立游戏'
            data = {'urls': [note + '?xsec_token=example']}
        else:
            assert payload['url'] == note + '?xsec_token=example'
            data = {'url': note, 'title': '推荐', 'text': '测试笔记的正文'}
        self.acknowledge(command_id, 'desktop', {**data, 'account_id': 'owner'})
        return original(self, command_id)

    monkeypatch.setattr(Store, 'command', worker)
    collected = json.loads(handle(request))
    assert collected['state'] == 'completed', collected
    source, = collected['sources']
    saved = next(item for item in store.objects('source') if item['id'] == source['id'])
    assert saved['text'] == '测试笔记的正文' and saved['url'] == note and saved['title'] == '推荐'
    assert saved['origins'][0]['task_id'] == task and '已保存' in comments(task)[-1]
    from plugins.operations import source_library
    assert "web_observations" not in source_library.detail(store, source['id'])
    read = {**destination, 'action': 'read', 'url': note}
    repeated = json.loads(handle(read))
    assert repeated['sources'][0]['existing'] and operations == (['search', 'read'] if action == 'search' else ['read'])
    login('verification', '')
    assert json.loads(handle(read))['state'] == 'blocked' and '验证' in comments(task)[-1]
    login('logged_in', 'other')
    assert json.loads(handle(read))['state'] == 'blocked' and '原账号' in comments(task)[-1]


def collection_card(store, task):
    version, policy = store.policy()
    policy.update(enabled=True, topic='游戏', goal='收集游戏资料', account_id='owner')
    policy['modules']['research'] = True
    store.configure(policy, version)
    login_status.observe(store, {'platform': 'xiaohongshu', 'worker': 'desktop', 'state': 'logged_in', 'account_id': 'owner'})
    return {'business_id': store.scope['business_id'], 'topic_id': store.scope['id'], 'action': 'search',
            'keyword': '独立游戏', 'limit': 2}


def test_search_collects_signed_entry_and_skips_restricted_note(card, monkeypatch):
    from plugins.operations.kanban_collection import handle
    from plugins.operations.store import Store
    task, directory, store = card
    workspace_broker.poll(directory, store.scope['account'], 'desktop', True)
    request = collection_card(store, task)
    restricted = 'https://www.xiaohongshu.com/search_result/def123def123def123def123?xsec_token=old'
    signed = 'https://www.xiaohongshu.com/search_result/abc123abc123abc123abc123?xsec_token=tok'
    payloads = []
    original = Store.command

    def worker(self, command_id):
        command = workspace_broker.poll(directory, store.scope['account'], 'desktop', False)['command']
        payload = command['payload']
        payloads.append(payload)
        if payload['operation'] == 'search':
            data = {'urls': [restricted, signed]}
        elif '/search_result/def123' in payload['url']:
            data = {'state': 'unavailable', 'reason': '这篇小红书笔记平台侧不可访问（300031）'}
        else:
            data = {'url': signed.split('?')[0], 'title': '可用笔记', 'text': '测试笔记的正文'}
        self.acknowledge(command_id, 'desktop', {**data, 'account_id': 'owner'})
        return original(self, command_id)

    monkeypatch.setattr(Store, 'command', worker)
    result = json.loads(handle(request))
    assert result['state'] == 'completed', result
    assert [source['title'] for source in result['sources']] == ['可用笔记']
    assert result['skipped'][0]['url'].endswith('/explore/def123def123def123def123')
    assert '300031' in result['skipped'][0]['reason']
    reads = [payload for payload in payloads if payload['operation'] == 'read']
    assert reads[0]['url'] == restricted and reads[0]['fallback_url'] == \
        'https://www.xiaohongshu.com/search_result?keyword=%E7%8B%AC%E7%AB%8B%E6%B8%B8%E6%88%8F'
    assert reads[1]['url'] == signed
    comment = comments(task)[-1]
    assert '跳过：这篇小红书笔记平台侧不可访问（300031）' in comment and '已保存：可用笔记' in comment

    from plugins.kanban.dashboard.plugin_api import collected_note
    with connect_closing() as db:
        comment_id = db.execute("SELECT max(id) FROM task_comments WHERE task_id=?", (task,)).fetchone()[0]
    url = result['sources'][0]['url']
    destination = {'account': store.scope['account'], 'url': signed}
    assert collected_note(task, comment_id, url, 'default') == destination
    # Pre-link receipts had only the canonical URL and the recorded browser read.
    with connect_closing() as db:
        db.execute("DELETE FROM task_events WHERE task_id=? AND kind='collection_receipt'", (task,))
        db.commit()
    assert collected_note(task, comment_id, url, 'default') == destination


def test_search_outage_is_reported_apart_from_a_restricted_note(card, monkeypatch):
    from plugins.operations.kanban_collection import handle
    from plugins.operations.store import Store
    task, directory, store = card
    workspace_broker.poll(directory, store.scope['account'], 'desktop', True)
    request = collection_card(store, task)
    payloads = []
    original = Store.command

    def worker(self, command_id):
        command = workspace_broker.poll(directory, store.scope['account'], 'desktop', False)['command']
        payloads.append(command['payload'])
        self.acknowledge(command_id, 'desktop', {'error': '小红书搜索结果页无法访问', 'error_code': 'SEARCH_UNAVAILABLE'})
        return original(self, command_id)

    monkeypatch.setattr(Store, 'command', worker)
    result = json.loads(handle(request))
    assert result['state'] == 'blocked'
    assert result['detail'] == '小红书搜索整体不可用：小红书搜索结果页无法访问'
    assert [payload['operation'] for payload in payloads] == ['search']
    assert '小红书搜索整体不可用' in comments(task)[-1]


def test_read_of_a_restricted_note_reports_300031_without_saving(card, monkeypatch):
    from plugins.operations.kanban_collection import handle
    from plugins.operations.store import Store
    task, directory, store = card
    workspace_broker.poll(directory, store.scope['account'], 'desktop', True)
    version, policy = store.policy()
    policy.update(enabled=True, topic='游戏', goal='收集游戏资料', account_id='owner')
    policy['modules']['research'] = True
    store.configure(policy, version)
    login_status.observe(store, {'platform': 'xiaohongshu', 'worker': 'desktop', 'state': 'logged_in', 'account_id': 'owner'})
    original = Store.command

    def worker(self, command_id):
        workspace_broker.poll(directory, store.scope['account'], 'desktop', False)
        self.acknowledge(command_id, 'desktop', {'state': 'unavailable', 'reason': '这篇小红书笔记平台侧不可访问（300031）',
                                                 'account_id': 'owner'})
        return original(self, command_id)

    monkeypatch.setattr(Store, 'command', worker)
    result = json.loads(handle({'action': 'read', 'url': 'https://www.xiaohongshu.com/explore/abc123abc123abc123abc123',
                                'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}))
    assert result['state'] == 'blocked' and '300031' in result['detail']
    assert not result['sources'] and not [item for item in store.objects('source') if 'abc123abc123abc123abc123' in str(item.get('url'))]
    assert '跳过：这篇小红书笔记平台侧不可访问（300031）' in comments(task)[-1]


def test_two_web_windows_share_one_note_without_turning_searches_into_body_reads(card, monkeypatch):
    from plugins.operations import collection_ledger, source_library
    from plugins.operations.kanban_collection import handle
    from plugins.operations.policy import local_day
    from plugins.operations.recycle import change
    from plugins.operations.store import Store
    from tests.plugins.test_operations_recycle_materials import remove

    task, directory, store = card
    account = store.scope["account"]
    workspace_broker.poll(directory, account, "desktop", True)
    request = collection_card(store, task)
    note_id = "a" * 24
    canonical = "https://www.xiaohongshu.com/explore/" + note_id
    signed = canonical.replace("/explore/", "/search_result/") + "?xsec_token=private"
    original = Store.command
    calls = []

    def run(self, key):
        worker = "window-A" if not calls else "window-B"
        command = workspace_broker.poll(directory, account, worker, False, read_protocol=2)["command"]
        assert command["id"] == key
        calls.append(command["payload"]["operation"])
        result = {"account_id": "owner", "ready": True}
        if calls[-1] == "search":
            result.update(urls=[signed, canonical], observation={
                "platform": "xiaohongshu", "intent": "content.search", "ids": [note_id]})
        else:
            result.update(url=canonical, title="标题", text="只读正文")
        for _ in range(2):
            self.acknowledge(key, worker, result, read_attempt=command["read_attempt"])
        return original(self, key)

    monkeypatch.setattr(Store, "command", run)
    first, second = [json.loads(handle(request)) for _ in range(2)]
    assert first["state"] == second["state"] == "completed"
    source, = first["sources"]
    reused, = second["sources"]
    assert reused["existing"] and source["id"] == reused["id"]
    assert calls == ["search", "read", "search"]
    assert len([s for s in store.objects("source") if s["url"] == canonical]) == 1
    assert collection_ledger.budget(store, local_day(store.policy()[1])) == 1

    saved = source_library.detail(Workspaces().store(), source["id"])
    history = saved["web_observations"]
    assert (history["windows"], history["searches"], history["reads"]) == (2, 2, 1)
    assert [(e["operation"], e["window"]) for e in history["recent"]] == [
        ("search", 2), ("read", 2), ("search", 1)]
    assert all(datetime.fromisoformat(e["received_at"]).tzinfo for e in history["recent"])
    for private in ("xsec_token", "window-A", "window-B", "endpoint_id", "account_id", "command_id", "_collection"):
        assert private not in json.dumps([saved, first, second])
    assert "web_observations" not in source_library.detail(store, "source")

    recycled = remove(store, "source", [source["id"]])
    with pytest.raises(ValueError):
        source_library.detail(store, source["id"])
    change(directory, {"action": "restore", "id": recycled})
    assert source_library.detail(store, source["id"])["web_observations"] == history
    recycled = remove(store, "source", [source["id"]])
    change(directory, {"action": "purge", "confirmed": True, "id": recycled})
    from plugins.operations.execution.observations import summary
    with store.connection() as db:
        assert summary(db, source["id"]) is None
    again, = json.loads(handle(request))["sources"]
    assert again["id"] != source["id"]
    next_history = source_library.detail(store, again["id"])["web_observations"]
    assert (next_history["windows"], next_history["searches"], next_history["reads"]) == (1, 1, 1)


def test_same_body_different_native_ids_retain_independent_scoped_histories(card, monkeypatch):
    from plugins.operations import source_library
    from plugins.operations.kanban_collection import handle
    from plugins.operations.store import Store

    task, directory, store = card
    account = store.scope["account"]
    workspace_broker.poll(directory, account, "desktop", True)
    request = collection_card(store, task)
    original = Store.command
    ids = ["a" * 24, "b" * 24]
    root = "https://www.xiaohongshu.com/explore/"

    def run(self, key):
        command = workspace_broker.poll(directory, account, "desktop", False, read_protocol=2)["command"]
        result = {"account_id": "owner", "ready": True}
        if command["payload"]["operation"] == "search":
            result.update(urls=[root + note for note in ids], observation={
                "platform": "xiaohongshu", "intent": "content.search", "ids": list(ids)})
        else:
            result.update(url=command["payload"]["url"], title="标题相同", text="正文也相同")
        self.acknowledge(key, "desktop", result, read_attempt=command["read_attempt"])
        return original(self, key)

    monkeypatch.setattr(Store, "command", run)
    first, second = json.loads(handle(request))["sources"]
    assert first["id"] != second["id"]
    ids.pop()
    for _ in range(5):
        reused, = json.loads(handle(request))["sources"]
        assert reused["id"] == first["id"] and reused["existing"]
    detail = source_library.detail(store, first["id"])
    history = detail["web_observations"]
    assert history["searches"] == 6 and history["reads"] == 1
    assert len(history["recent"]) == 5
    assert all(entry["operation"] == "search" for entry in history["recent"])
    assert second["url"] not in json.dumps(detail)
    sibling = source_library.detail(store, second["id"])["web_observations"]
    assert sibling["searches"] == sibling["reads"] == 1

    other = directory.create("同业务新主题", business=store.scope["business_id"])
    scoped = directory.store(other["business_id"], other["topic_id"])
    scoped.put("source", {"url": first["url"], "text": "其他主题的资料", "web_observations": history}, first["id"])
    assert "web_observations" not in source_library.detail(scoped, first["id"])
