"""Calendar and platform evidence for the selected operations topic."""

import json
from datetime import UTC, datetime

from plugins.operations.workspaces import Workspaces


def test_agenda_distinguishes_platform_outcomes_without_returning_messages(tmp_path):
    from plugins.operations.agenda import agenda

    store = Workspaces(tmp_path).store()
    now = datetime(2026, 12, 30, 1, 30, tzinfo=UTC)
    with store.connection() as db:
        db.execute("INSERT INTO runs VALUES ('batch','2026-12-30','dm','poll:09:00',1,'paused','网页导航失败',?,NULL)", (now.isoformat(),))
        for kind, inventory, result in [
            ("inbox", "", {"state": "logged_in", "notification_counts": {"reply": 20, "reaction": 20, "follow": 13},
                           "items": ["private"], "failures": {}}),
            ("account", "zhihu_notifications", {"error_code": "BROWSER_UNAVAILABLE", "error": "网页导航失败"}),
            ("account", "", {"state": "logged_in"}),
        ]:
            data = {"run_id": "batch", "readonly_inventory": inventory}
            db.execute("INSERT INTO commands VALUES (?,NULL,?,?,'done',NULL,0,?)",
                       (kind + inventory, kind, json.dumps(data), json.dumps(result)))
    value = agenda(store, now=now)
    assert value["days"][0] == "2026-12-28" and value["days"][-1] == "2027-01-03"
    assert "private" not in json.dumps(value)
    run, = value["runs"]
    assert run["time"] == "09:30"
    first, second = run["receipts"]
    assert first["platform"] == "xiaohongshu" and first["count"] == 53
    assert second["platform"] == "zhihu" and second["code"] == "BROWSER_UNAVAILABLE"
    assert second["count"] is None
    assert not agenda(store, 1, now=now)["runs"]


def test_agenda_shows_only_real_scheduled_times_in_plan_timezone(tmp_path):
    from plugins.operations.agenda import agenda

    store = Workspaces(tmp_path).store()
    for key, state in [("approved", "scheduled"), ("waiting", "waiting_slot")]:
        store.put("content", {"title": key}, key)
        store.put("content_release", {"content_id": key, "state": state, "publish_at":
                  "2026-12-27T16:15:00+00:00" if key == "approved" else None}, "content-release:" + key)
    value = agenda(store, now=datetime(2026, 12, 30, tzinfo=UTC))
    assert value["releases"] == [{"id": "approved", "title": "approved", "day": "2026-12-28", "time": "00:15"}]
    assert value["waiting"] == 1
    assert not value["enabled"]
