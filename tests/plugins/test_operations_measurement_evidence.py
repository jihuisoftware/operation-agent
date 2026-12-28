"""Show the evidence behind a weekly value without exposing arbitrary imported fields."""
from datetime import UTC, datetime
import json
from zoneinfo import ZoneInfo

from plugins.operations import login_status, service
from tests.plugins import test_operations_measurement_history as weeks
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.test_operations_measurement_batch import api, request
from tests.plugins.test_operations_publication_measurements import date_publication
from tests.plugins.test_operations_weekly_measurements import ROOT, TARGET

topic = web.topic


def prepare(store, *, historical=False):
    action = web.publish(store)
    day = "2024-12-29" if historical else weeks.sunday(store)
    date_publication(store, action, day, "08:00")
    weeks.configure(store, day, 0, TARGET)
    zone = ZoneInfo(store.policy()[1]["timezone"])

    def sample(key, value, clock=None, **changes):
        row = dict(id="private-" + key, value=value, day=day, name=TARGET["name"], unit=TARGET["unit"],
                   definition=TARGET["definition"], window_hours=TARGET["window_hours"], platform="xiaohongshu",
                   account_id="me", source="不得公开的来源备注", content_id="approved")
        if clock:
            row["observed_at"] = datetime.fromisoformat(day + "T" + clock).replace(tzinfo=zone).isoformat()
        service.add_record(store, "metric", {**row, **changes})

    return action, day, sample


def query(group, action, **changes):
    return {**dict(target_topic=group["topic_id"], week_start=group["week_start"], key=group["evidence_key"],
                   action_id=action, page=1), **changes}


def test_conflict_drills_into_only_exact_readings_and_marks_early_and_day_only_evidence(topic):
    action, day, sample = prepare(topic)
    sample("too-early", 7, "07:59")
    sample("unknown", None)
    sample("zero", 0, "12:00", surface="web", action_id=action, publication_id=web.writes.NOTE)
    stamp = datetime.fromisoformat(day + "T12:00").replace(tzinfo=ZoneInfo(topic.policy()[1]["timezone"]))
    sample("second", 3, surface="app", observed_at=stamp.astimezone(UTC).isoformat())
    sample("other-post", 86, "12:30", publication_id="c" * 24)
    sample("other-author", 87, "12:30", account_id="other")
    sample("other-rule", 88, "12:30", definition="其他定义")
    sample("unrelated", 89, "12:30", action_id="another")
    sample("private", 90, "12:30", visibility="private")
    with api(topic) as (plan, call):
        state = plan()
        group, = state["measurement_history"]
        result = call("evidence", query(group, action))
        assert result["current"]["state"] == "conflict" and "value" not in result["current"]
        assert result["total"] == 4 and result["pages"] == 1
        first, second, early, unknown = result["items"]
        assert {first["value"], second["value"]} == {0, 3}
        assert {first["surface"], second["surface"]} == {"web", "app"}
        assert first["observed_at"] == second["observed_at"] == stamp.astimezone(UTC).isoformat()
        assert all(datetime.fromisoformat(row["recorded_at"]).tzinfo for row in (first, second))
        assert all(item["current"] and item["conflict"] and item["source"] == "import" for item in [first, second])
        assert {item["attribution"] for item in [first, second]} == {"both", "manuscript"}
        assert early["early"] and early["value"] == 7 and not early["current"]
        assert unknown["observed_at"] is None and unknown["value"] is None and not unknown["current"]
        assert not any(s in json.dumps(result, ensure_ascii=False) for s in (
            "private-", "不得公开", web.writes.NOTE, "approved", "account_id", "其他定义", "publication_key",
        ))
        assert plan(since=state["snapshot_version"]) == {"unchanged": True}
        call("evidence", query(group, "not-here"), 409)
        call("evidence", query(group, action, account_id="x"), 400)
        call("evidence", query(group, action, page=True), 400)
        login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state="logged_out"))
        call("evidence", query(group, action), 409)


def test_conflict_followup_requires_a_newer_observation_and_preserves_original_values(topic):
    action, day, sample = prepare(topic)
    sample("a", 0, "10:15")
    sample("b", 7, "10:15")
    with api(topic) as (plan, call):
        group, = plan()["measurement_history"]
        lookup = query(group, action)
        view = call("evidence", lookup)
        body = dict(request(group, [(action, 9)]), after=view["snapshot"])
        for clock in ("", "09:00", "10:15"):
            body["items"][0].update(day=day, time=clock)
            call("preview", body, 409)
        assert len(topic.objects("metric")) == 2
        body["items"][0]["time"] = "10:16"
        preview = call("preview", body)
        consent = dict(body, review=preview["review"])
        call("save", {k: v for k, v in consent.items() if k != "after"}, 409)
        assert call("save", consent)["saved"] == 1
        assert call("check", body)["state"] == "recorded"
        assert call("save", consent)["state"] == "recorded"
        latest = call("evidence", lookup)
        assert latest["current"]["state"] == "recorded" and latest["current"]["value"] == 9
        assert latest["items"][0]["source"] == "registration"
        assert all(item["conflict"] and not item["current"] for item in latest["items"][1:])
        assert plan()["measurement_history"][0]["pending"] == 0
        assert len(topic.objects("metric")) == 3
        with topic.connection() as db:
            assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
            assert not db.execute("SELECT 1 FROM metric_review_due UNION ALL SELECT 1 FROM operator_tasks").fetchone()


