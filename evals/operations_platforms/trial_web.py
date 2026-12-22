"""Synthetic manual reports for the offline article reader, without a platform account."""
from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from plugins.operations import operator_memory, phone_drafts, platform_discovery, platform_trials
from plugins.operations import operator_experiments
from plugins.operations.planning.readings import readings
from plugins.operations.policy import local_day


def handoff(store, origin, path, *, manuscript=None):
    assert origin in ("https://article.example", "https://article-body.example", "https://main.example",
                      "https://article-header.example", "https://article-title-body.example", "https://main-header.example",
                      "https://main-title-body.example", "https://main-header-body.example",
                      "https://library.example", "https://classroom.invalid")
    assert path in ("/post/public", "/ja/post/public", "/ja/community/posts/public", "/post/first")
    scope = store.scope
    day = local_day(store.policy()[1])
    ctx = dict(account=scope["account"], epoch=scope["run_epoch"])
    url = origin + "/"
    platform_discovery.discover(store, day, [{"source_id": "s", "url": url, "reason": "演练资料"}],
                                [{"id": "s", "url": url}])
    with store.workspace.connection() as db:
        candidate, = operator_memory.records(db, scope["business_id"], "candidate")
    for action in ("enroll", "manual"):
        candidate = operator_memory.decide(store, "candidate", candidate["id"],
                                           dict(epoch=ctx["epoch"], revision=candidate["revision"], action=action))
    key = "trial:" + candidate["id"] + ":" + day
    draft = dict(platform=candidate["platform"], account=candidate["account"], candidate_id=candidate["id"],
                 trial_started=candidate["started"], day=day, title="演练文章",
                 body="演练资料仅在本地使用，先温杯再加入茶叶，记录不同水温与浸泡时间。")
    if origin == "https://classroom.invalid":
        draft.update(title="公开资料 public", body="本机模拟文章，用于核对在手机和网页共享信息之前的确认步骤。")
    if manuscript:
        draft["title"], draft["body"] = manuscript
    store.put("platform_draft", draft, key)
    card, = phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]
    fields = dict(ctx, event=str(uuid4()), device="a" * 64, id=key, revision=card["revision"])
    approval = phone_drafts.handle(store, dict(fields, action="trial_prepare"))
    phone_drafts.handle(store, dict(fields, action="trial_read", review=approval["review"]))
    held, = phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]
    return key, day, ctx, held


def seed(store, origin, path):
    key, day, ctx, held = handoff(store, origin, path)
    saved = platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=0, action="release",
                                                    url=origin + path, account_id="demo", published_day=day,
                                                    handoff_version=held["handoff"]["version"]))
    measured = platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=saved["revision"],
        action="measure", name="收藏", definition="收藏次数", value=7, unit="次", day=day, window_hours=24))
    with store.connection() as db:
        operator_experiments.weekly(store, db, day, readings(db, day), {
            "judgment": "试稿收藏", "next_action": "持续观察", "reconsider_if": "登记有差异",
            "metric_ids": [measured["measurements"][0]["id"]],
        })
    local = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(saved["publication_timezone"]))
    return local.astimezone(UTC).isoformat()


def verify(store, state):
    trial, = platform_trials.drafts(store)
    ctx = dict(epoch=store.scope["run_epoch"], account=store.scope["account"])
    listing = phone_drafts.handle(store, dict(ctx, action="trial_list"))
    assert not listing["items"]
    card, = listing["reported"]
    assert card["web_check"] == trial["web_check"] and card["web_check"]["state"] == state
    assert trial["publication_account"] == "demo" and len(trial["measurements"]) == 1
    assert trial["measurements"][0]["value"] == 7 and len(store.objects("metric")) == 1
    disputed = bool(card["web_check"].get("disputes"))
    with store.workspace.connection() as db:
        week, = operator_memory.records(db, store.scope["business_id"], "weekly")
        # The first check agrees. All subsequent checks follow a disagreement.
        assert bool(week.get("superseded")) == (trial["revision"] > 3)
    assert not store.objects("source")
    with store.connection() as db:
        assert len(readings(db, trial["day"])) == (0 if disputed else 1)
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='source'").fetchone()
