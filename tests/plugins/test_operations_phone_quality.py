"""Count distinct comment milestones on their operating day, separately from automated writes."""
import json
from uuid import uuid4

from plugins.operations import message_review
from plugins.operations.execution.quality import report
from plugins.operations.policy import local_day
from plugins.operations.report import daily_report
from plugins.operations.report_reader import reader
from tests.plugins import test_operations_phone_assignment as assignment
from tests.plugins import test_operations_phone_edited as edited
from tests.plugins import test_operations_phone_replies as replies
from tests.plugins import test_operations_phone_reply_checks as checks
from tests.plugins import test_operations_shared_inbox as shared

inbox = replies.inbox


def test_two_phones_and_repeated_check_count_one_verified_reply(inbox, monkeypatch):
    store, detail, queue, _ = checks.ready(inbox, monkeypatch)
    day = local_day(store.policy()[1])
    command = checks.begin(store, detail, queue)
    store.acknowledge(command["id"], "viewer", {"state": "unknown"})
    original = daily_report(store, day)
    assert original["phone_replies"]["held"] == 1
    assert original["phone_replies"]["verified"] == 0
    command = checks.begin(store, detail, queue)
    store.acknowledge(command["id"], "viewer", checks.match(command))
    latest = report(store, day)
    assert not latest["groups"] and not latest["notifications"]["groups"]
    summary = latest["phone_replies"]
    assert summary["activity"] == dict(involved=1, assigned=1, requested=1, displayed=1, returned=0,
                                       reported=0, verified=1, input_verified=0, held=0)
    assert not summary["pending"]["total"]
    assert daily_report(store, day)["markdown"] == original["markdown"]
    refreshed = reader(store, record=original["id"])["report"]
    assert refreshed["markdown"].startswith(original["markdown"])
    assert "补充手机回复记录" in refreshed["markdown"]
    assert "新增网页核实 1 条" in refreshed["markdown"]
    assert reader(store, record=original["id"])["report"]["markdown"] == refreshed["markdown"]
    revised = daily_report(store, day, revision_id="recheck")
    assert revised["phone_replies"] == summary["activity"]
    assert "网页核实 1 条" in revised["markdown"] and "人工登记 0 条" in revised["markdown"]
    for secret in (shared.COMMENT, shared.DEVICE, shared.ACCOUNT, "未发送的网页方案", "可以介绍一下吗"):
        assert secret not in json.dumps(summary, ensure_ascii=False)
        assert secret not in revised["markdown"]


def test_late_manual_declaration_only_supplements_the_original_day_and_never_a_batch(inbox):
    store, _, _, client, _, scope, _ = inbox
    _, detail, record = replies.linked(inbox)
    day = local_day(store.policy()[1])
    first = daily_report(store, day)
    store.manual_run_id = "test-batch"
    manual = daily_report(store, day)
    store.manual_run_id = None
    record(detail()["phone_reply"]["review"]).raise_for_status()
    response = client.get("/api/plugins/operations/reports/" + first["id"] + "/details", params=scope)
    response.raise_for_status()
    text = response.json()["markdown"]
    assert "新增网页核实 0 条" in text and "新增人工登记 1 条" in text
    assert "补充手机回复记录" not in reader(store, record=manual["id"])["report"]["markdown"]
    assert daily_report(store, day)["markdown"] == first["markdown"]