def test_cross_day_import_invalidates_an_open_followup_and_page_without_masking_zero(topic):
    action, day, sample = prepare(topic)
    for index in range(11):
        sample(str(index), index, f"09:{index:02d}")
    sample("blank", None, "11:01")
    with api(topic) as (plan, call):
        group, = plan()["measurement_history"]
        lookup = query(group, action)
        page = call("evidence", lookup)
        assert page["current"]["state"] == "unknown" and len(page["items"]) == 10
        more = dict(lookup, page=2, snapshot=page["snapshot"])
        assert [item["value"] for item in call("evidence", more)["items"]] == [1, 0]
        call("evidence", dict(lookup, page=2), 400)
        body = dict(request(group, [(action, 2)]), after=page["snapshot"])
        body["items"][0].update(day=day, time="14:00")
        approved = dict(body, review=call("preview", body)["review"])
        sample("later", 0, day=group["today"])
        call("evidence", more, 409)
        call("save", approved, 409)
        assert call("evidence", lookup)["current"]["value"] == 0
        assert len(topic.objects("metric")) == 13


def test_older_calendar_detail_is_read_only_and_undated_imports_keep_the_existing_precedence(topic):
    action, day, sample = prepare(topic, historical=True)
    sample("earlier", 1)
    sample("newer", 4)
    with api(topic) as (plan, call):
        group, = plan(day=day)["measurement_history"]
        assert "batch" not in group
        view = call("evidence", query(group, action))
        assert view["current"]["value"] == 4
        assert [row["current"] for row in view["items"]] == [True, False]
        assert not any(row["conflict"] for row in view["items"])
        body = dict(query(group, action), items=[dict(action_id=action, day=day, time="14:00", value=8)])
        for key in ("action_id", "page"):
            body.pop(key)
        call("preview", body, 409)


def test_original_publication_drilldown_is_bound_to_the_selected_metric_identity(topic):
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    action, day, sample = prepare(topic, historical=True)
    sample("valid", 0, "08:01")
    sample("other", 9, "11:00", unit="人")
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    path = ROOT + "/content/publications/" + action + "/metrics"
    with TestClient(web_server.app) as client:
        assert client.post(path + "/evidence", params=scope, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        view = client.get(path, params=scope).json()
        row = next(item for item in view["items"] if item["unit"] == TARGET["unit"])
        body = dict(key=view["key"], criterion=row["evidence_key"], page=1)
        response = client.post(path + "/evidence", params=scope, json=body)
        assert response.status_code == 200 and response.json()["total"] == 1
        item, = response.json()["items"]
        assert item["value"] == 0 and item["day"] == day
        for bad in (dict(body, criterion="foreign"), dict(body, key="stale")):
            assert client.post(path + "/evidence", params=scope, json=bad).status_code == 409

def test_publication_followup_accepts_only_its_exact_basis_and_a_more_recent_sampling_moment(topic):
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    action, day, sample = prepare(topic, historical=True)
    sample("empty", None, "12:00")
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    url = ROOT + "/content/publications/" + action + "/metrics"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        view = client.get(url, params=scope).json()
        item, = view["items"]
        lookup = dict(key=view["key"], criterion=item["evidence_key"], page=1)
        detail = client.post(url + "/evidence", params=scope, json=lookup).json()
        assert detail["current"]["state"] == "unknown"
        form = dict(key=view["key"], after=detail["snapshot"], day=day, time="12:01", value=0,
                    **{k: TARGET[k] for k in ("name", "definition", "unit", "window_hours")})
        for bad in (dict(form, time="11:55"), dict(form, unit="人"), dict(form, after="a" * 64)):
            assert client.post(url, params=scope, json=bad).status_code == 409
        assert len(topic.objects("metric")) == 1
        assert client.post(url, params=scope, json=form).json()["state"] == "saved"
        assert client.post(url + "/check", params=scope, json=form).json()["state"] == "recorded"
        assert client.post(url, params=scope, json=form).json()["state"] == "recorded"
        assert client.post(url, params=scope, json=dict(form, time="12:02")).status_code == 409
        after = client.post(url + "/evidence", params=scope, json=lookup).json()
        assert [entry["value"] for entry in after["items"]] == [0, None]
        assert after["items"][0]["source"] == "registration" and after["current"]["value"] == 0
