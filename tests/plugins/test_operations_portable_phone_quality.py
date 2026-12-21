"""Only anonymous phone milestones, not message or device authority, survive a business move."""
import hashlib
import json
from zipfile import ZipFile

import pytest

from plugins.operations import messages, phone_drafts, platform_trials, portable
from plugins.operations.execution.quality import report
from plugins.operations.policy import local_day
from plugins.operations.report import daily_report
from plugins.operations.report_reader import reader
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_phone_assignment as assignment
from tests.plugins import test_operations_phone_edited as edited
from tests.plugins import test_operations_phone_trials as trials
from tests.plugins import test_operations_phone_replies as replies
from tests.plugins import test_operations_phone_reply_checks as checks
from tests.plugins import test_operations_shared_inbox as shared
from tests.plugins.test_operations_portable_effects import inspect_effects, transfer

inbox = replies.inbox


def restored(directory, store):
    return directory.store(store.scope["business_id"], store.scope["id"])


def test_daily_snapshot_and_late_receipts_survive_two_moves_without_replay(inbox, monkeypatch, tmp_path):
    store, detail, queue, _ = checks.ready(inbox, monkeypatch)
    day = local_day(store.policy()[1])
    first = daily_report(store, day)
    command = checks.begin(store, detail, queue)
    store.acknowledge(command["id"], "viewer", checks.match(command))
    before = reader(store, record=first["id"])["report"]["markdown"]
    assert "新增网页核实 1 条" in before
    activity = report(store, day)["phone_replies"]["activity"]
    assert activity["verified"] == 1 and activity["held"] == 0
    target, path = transfer(tmp_path, store)
    with ZipFile(path) as bundle:
        raw = bundle.read("manifest.json").decode()
    for secret in (shared.DEVICE, shared.COMMENT, "可以介绍一下吗", "未发送的网页方案", command["id"]):
        assert secret not in raw
    for index in range(2):
        copy = restored(target, store)
        assert reader(copy, record=first["id"])["report"]["markdown"] == before
        assert copy.objects("report")[0]["markdown"] == first["markdown"]
        assert report(copy, day)["phone_replies"]["activity"] == activity
        assert copy.scope["paused"] and not messages.listing(copy)["items"]
        with copy.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        if index == 0:
            repeat = tmp_path / "again"
            repeat.mkdir()
            target, _ = transfer(repeat, copy)


@pytest.mark.parametrize("published", [False, True])
def test_edited_reply_after_preview_and_trial_share_one_backup(inbox, monkeypatch, tmp_path, published):
    store, _, _, _ = checks.ready(inbox, monkeypatch)
    fields = edited.proof()
    send = inbox[1]
    check = send(action="reply_review", **fields)["check"]
    send(**fields, check=check)
    command = store.claim("viewer")
    store.acknowledge(command["id"], "viewer", {"state":"confirmed", "submitted":False, "edited_match":command["id"]})
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    _, context, key, draft = trials.seed_pilot(store)
    phone_drafts.handle(store, trials.prepare(store, context))
    if published:
        card, = trials.listing(store, context)
        platform_trials.record(store, key, dict(action="release", account_id="demo", url=trials.URL + "post/tea",
            epoch=context["epoch"], revision=0, handoff_version=card["handoff"]["version"], published_day=draft["day"]))
    directory, path = transfer(tmp_path, store)
    assert portable.verify(path)["schema"] == 6
    with ZipFile(path) as bundle:
        raw = bundle.read("manifest.json").decode()
    assert not any(value in raw for value in (draft["body"], fields["reply_digest"], fields["event"], edited.TEXT))
    copy = restored(directory, store)
    checks_by_kind = {row["operation"]: row["state"] for row in inspect_effects(directory, store.scope)["items"]}
    assert checks_by_kind == {"reply": "applied", "trial_handoff": "applied" if published else "pending"}
    assert portable.verify(path)["pending"] == int(not published)
    data = report(copy)["phone_replies"]
    assert data["activity"]["input_verified"] == data["activity"]["verified"] == data["activity"]["displayed"] == 1
    assert not data["transferred"]