def test_operating_day_and_pending_clock_survive_transfer_to_the_second_phone(inbox, monkeypatch):
    store, send, listing, client, route, scope, _ = inbox
    version, policy = store.policy()
    store.configure({**policy, "timezone": "Asia/Shanghai"}, version)
    # The preparation predates the plan change, so refresh its confirmation.
    prepare = dict(action="prepare", account=store.scope["account"], epoch=store.scope["run_epoch"])
    fresh = client.post(route, params=scope, json=prepare).json()
    inbox[-1].update(version=fresh["version"], review=fresh["review"])
    ident, detail, record = replies.linked(inbox)
    send(device="d"*64, event=str(uuid4()))
    clock = ["2026-12-18T15:59:00+00:00"]
    monkeypatch.setattr(message_review, "now_iso", lambda: clock[0])
    choice = detail()["phone_reply"]["choices"][0]
    assignment.request(inbox, ident, choice["review"]).raise_for_status()
    release = detail()["phone_reply"]["assigned"]["review"]
    assignment.request(inbox, ident, release, "return_reply").raise_for_status()
    clock[0] = "2026-12-18T15:59:30+00:00"
    choice = detail()["phone_reply"]["choices"][1]
    assignment.request(inbox, ident, choice["review"]).raise_for_status()
    with_ids = report(store, "2026-12-18")["phone_replies"]
    assert with_ids["activity"]["involved"] == with_ids["activity"]["assigned"] == 1
    assert with_ids["activity"]["returned"] == with_ids["activity"]["held"] == 1
    assert with_ids["pending"]["total"] == 1 and with_ids["pending"]["oldest"]["id"] == ident
    assert report(store, "2026-12-17")["phone_replies"]["activity"]["held"] == 0
    clock[0] = "2026-12-18T16:01:00+00:00"
    record(detail()["phone_reply"]["review"]).raise_for_status()
    for source in listing():
        client.post(route, params=scope, json={"action":"withdraw","id":source["id"]}).raise_for_status()
    version, policy = store.policy()
    store.configure({**policy, "timezone": "America/Los_Angeles"}, version)
    previous = report(store, "2026-12-18")["phone_replies"]
    assert previous["activity"] == with_ids["activity"] and previous["pending"]["total"] == 0
    today = report(store, "2026-12-19")["phone_replies"]["activity"]
    assert today["reported"] == 1 and today["verified"] == today["held"] == today["assigned"] == 0
    assert daily_report(store, "2026-12-18", delayed=True)["phone_replies"]["held"] == 1


def test_older_history_uses_the_topic_clock_and_never_invents_a_wait_time(inbox):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    choice = detail()["phone_reply"]["choices"][0]
    assignment.request(inbox, ident, choice["review"]).raise_for_status()
    with store.connection() as db:
        db.execute("""UPDATE directory.inbound_messages SET history=json_set(
                   json_remove(history,'$[#-1].operating_day'),'$[#-1].at','2026-12-18T16:10:00+00:00')
                   WHERE id=?""", (ident,))
    from datetime import datetime
    day = local_day(store.policy()[1], datetime.fromisoformat("2026-12-18T16:10:00+00:00"))
    current = report(store, day)["phone_replies"]
    assert current["activity"]["assigned"] == 1
    with store.connection() as db:
        db.execute("""UPDATE directory.inbound_messages SET history=json_remove(history,'$[#-1].at')
                   WHERE id=?""", (ident,))
    unknown = report(store, day)["phone_replies"]
    assert unknown["pending"] == {"total":1, "untimed":1, "oldest":None}
    assert unknown["activity"]["assigned"] == 0


def test_phone_input_is_a_subset_of_web_matches_and_is_scoped(inbox, monkeypatch):
    store, detail, _, _ = checks.ready(inbox, monkeypatch)
    _, send, _, client, _, scope, _ = inbox
    fields = edited.proof()
    token = send(action="reply_review", **fields)["check"]
    send(**fields, check=token)
    command = store.claim("viewer")
    store.acknowledge(command["id"], "viewer", dict(state="confirmed", submitted=False, edited_match=command["id"]))
    assert detail()["state"] == "handled"
    route = "/api/plugins/operations/execution-quality"
    summary = client.get(route, params=scope).json()["phone_replies"]
    assert summary["activity"]["input_verified"] == summary["activity"]["verified"] == 1
    assert fields["reply_digest"] not in str(summary) and edited.TEXT not in str(summary)
    other = store.workspace.create("其他主题", business=scope["business_id"])
    assert client.get(route, params=other).json()["phone_replies"]["activity"]["involved"] == 0
    store.manual_run_id = "manual-report-only"
    manual = daily_report(store, local_day(store.policy()[1]))
    assert "phone_replies" not in manual and "手机协作回复" not in manual["markdown"]
