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


def test_revision_sends_only_attached_assets_even_with_large_library(daily, monkeypatch):
    from plugins.operations import visual_review

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    for index in range(100):
        store.put("asset", {"authorized": True, "name": "历史封面", "cover_spec": {"body": "字" * 900}},
                  f"unrelated-{index}")
    seen = []

    def revise(session, store, policy, day, data):
        seen.append([a["id"] for a in data["assets"]])
        return dict(data["draft"], body="请确认当日开放时间。")

    monkeypatch.setattr(content_writer, "revise", revise)
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    idle(store, day)
    assert seen == [draft["asset_ids"]]
    assert repairs(store) == ["completed"]


@pytest.mark.parametrize("persistent", [False, True])
def test_technical_retry_is_bounded_and_does_not_spend_a_revision(daily, monkeypatch, persistent):
    from plugins.operations import visual_review
    from plugins.operations.model_errors import ModelServiceUnavailable

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    calls = []

    def revise(session, store, policy, day, data):
        calls.append(data["revision"])
        if persistent or len(calls) == 1:
            raise ModelServiceUnavailable("模型连接中断")
        return dict(data["draft"], body=f"第{len(calls)}稿，请确认开放时间。")

    monkeypatch.setattr(content_writer, "revise", revise)
    monkeypatch.setattr("plugins.operations.content.check_content",
                        lambda *_: {"pass": len(calls) == 3, "reason": "核实开放时间"})
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    for minute in ("11:00", "11:05", "11:10", "11:15"):
        idle(store, day, minute)
    assert len(calls) == (2 if persistent else 3)
    assert repairs(store) == ["needs_attention", "needs_attention"] + ([] if persistent else ["completed"])
    assert not any(a["state"] == "running" for a in store.objects("content_revision_attempt"))
    assert len(store.objects("content_release")) == int(not persistent)


def test_oversized_input_closes_attempt_and_bounds_retries(daily, monkeypatch):
    from plugins.operations import model_inputs

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    monkeypatch.setattr(model_inputs, "MAX_INPUT_CHARS", 10)
    for minute in ("11:00", "11:05", "11:10"):
        idle(store, day, minute)
    assert repairs(store) == ["needs_attention"] * 2
    assert [a["state"] for a in store.objects("content_revision_attempt")] == ["failed"] * 2
    assert not store.objects("content_release")


