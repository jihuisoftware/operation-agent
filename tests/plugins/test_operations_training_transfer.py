"""Writing guidance travels without exercise bodies and always requires a fresh choice."""
from zipfile import ZipFile

import pytest

from plugins.operations import login_status, portable, recycle, worker_heartbeat
from plugins.operations.training import book, memory
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.test_operations_portable_assets import rewrite, workspace
from tests.plugins.test_operations_training_evidence import MANUAL, SCENE, SITE, act, reviewed, trial

LINKED = "只保留必要的动作"


@pytest.fixture
def original(tmp_path, monkeypatch):
    store = workspace(tmp_path / "original", monkeypatch).store()
    act(store, "rule", decision="add", scene=SCENE, text=MANUAL)
    return store


def transfer(original, tmp_path, monkeypatch, name):
    business, topic = original.scope["business_id"], original.scope["id"]
    path = tmp_path / (name + ".zip")
    portable.export_business(original.workspace, business, path)
    target = workspace(tmp_path / name, monkeypatch)
    result = portable.restore(target, path)
    assert result["paused"] and not result["pending"]
    return target.store(business, topic)


def activate(store):
    scope = store.scope
    store.workspace.update_state("businesses", scope["business_id"], "resume")
    return store.workspace.store(scope["business_id"], scope["id"])


def test_export_uses_current_eligibility_without_copying_stale_rules_or_exercise_text(original, tmp_path, monkeypatch):
    source = original.put("source", {"title": "访谈", "text": "窗台有盆花。"})
    reviewed(original, "第一篇")
    reviewed(original, "第二篇")
    reviewed(original, "第三篇", source=source, explicit=True)
    assert set(trial(original)) == {MANUAL, LINKED, memory.RULES["精简"]}
    request = dict(kind="materials", material="source", ids=[source], block=False,
                   business_id=original.scope["business_id"], topic_id=original.scope["id"])
    preview = recycle.change(original.workspace, {**request, "action": "preview"})
    recycle.change(original.workspace, {**request, "action": "delete", "ticket": preview["ticket"]})
    assert trial(original) == [MANUAL]
    before = original.objects("writing_training")
    store = transfer(original, tmp_path, monkeypatch, "new")
    with ZipFile(tmp_path / "new.zip") as archive:
        data = portable.inspect(archive)
    assert LINKED not in str(data) and memory.RULES["精简"] not in str(data)
    assert "街角的木门很窄" not in str(data) and "观察写法" not in str(data)
    assert before == original.objects("writing_training")
    page = book.catalog(store, SITE)
    assert not page["sessions"] and not trial(store)
    assert [row["text"] for row in page["rules"]] == [MANUAL]


def test_same_rule_from_a_manual_requirement_and_a_review_appears_once_and_stays_removed(original, tmp_path, monkeypatch):
    act(original, "rule", decision="add", scene=SCENE, text=LINKED)
    reviewed(original, "关联的练习", explicit=True)
    recovered = activate(transfer(original, tmp_path, monkeypatch, "new"))
    page = book.catalog(recovered, SITE)
    assert not book.catalog(recovered, "weibo")["rules"]
    assert len(page["rules"]) == 2 and all(item["state"] == "已停用" for item in page["rules"])
    target, = (item for item in page["rules"] if item["text"] == LINKED)
    removed = act(recovered, "rule", decision="removed", rule=target["id"])
    assert [row["text"] for row in removed["rules"]] == [MANUAL]
    assert not trial(recovered)
    again = transfer(recovered, tmp_path, monkeypatch, "next")
    assert [row["text"] for row in book.catalog(again, SITE)["rules"]] == [MANUAL]


def test_repeated_transfer_preserves_unreviewed_rules_but_never_revives_an_explicit_disable(original, tmp_path, monkeypatch):
    act(original, "rule", decision="add", scene=SCENE, text="用具体变化收尾")
    recovered = activate(transfer(original, tmp_path, monkeypatch, "new"))
    page = book.catalog(recovered, SITE)
    first, = (row for row in page["rules"] if row["text"] == MANUAL)
    assert first["pending_review"] and not trial(recovered)
    with pytest.raises(DraftConflict):
        act(recovered, "rule", decision="on", rule=first["id"], basis="stale")
    act(recovered, "rule", decision="on", rule=first["id"], basis=first["basis"])
    assert trial(recovered) == [MANUAL]
    act(recovered, "rule", decision="off", rule=first["id"])
    assert not trial(recovered)
    act(recovered, "retain", days=90)
    again = transfer(recovered, tmp_path, monkeypatch, "next")
    pending, = book.catalog(again, SITE)["rules"]
    assert pending["text"] == "用具体变化收尾" and pending["pending_review"]
    assert pending["state"] == "已停用" and not trial(again)