def test_returned_to_web_preserves_the_milestones_without_a_hold(inbox, tmp_path):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    assignment.request(inbox, ident, detail()["phone_reply"]["choices"][0]["review"]).raise_for_status()
    release = detail()["phone_reply"]["assigned"]["review"]
    assignment.request(inbox, ident, release, "return_reply").raise_for_status()
    directory, _ = transfer(tmp_path, store)
    copy = restored(directory, store)
    data = report(copy)["phone_replies"]
    assert data["activity"]["returned"] == data["activity"]["assigned"] == 1
    assert not data["activity"]["held"] and not data["transferred"]
    assert not inspect_effects(directory, store.scope)["items"]


@pytest.mark.parametrize("outcome", ["applied", "absent"])
def test_pending_transfer_points_to_the_ledger_not_a_missing_inbox(inbox, tmp_path, outcome):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    assignment.request(inbox, ident, detail()["phone_reply"]["choices"][0]["review"]).raise_for_status()
    target, path = transfer(tmp_path, store)
    copy = restored(target, store)
    day = local_day(store.policy()[1])
    data = report(copy, day)["phone_replies"]
    assert data["activity"]["held"] == data["activity"]["assigned"] == 1
    assert data["transferred"] == 1 and not data["pending"]["oldest"]
    assert portable.verify(path)["pending"] == 1 and portable.verify(path)["schema"] == 6
    entry, = inspect_effects(target, store.scope)["items"]
    assert entry["reference"] == ident[:16]
    inspect_effects(target, store.scope, action="resolve", id=entry["id"], outcome=outcome)
    updated = report(copy, day)["phone_replies"]
    assert not updated.get("transferred")
    assert updated["activity"]["held"] == updated["activity"]["verified"] == 0
    assert updated["activity"]["assigned"] == 1 and updated["activity"]["reported"] == 0
    again = tmp_path / "resolved"
    again.mkdir()
    destination, _ = transfer(again, copy)
    assert report(restored(destination, store), day)["phone_replies"] == updated


def test_restore_refuses_to_silently_recreate_a_missing_history_table(inbox, tmp_path):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    assignment.request(inbox, ident, detail()["phone_reply"]["choices"][0]["review"]).raise_for_status()
    directory, _ = transfer(tmp_path, store)
    with directory.connection() as db:
        db.execute("DROP TABLE transfer_phone_history")
    with pytest.raises(ValueError, match="手机协作统计"):
        Workspaces(directory.root)


@pytest.mark.parametrize("broken", ["missing", "moved", "extra", "downgrade"])
def test_phone_activity_must_remain_bound_to_the_original_topic_and_fence(inbox, tmp_path, broken):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    assignment.request(inbox, ident, detail()["phone_reply"]["choices"][0]["review"]).raise_for_status()
    _, archive = transfer(tmp_path, store)
    with ZipFile(archive) as bundle:
        data = json.loads(bundle.read("manifest.json"))
    topic, = data["topics"]
    assert "phone_activity" in topic
    if broken == "missing":
        topic["effects"].clear()
    elif broken == "moved":
        topic["id"] = "c"*32
    elif broken == "extra":
        topic["phone_activity"]["device"] = shared.DEVICE
    else:
        data["schema"] = 2
    raw = json.dumps(data).encode()
    bad = tmp_path / "bad.zip"
    with ZipFile(bad, "w") as bundle:
        bundle.writestr("manifest.json", raw)
        bundle.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    destination = Workspaces(tmp_path / "empty")
    with pytest.raises(ValueError):
        portable.restore(destination, bad)
    assert all(row["id"] != store.scope["business_id"] for row in destination.catalog()["businesses"])