def test_legacy_design_keeps_matching_images_only_and_rechecks_new_cover(daily, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from plugins.operations import designer_render, visual_review
    from tests.plugins.operations_support import approved_image

    store, _, day, draft, settings = daily
    def asset(name, color):
        png = BytesIO()
        Image.new("RGB", (24, 32), color).save(png, "PNG")
        return store.add_asset(name, png.getvalue(), True)

    wrong = asset("旧促销.png", "blue")
    keep = approved_image(store, "路线.png")
    draft["asset_ids"] += [wrong, keep]
    replace_draft(store, draft)
    seen = []

    def review(store, value):
        seen.append(value["asset_ids"])
        if len(seen) == 1:
            return {"pass": False, "issues": ["第2页促销图无关"], "unrelated_pages": [2]}
        return good("visual")

    monkeypatch.setattr(visual_review, "for_content", review)
    monkeypatch.setattr(designer_render, "render", lambda owner, job: asset("新封面.png", "red"))
    automatic_review.evaluate(store, draft, settings)
    idle(store, day)
    assert repairs(store) == ["completed"]
    assert seen[0] == draft["asset_ids"]
    assert seen[1][1:] == [keep] and seen[1][0] not in seen[0]
    assert store.objects("content_edit_history")[0]["content"]["asset_ids"] == seen[0]
    assert store.objects("designer_cover_job")[0]["cover_choice"] == "design_new"


def test_visual_advice_is_optional_but_unrelated_pages_block_approval(daily, monkeypatch):
    from plugins.operations import visual_review

    store, _, _, draft, _ = daily
    record = {"pages": [{"asset_id": draft["asset_ids"][0]}], "plan": {"pages": [{}]}}
    result = {"pass": True, "issues": [], "suggestions": ["可收紧留白"]}
    monkeypatch.setattr("plugins.operations.model.generate", lambda *a, **kw: dict(result))
    assert visual_review.inspect(store, record)["pass"] is True
    result["suggestions"] = ["标题被裁切"]
    assert visual_review.inspect(store, record)["pass"] is False
    result["suggestions"] = []
    result["unrelated_pages"] = [1]
    assert visual_review.inspect(store, record)["pass"] is False
    result["unrelated_pages"] = [2]
    assert visual_review.inspect(store, record)["pass"] is None


@pytest.mark.parametrize("legacy", [False, True])
def test_one_repair_checks_and_fixes_both_text_and_mismatched_pages(daily, monkeypatch, legacy):
    from io import BytesIO
    from PIL import Image
    from plugins.operations import content, designer_render, model
    from tests.plugins.test_operations_automatic_review import check_actual_content

    store, _, day, draft, settings = daily

    def image(color):
        png = BytesIO()
        Image.new("RGB", (32, 40), color).save(png, "PNG")
        return store.add_asset(color + ".png", png.getvalue(), True)

    wrong, keep, cover = map(image, ["blue", "green", "red"])
    draft["asset_ids"].extend([wrong, keep])
    checks, revisions, visuals = [], [], []

    def inspect(owner, policy, day, instruction, data, **kwargs):
        visuals.append(data)
        if len(visuals) == 1:
            return {"pass": False, "reason": "配图不符", "issues": ["第2页是促销图"], "unrelated_pages": [2]}
        return good("visual")

    def revise(*args):
        revisions.append(args[-1])
        return dict(args[-1]["draft"], body="开放时间请以现场通知为准。")

    def check(owner, policy, day, instruction, data):
        checks.append(data)
        return good("text")

    monkeypatch.setattr(model, "generate", inspect)
    monkeypatch.setattr(content, "check_content", check_actual_content)
    monkeypatch.setattr(content, "generate", check)
    monkeypatch.setattr(content_writer, "revise", revise)
    monkeypatch.setattr(designer_render, "render", lambda *_: cover)
    if legacy:
        # Reproduce a queued rejection from a worker which never inspected the pages.
        with monkeypatch.context() as old:
            old.setattr("plugins.operations.visual_review.for_content", lambda *_: {})
            reject_text(store, draft, settings)
    else:
        reject_text(store, draft, settings)
    saved = content_release.manuscript(store, draft["id"])
    if not legacy:
        assert saved["automatic_review"]["visual_feedback"]["unrelated_pages"] == [2]
    assert not saved["automatic_review"]["approved"]
    assert not store.objects("content_release")
    idle(store, day)
    updated = content_release.manuscript(store, draft["id"])
    assert repairs(store) == ["completed"]
    assert updated["asset_ids"] == [cover, keep]
    assert updated["body"] == "开放时间请以现场通知为准。"
    assert len(revisions) == len(checks) == 1
    assert revisions[0]["visual_feedback"]["unrelated_pages"] == [2]
    assert "删除无依据的票价" in str(checks[0]["previous_issues"])
    assert [item["image_count"] for item in visuals] == [3, 2]
    assert "第2页是促销图" in str(visuals[1]["previous_issues"])
    assert len(store.objects("content_release")) == 1


def test_combined_repair_does_not_save_partial_changes_on_cover_failure(daily, monkeypatch):
    from plugins.operations import designer_workflow, visual_review

    store, _, day, draft, settings = daily
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {"pass": False, "issues": ["标题被截断"]})
    monkeypatch.setattr(content_writer, "revise", lambda *args: dict(args[-1]["draft"], body="新的正文"))

    def fail(*args, **kwargs):
        raise ValueError("封面仍被裁切")

    monkeypatch.setattr(designer_workflow, "candidate", fail)
    reject_text(store, draft, settings)
    idle(store, day)
    assert content_release.manuscript(store, draft["id"])["body"] == draft["body"]
    assert repairs(store) == ["needs_attention"]
    assert not store.objects("content_release")


def test_recheck_interruption_only_repeats_the_check(daily, monkeypatch):
    from plugins.operations import visual_review
    from plugins.operations.model_errors import ModelServiceUnavailable

    store, _, day, draft, settings = daily
    reject_text(store, draft, settings)
    checks = []

    def check(*args):
        checks.append(args[4]["body"])
        if len(checks) == 1:
            raise ModelServiceUnavailable("复检中断")
        return good("text")

    monkeypatch.setattr(content_writer, "revise", lambda *args: dict(args[-1]["draft"], body="请核对开放时间。"))
    monkeypatch.setattr("plugins.operations.content.check_content", check)
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    idle(store, day)
    assert not store.objects("content_release")
    idle(store, day, "11:05")
    assert checks == ["请核对开放时间。"] * 2
    assert len(store.objects("content_revision_attempt")) == 1
    assert repairs(store) == ["needs_attention", "completed"]