def test_account_bound_rules_require_the_same_identity_even_after_a_second_transfer(tmp_path, monkeypatch):
    def observe(store, author):
        with store.connection() as db:
            worker_heartbeat.heartbeat(db, "local", wake_only=True)
        login_status.observe(store, dict(platform=SITE, state="logged_in", worker="local", account_id=author))

    source = workspace(tmp_path / "original", monkeypatch).store()
    observe(source, "author-one")
    act(source, "rule", decision="add", scene=SCENE, text=MANUAL)
    store = activate(transfer(source, tmp_path, monkeypatch, "new"))
    assert not book.catalog(store, SITE)["rules"]
    observe(store, "author-two")
    assert not book.catalog(store, SITE)["rules"]
    again = activate(transfer(store, tmp_path, monkeypatch, "next"))
    observe(again, "author-one")
    rule, = book.catalog(again, SITE)["rules"]
    assert rule["text"] == MANUAL and rule["pending_review"] and not trial(again)


def test_old_duplicate_rules_stay_scoped_and_disabled_until_confirmed(original, tmp_path, monkeypatch):
    business = original.scope["business_id"]
    topic = original.scope["id"]
    other = original.workspace.create("另一个笔记本", business=business)["topic_id"]
    act(original.workspace.store(business, other), "rule", decision="add", text="先写时间")
    source = tmp_path / "source.zip"
    portable.export_business(original.workspace, business, source)

    def legacy(data):
        for entry in data["topics"]:
            archive, = (obj for obj in entry["objects"] if obj["kind"] == "training_archive")
            archive["data"].pop("rule_stamp", None)
            first, = archive["data"]["rules"]
            archive["data"]["rules"].append(dict(first, state="稳定"))

    old = tmp_path / "legacy.zip"
    rewrite(source, old, legacy)
    directory = workspace(tmp_path / "new", monkeypatch)
    portable.restore(directory, old)
    store = activate(directory.store(business, topic))
    rule, = book.catalog(store, SITE)["rules"]
    assert rule["text"] == MANUAL and rule["state"] == "已停用"
    peer = directory.store(business, other)
    assert [row["text"] for row in book.catalog(peer, SITE)["rules"]] == ["先写时间"]
    assert not trial(store) and not trial(peer)
    initial = store.policy()
    act(store, "rule", decision="on", rule=rule["id"], basis=rule["basis"])
    assert trial(store) == [MANUAL] and not trial(peer)
    act(store, "rule", decision="undo")
    assert not trial(store) and book.catalog(store, SITE)["rules"] == [rule]
    assert store.policy() == initial and not store.objects("content_release")


@pytest.mark.parametrize("change", ["scope", "text", "binding"])
def test_archive_rejects_misbound_rules_before_publishing_files(original, tmp_path, monkeypatch, change):
    source = tmp_path / "source.zip"
    portable.export_business(original.workspace, original.scope["business_id"], source)

    def damage(data):
        topic, = data["topics"]
        row, = (obj for obj in topic["objects"] if obj["kind"] == "training_archive")
        if change == "scope":
            topic["id"] = "0" * 32
        elif change == "binding":
            row["id"] = "training-archive:" + "0" * 64
        else:
            row["data"]["rules"][0]["text"] = "延长背景介绍"

    damaged = tmp_path / "damaged.zip"
    rewrite(source, damaged, damage)
    target = workspace(tmp_path / "dest", monkeypatch)
    before = target.catalog()
    with pytest.raises(ValueError, match="训练记忆"):
        portable.verify(damaged)
    with pytest.raises(ValueError, match="训练记忆"):
        portable.restore(target, damaged)
    assert before == target.catalog()
