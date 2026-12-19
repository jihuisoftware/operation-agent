"""Idle repairs use a separate run and never grant publication on the old decision."""
from datetime import datetime

import pytest

from plugins.operations import automatic_review, content_release, content_writer, runtime
from plugins.operations.store import Store
from tests.plugins.test_operations_automatic_review import configure, good, replace_draft
from tests.plugins.test_operations_content_review import manuscript as prepare


@pytest.fixture
def daily(tmp_path, monkeypatch):
    store, policy, day, draft = prepare.__wrapped__(tmp_path, monkeypatch)
    settings = configure(store, "automatic")
    run = store.start_run(day, "content", "daily:writing", 1)
    draft.update(run_id=run, review_policy_revision=settings["revision"])
    replace_draft(store, draft)
    store.finish_run(run, "completed", "生成新稿")
    monkeypatch.setattr("plugins.operations.operator_plan.steps", lambda *args: ())
    return store, policy, day, draft, settings


def idle(store, day, clock="11:00"):
    runtime.tick(Store(store.path), datetime.fromisoformat(f"{day}T{clock}:00+08:00"), scheduled=True)


def repairs(store):
    with store.connection() as db:
        return [r[0] for r in db.execute("SELECT state FROM runs WHERE stage='content_repair' ORDER BY rowid")]


def reject_text(store, draft, settings):
    draft.update(ready=False, state="needs_review", auto_revision_attempts=2,
                 quality={"pass": False, "issues": [{"code": "unsupported_fact", "message": "删除无依据的票价"}]})
    replace_draft(store, draft)
    automatic_review.evaluate(store, draft, settings)


@pytest.mark.parametrize(("passes_on", "states"), [
    (1, ["completed"]),
    (2, ["needs_attention", "completed"]),
    (None, ["needs_attention", "needs_attention"]),
])
def test_repair_exhausted_text_at_most_twice_and_only_schedule_passing_result(daily, monkeypatch, passes_on, states):
    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    calls = []

    def revise(session, store, policy, day, data):
        calls.append(data["review"]["issues"][0]["message"])
        return dict(data["draft"], body="路线开放时间为九点，请留意开放时间。" if len(calls) == 1 else "请留意现场公告。")

    def check(*args):
        if len(calls) == passes_on:
            return {"pass": True}
        return {"pass": False, "issues": [{"code": "unsupported_fact", "message": "核实开放时间"}]}

    monkeypatch.setattr(content_writer, "revise", revise)
    monkeypatch.setattr("plugins.operations.content.check_content", check)
    monkeypatch.setattr("plugins.operations.visual_review.for_content", lambda *args: good("visual"))
    idle(store, day, "07:00")
    assert not repairs(store)
    idle(store, day)
    assert calls == ["删除无依据的票价"]
    assert len(store.objects("content_release")) == int(passes_on == 1)
    idle(store, day, "11:05")
    idle(store, day, "11:10")
    assert calls == ["删除无依据的票价", "核实开放时间"][:len(states)]
    saved = content_release.manuscript(store, draft["id"])
    assert "请留意" in saved["body"]
    assert saved["automatic_review"]["approved"] is (passes_on is not None)
    assert saved["auto_revision_attempts"] == 2 + len(calls)
    assert repairs(store) == states
    assert len(store.objects("content_release")) == int(passes_on is not None)
    assert len(store.objects("daily_draft")) == len(store.objects("content")) == 1


@pytest.mark.parametrize("failure", ["cover", "image", "unavailable"])
def test_repair_cover_or_recheck_unavailable_image_after_quota_change(daily, monkeypatch, failure):
    from plugins.operations import designer_workflow, visual_review
    from tests.plugins.operations_support import approved_image

    store, policy, day, draft, settings = daily
    old = draft["asset_ids"][0]
    if failure == "cover":
        draft.update(asset_ids=[], cover_error="封面标题被截断", state="needs_material",
                     review_pending=True, ready=False, designer_applied_title=None)
        replace_draft(store, draft)
    problem = {"pass": None if failure == "unavailable" else False, "reason": "封面标题被截断"}
    monkeypatch.setattr(visual_review, "for_content", lambda *args: problem)
    automatic_review.evaluate(store, draft, settings)
    store.configure({**policy, "draft_goal": 2}, 1)
    calls = []

    def design(store, kind, identity, revision, title, **options):
        calls.append(options["feedback"])
        return {"kind": kind, "origin_id": identity, "version": 2, "revision": revision, "id": "replacement",
                "asset_id": approved_image(store, "修复封面.png"), "state": "completed"}

    monkeypatch.setattr(designer_workflow, "candidate", design)
    monkeypatch.setattr(visual_review, "for_content", lambda *args: good("visual"))
    idle(store, day)
    idle(store, day, "11:05")
    saved = content_release.manuscript(store, draft["id"])
    assert repairs(store) == ["completed"]
    assert (saved["asset_ids"][0] == old) is (failure == "unavailable")
    assert len(calls) == int(failure != "unavailable")
    if calls:
        assert "封面标题被截断" in str(calls[0])
    assert saved["automatic_review"]["operating_version"] == 2
    assert store.objects("content_release")[0]["reviewer"] == "automatic"


