"""A desktop user can report an earlier publication without inferring its date or sending it again."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest

from plugins.operations import platform_discovery, platform_trials, trial_byline
from plugins.operations.policy import local_day
from tests.plugins import test_operations_trial_basis as basis

desk = basis.desk


def prepare(store, *, signed=False):
    day = local_day(store.policy()[1])
    created = str(date.fromisoformat(day) - timedelta(days=3))
    actual = str(date.fromisoformat(day) - timedelta(days=2))
    site = "zhihu" if signed else "douyin"
    url = "https://www." + site + ".com/"
    platform_discovery.discover(store, created, [dict(source_id="demo", url=url, reason="公开观察")],
                                [dict(id="demo", url=url)])
    if signed:
        basis.generate.login(store, site)
    candidate = basis.generate.start(store, created, site, "author" if signed else "人工发布")
    store.put("platform_draft", dict(basis.generate.DRAFT, body="先核对采访时间和地点，再问受访者是否同意公开这份记录。",
                                      day=created, trial_started=created, platform=site,
                                      candidate_id=candidate["id"], account=candidate["account"]),
              "trial:" + candidate["id"] + ":" + created)
    draft = basis.draft(store)
    info = draft["reporting"]
    assert info["today"] == day and info["timezone"] == store.policy()[1]["timezone"]
    body = dict(action="report", revision=0, target_topic=store.scope["id"], epoch=store.scope["run_epoch"],
                published_day=actual, report_version=info["version"], report_id="a" * 32, confirmed="yes",
                account_id="author", url="https://www.zhihu.com/question/123/answer/456" if signed else basis.URL)
    return draft["id"], body


def check(body):
    return dict(action="report_status", **{k: body[k] for k in ("epoch", "target_topic", "report_version", "report_id")})


@pytest.mark.parametrize("signed", [False, True])
def test_cross_day_report_anchors_byline_and_metrics_to_the_confirmed_local_date(desk, signed):
    key, body = prepare(desk, signed=signed)
    zone = desk.policy()[1]["timezone"]
    earlier = body["published_day"]
    saved = platform_trials.record(desk, key, body)
    assert saved["day"] == earlier and saved["publication_timezone"] == zone
    assert saved["after_handoff"] is False and saved["account_id"] == "author"
    draft = basis.draft(desk)
    assert draft["publication_day"] == earlier and draft["publication_timezone"] == zone
    assert "reporting" not in draft and body["report_id"] not in str(draft)
    version, policy = desk.policy()
    desk.configure(dict(policy, timezone="UTC" if zone != "UTC" else "Asia/Shanghai"), version)
    receipt, = desk.objects("platform_receipt")
    instant = datetime.fromisoformat(earlier + "T00:15").replace(tzinfo=ZoneInfo(zone))
    assert trial_byline.verdicts(receipt, "check", dict(author="", published=instant.astimezone(UTC).isoformat()))["day"] == "same"
    before = instant - timedelta(hours=1)
    assert trial_byline.verdicts(receipt, "check", dict(author="", published=before.isoformat()))["day"] == "different"
    sample = dict(action="measure", revision=1, epoch=body["epoch"], day=earlier,
                  window_hours=24, name="咨询", definition="按人去重", value=2, unit="人")
    with pytest.raises(ValueError, match="观察日期"):
        platform_trials.record(desk, key, dict(sample, day=str(before.date())))
    updated = platform_trials.record(desk, key, sample)
    assert updated["measurements"][0]["day"] == earlier
    assert platform_trials.record(desk, key, check(body)) == {"state": "recorded"}
    assert len(desk.objects("metric")) == 1


def test_readback_is_exact_read_only_and_scoped_even_after_a_lost_reply(desk):
    key, body = prepare(desk)
    status = check(body)
    assert platform_trials.record(desk, key, status) == {"state": "unconfirmed"}
    assert not desk.objects("platform_receipt")
    platform_trials.record(desk, key, body)
    before = desk.objects("platform_receipt")
    assert body["report_id"] not in str(before)
    assert platform_trials.record(desk, key, status) == {"state": "recorded"}
    for change in (dict(report_id="b" * 32), dict(report_version="c" * 64)):
        assert platform_trials.record(desk, key, dict(status, **change)) == {"state": "conflict"}
    for change in (dict(epoch=status["epoch"] + 1), dict(target_topic="elsewhere"), dict(url=body["url"])):
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, dict(status, **change))
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, body)
    assert desk.objects("platform_receipt") == before
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_no_implicit_date_unbound_account_or_mismatched_confirmation(desk):
    key, body = prepare(desk)
    for name in ("account_id", "published_day", "report_id", "confirmed", "report_version"):
        incomplete = dict(body)
        del incomplete[name]
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, incomplete)
    for change in (dict(confirmed=False), dict(revision=False), dict(report_id="invalid"), dict(published_day="2000-01-01"),
                   dict(published_day="2999-01-01"), dict(published_day="20270101"), dict(published_day="2026-02-30"),
                   dict(report_version="wrong"), dict(target_topic="other"), dict(account_id=""),
                   dict(account_id="token=private"), dict(account_id="https://private.example.org/"),
                   dict(url="https://www.douyin.com/"), dict(url="https://example.org/post/123"),
                   dict(url=basis.URL + "?token=private")):
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, dict(body, **change))
    assert not desk.objects("platform_receipt")


@pytest.mark.parametrize("change", ["text", "settings", "candidate"])
def test_a_changed_draft_or_campaign_requires_a_fresh_review(desk, change):
    key, body = prepare(desk)
    if change == "settings":
        version, policy = desk.policy()
        desk.configure(dict(policy, goal="新的安排"), version)
        desk.configure(policy, version + 1)
    elif change == "candidate":
        with desk.workspace.connection() as db:
            db.execute("UPDATE resources SET data=json_set(data,'$.revision',99) WHERE kind='candidate'")
    else:
        with desk.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.title','另一稿') WHERE id=?", (key,))
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, body)
    version = basis.draft(desk)["reporting"]["version"]
    assert version != body["report_version"]
    assert platform_trials.record(desk, key, dict(body, report_version=version))["day"] == body["published_day"]


def test_concurrent_reports_produce_one_immutable_receipt(desk):
    key, body = prepare(desk)
    barrier = Barrier(2)

    def send(letter):
        command = dict(body, report_id=letter * 32)
        barrier.wait(timeout=5)
        try:
            platform_trials.record(desk, key, command)
        except ValueError:
            return None
        return command

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, = [result for result in pool.map(send, "ab") if result]
    assert platform_trials.record(desk, key, check(winner)) == {"state": "recorded"}
    assert len(desk.objects("platform_receipt")) == 1


def test_legacy_undated_registration_is_not_evidence_of_publication_time(desk, monkeypatch):
    day, _, _ = basis.create(desk, monkeypatch)
    key = basis.draft(desk)["id"]
    old = dict(action="release", revision=0, epoch=desk.scope["run_epoch"], url=basis.URL, account_id="author")
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, dict(old, published_day=day))
    receipt = platform_trials.record(desk, key, old)
    observed = dict(author="", published=day + "T00:00:00Z")
    assert trial_byline.verdicts(receipt, "check", observed)["day"] == "unknown"
    assert not basis.draft(desk).get("publication_timezone")


def test_crossing_midnight_requires_rechecking_the_day_before_the_first_write(desk, monkeypatch):
    from plugins.operations import trial_basis

    key, body = prepare(desk, signed=True)
    with pytest.raises(ValueError, match="账号"):
        platform_trials.record(desk, key, dict(body, account_id="someone-else"))
    tomorrow = str(date.fromisoformat(local_day(desk.policy()[1])) + timedelta(days=1))
    monkeypatch.setattr(platform_trials, "local_day", lambda _: tomorrow)
    monkeypatch.setattr(trial_basis, "local_day", lambda _: tomorrow)
    with pytest.raises(ValueError, match="刷新"):
        platform_trials.record(desk, key, body)
    assert not desk.objects("platform_receipt")
    fresh = basis.draft(desk)["reporting"]
    assert fresh["today"] == tomorrow and fresh["version"] != body["report_version"]
    valid = platform_trials.record(desk, key, dict(body, report_version=fresh["version"]))
    assert valid["day"] == body["published_day"]


def test_dated_report_does_not_bypass_duplicate_url_protection(desk):
    key, body = prepare(desk)
    platform_trials.record(desk, key, body)
    original, = desk.objects("platform_draft")
    other = "trial:" + original["candidate_id"] + ":" + body["published_day"]
    desk.put("platform_draft", dict(original, id=other, day=body["published_day"], title="另一稿"), other)
    card = next(item for item in platform_trials.drafts(desk) if item["id"] == other)
    duplicate = dict(body, report_id="c" * 32, url=body["url"] + "?utm_source=test",
                     report_version=card["reporting"]["version"])
    with pytest.raises(ValueError, match="同一作品"):
        platform_trials.record(desk, other, duplicate)
    assert len(desk.objects("platform_receipt")) == 1


def test_publication_day_dispute_survives_portable_history_without_local_request_identity(desk, tmp_path, monkeypatch):
    from plugins.operations import article_sources, portable_trials, trial_web_check
    from plugins.operations.policy import now_iso
    from tests.plugins.test_operations_portable_assets import workspace

    version, policy = desk.policy()
    policy.update(enabled=True, topic="采访", goal="准备走访")
    policy["modules"]["research"] = True
    desk.configure(policy, version)
    key, body = prepare(desk)
    saved = platform_trials.record(desk, key, body)
    zone = saved["publication_timezone"]
    other_day = datetime.fromisoformat(body["published_day"] + "T12:00").replace(tzinfo=ZoneInfo(zone)) - timedelta(days=1)
    byline = dict(author="", published=other_day.astimezone(UTC).isoformat())
    original = basis.draft(desk)
    digest = article_sources.fingerprint(dict(path="/video/123456", title=original["title"], text=original["body"]))
    with desk.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        decision = dict(trial=trial_web_check.binding(db, body["url"]), challenge="local", digest=digest, observed=now_iso())
        trial_web_check.compare(desk, db, body["url"], decision, byline=byline)
    receipt, = desk.objects("platform_receipt")
    assert receipt["web_check"]["byline"]["day"] == "different"
    assert platform_trials.record(desk, key, check(body)) == {"state": "recorded"}
    with desk.connection() as db:
        topic = dict(objects=[], **portable_trials.capture(db, []))
    portable_trials.verify(topic, 4)
    assert receipt["desktop_report"] not in str(topic) and body["report_id"] not in str(topic)
    other = workspace(tmp_path / "import", monkeypatch).store()
    with other.connection() as db:
        portable_trials.rebuild(db, topic)
    restored = basis.draft(other)
    assert restored["restored_trial"] and "reporting" not in restored
    assert restored["publication_day"] == body["published_day"] and restored["publication_timezone"] == zone
    imported, = other.objects("platform_receipt")
    assert trial_byline.verdicts(imported, "local", byline)["day"] == "different"