@pytest.mark.parametrize("choice", [{"cover_choice": "maybe"}, {}])
def test_invalid_cover_choice_never_uses_original_and_gets_one_retry(daily, monkeypatch, choice):
    from plugins.operations import designer_workflow, visual_review
    from tests.plugins.operations_support import approved_image

    store, _, day, draft, settings = daily
    draft["asset_ids"].append(approved_image(store))
    replace_draft(store, draft)
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {"pass": False, "issues": ["标题被裁切"]})
    automatic_review.evaluate(store, draft, settings)
    monkeypatch.setattr(designer_workflow, "model_step", lambda *args: {
        **choice, "reason": "不确定", "design": {"title": draft["title"]}, "panel": "top"})
    for minute in ("11:00", "11:05", "11:10"):
        idle(store, day, minute)
    assert len(store.objects("repair_interruption")) == 2
    assert repairs(store) == ["needs_attention"] * 2
    assert content_release.manuscript(store, draft["id"])["asset_ids"] == draft["asset_ids"]
    assert not store.objects("content_release")


@pytest.mark.parametrize("failure,reject", [
    ("JSONDecodeError: Extra data: line 1 column 159 (char 158)", False),
    ("JSONDecodeError: Expecting value: line 1 column 1 (char 0)", True),
    ("ValueError: 封面设计未完成，未采用本轮摘要", False),
    ("ValueError: 封面设计回复格式无效，未采用本轮方案", True),
])
def test_design_decode_failure_renders_title_and_requires_image_review(daily, monkeypatch, failure, reject):
    from contextlib import contextmanager
    from plugins.operations import designer_render, visual_review
    from plugins.operations.model_errors import CoverPluginError
    from tests.plugins.operations_support import approved_image, passing_cover_review

    store, _, day, draft, settings = daily
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {"pass": False, "issues": ["封面需重做"]})
    automatic_review.evaluate(store, draft, settings)
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    calls = []

    @contextmanager
    def exchange(spec, source=None):
        calls.append(spec["phase"])
        if spec["phase"] == "design":
            raise CoverPluginError("[TOOL_ERROR] Tool execution failed: " + failure)
        review = passing_cover_review()
        if reject:
            review.update({"pass": False, "issues": ["标题被裁切"]})
        yield None, {"review": review}

    def render(owner, job):
        assert job["design"]["title"] == draft["title"] and not job["design"]["subtitle"]
        assert not job.get("background")
        return approved_image(owner)

    monkeypatch.setattr(designer_render, "exchange", exchange)
    monkeypatch.setattr(designer_render, "render", render)
    idle(store, day)
    assert calls == ["design", "review"]
    assert repairs(store) == ["needs_attention" if reject else "completed"]
    assert len(store.objects("content_release")) == int(not reject)
    if reject:
        assert content_release.manuscript(store, draft["id"])["asset_ids"] == draft["asset_ids"]


@pytest.mark.parametrize("first_failed", [False, True])
def test_redesign_after_split_words_survives_exhausted_design_turn(daily, monkeypatch, tmp_path, first_failed):
    from contextlib import contextmanager
    from PIL import Image
    from plugins.operations import designer_render, visual_review
    from plugins.operations.model_errors import CoverPluginError
    from tests.plugins.operations_support import passing_cover_review

    store, _, day, draft, settings = daily
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {"pass": False, "issues": ["封面需重做"]})
    automatic_review.evaluate(store, draft, settings)
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    designs, reviewed = [], []

    @contextmanager
    def exchange(spec, source=None):
        if spec["phase"] == "design":
            if first_failed or designs:
                raise CoverPluginError("[TOOL_ERROR] Tool execution failed: ValueError: 封面设计未完成，未采用本轮摘要")
            yield None, {"design": {"title": draft["title"], "template": "editorial"},
                         "panel": "bottom", "reason": "突出标题"}
        elif spec["phase"] == "template":
            designs.append(spec["design"])
            Image.new("RGB", (1080, 1440), (len(designs), 0, 0)).save(tmp_path / "cover.png")
            yield tmp_path, {}
        else:
            assert spec["phase"] == "review" and source
            reviewed.append(source)
            review = passing_cover_review()
            if len(reviewed) == 1:
                # The installed designer reports layout problems as legacy issues.
                review.pop("suggestions")
                review.update({"pass": False, "issues": ["标题断行割裂词义"]})
            yield None, {"review": review}

    monkeypatch.setattr(designer_render, "exchange", exchange)
    idle(store, day)
    assert repairs(store) == ["completed"], [j.get("error") for j in store.objects("designer_cover_job")]
    assert len(set(reviewed)) == len(designs) == 2
    assert designs[0].get("variant") != designs[1]["variant"]
    assert designs[1]["title"] == draft["title"]
    assert len(store.objects("content_release")) == 1