@pytest.mark.parametrize("change", ["hold", "style", "during", "manual", "tomorrow"])
def test_repair_respects_authority_and_does_not_overwrite_late_hold(daily, monkeypatch, change):
    from datetime import date, timedelta

    store, policy, day, draft, settings = daily
    reject_text(store, draft, settings)

    def hold():
        automatic_review.require_manual(store, draft["id"], {"content_revision": content_release.fingerprint(draft)})

    if change == "hold":
        hold()
    elif change == "style":
        store.configure({**policy, "style": "新要求"}, 1)
    elif change == "manual":
        configure(store, "manual")
    elif change == "tomorrow":
        day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()

    def revise(*args):
        assert change == "during"
        hold()
        return dict(args[-1]["draft"], body="不应保存的正文")

    monkeypatch.setattr(content_writer, "revise", revise)
    idle(store, day)
    assert len(repairs(store)) == int(change == "during")
    assert content_release.manuscript(store, draft["id"])["body"] == draft["body"]
    assert not store.objects("content_release")


@pytest.mark.parametrize("after_first", [False, True])
def test_pending_repair_can_be_cancelled_without_changing_the_draft(daily, monkeypatch, after_first):
    from plugins.operations.upcoming import cancel, upcoming

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    when = datetime.fromisoformat(f"{day}T11:00:00+08:00")
    step = next(row for row in upcoming(store, when)["steps"] if row["stage"] == "content_repair")
    assert draft["title"] in step["intent"]
    if after_first:
        monkeypatch.setattr(content_writer, "revise", lambda *args: args[-1]["draft"])
        idle(store, day)
        second = next(row for row in upcoming(store, when)["steps"] if row["stage"] == "content_repair")
        assert second["slot"] != step["slot"]
        with pytest.raises(ValueError, match="无法取消"):
            cancel(store, {**step, "version": 1}, when)
        step = second
    cancel(store, {**step, "version": 1}, when)
    idle(store, day, "11:05")
    assert repairs(store) == (["needs_attention", "cancelled"] if after_first else ["cancelled"])
    assert content_release.manuscript(store, draft["id"])["auto_revision_attempts"] == 2 + int(after_first)


@pytest.mark.parametrize("reason", ["release", "action", "unknown_cover", "edited", "original_manual_run"])
def test_protected_work_never_enters_the_repair_queue(daily, reason):
    from plugins.operations.store import encoded

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    if reason == "release":
        store.put("content_release", {"content_id": draft["id"], "state": "cancelled"}, "content-release:" + draft["id"])
    elif reason == "unknown_cover":
        store.put("designer_cover_job", {"origin_id": draft["id"], "state": "unknown", "charged": True})
    elif reason == "edited":
        updated = content_release.manuscript(store, draft["id"])
        replace_draft(store, {**updated, "body": "审核后刚编辑的正文"})
    else:
        with store.connection() as db:
            if reason == "action":
                db.execute("INSERT INTO actions(id,day,version,kind,target,state,data,result,created) "
                           "VALUES ('a',?,1,'publish','target','published',?,'{}',?)",
                           (day, encoded({"content": draft}), day))
            else:
                db.execute("UPDATE runs SET slot='manual:request' WHERE id=?", (draft["run_id"],))
    idle(store, day)
    assert not repairs(store)


@pytest.mark.parametrize("scenario", ["late_hold", "success", "retry"])
def test_real_cover_job_receives_feedback_and_rechecks_authority_before_applying(daily, monkeypatch, scenario):
    from plugins.operations import designer_render, designer_workflow, visual_review
    from tests.plugins.operations_support import approved_image, passing_cover_review

    store, _, day, draft, settings = daily
    previous = draft["asset_ids"][0]
    monkeypatch.setattr(visual_review, "for_content", lambda *args: {"pass": False, "reason": "文字过小"})
    automatic_review.evaluate(store, draft, settings)
    monkeypatch.setattr(visual_review, "for_content", lambda *args: good("visual"))
    seen = []

    def step(owner, job, phase, brief, image=None):
        if phase == "design":
            seen.append(brief["review"]["reason"])
            if scenario == "retry" and len(seen) == 1:
                raise ValueError("设计暂时不可用")
            return {"design": {"title": brief["title"]}, "panel": "bottom", "reason": "增大标题字号"}
        if scenario == "late_hold":
            automatic_review.require_manual(owner, draft["id"], {"content_revision": content_release.fingerprint(draft)})
        return {"review": passing_cover_review()}

    monkeypatch.setattr(designer_workflow, "model_step", step)
    monkeypatch.setattr(designer_render, "render", lambda owner, job: approved_image(owner))
    idle(store, day)
    assert seen == ["文字过小"]
    idle(store, day, "11:05")
    assert seen == ["文字过小"] * (2 if scenario == "retry" else 1)
    saved = content_release.manuscript(store, draft["id"])
    assert (saved["asset_ids"][0] == previous) is (scenario == "late_hold")
    expected = ["needs_attention"] if scenario == "retry" else []
    assert repairs(store) == expected + ["needs_attention" if scenario == "late_hold" else "completed"]
    assert len(store.objects("content_release")) == int(scenario != "late_hold")
