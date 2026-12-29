"""Review is bound to a manuscript. Model failures never become editorial advice."""
import pytest

from plugins.operations import automatic_review, content_library, content_release, visual_review
from plugins.operations.model_errors import ModelOutputError
from tests.plugins.test_operations_automatic_review import good, replace_draft
from tests.plugins.test_operations_content_repair import daily as daily_fixture

daily = daily_fixture


def test_broken_vision_has_a_stage_and_is_not_a_rejection(daily, monkeypatch):
    store, _, _, draft, settings = daily
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {
        "pass": None, "technical": True, "reason": "格式异常", "attempts": 2})
    decision = automatic_review.evaluate(store, draft, settings)
    assert not decision["approved"]
    assert decision["stage"] == "visual" and decision["outcome"] == "incomplete"
    assert decision["attempts"] == 2
    listing = content_library.listing(store, filter="drafts", compact=True)
    assert listing["review_counts"]["incomplete"] == 1
    with store.connection() as db:
        assert content_release.load(db, draft["id"]) is None


def test_cover_and_text_failures_differ(daily):
    store, _, _, draft, settings = daily
    draft.update(cover_error="标题断词", review_pending=True, designer_applied_title=None)
    replace_draft(store, draft)
    decision = automatic_review.evaluate(store, draft, settings)
    assert decision["stage"] == "cover" and decision["outcome"] == "revise"
    failed = automatic_review.evaluate(store, draft, settings, failure=ModelOutputError("检查格式异常"))
    assert failed["outcome"] == "incomplete" and not failed["approved"]


def test_visual_correction_is_bounded_and_keeps_blockers(daily, monkeypatch):
    store, policy, day, _, _ = daily
    from plugins.operations.review_quality import verified_visual
    calls = []
    def request(note):
        calls.append(note)
        if len(calls) == 1:
            raise ModelOutputError("无效 JSON")
        return good("visual")
    assert verified_visual(store, policy, day, "visual", request, lambda v: visual_review.checked_review(v, 1))["pass"]
    assert len(calls) == 2 and calls[-1]
    calls.clear()
    def conflict(note):
        calls.append(note)
        if not note:
            return {"pass": False, "issues": ["留白略多"], "reason": "非阻断建议"}
        return {"pass": True, "issues": [], "suggestions": ["留白略多"]}
    assert verified_visual(store, policy, day, "visual", conflict, lambda v: visual_review.checked_review(v, 1))["pass"]
    assert len(calls) == 2
    def cropped(note):
        assert not note
        return {"pass": False, "issues": ["标题裁切，留白略多"], "reason": "非阻断建议"}
    assert not verified_visual(store, policy, day, "visual", cropped, lambda v: visual_review.checked_review(v, 1))["pass"]



def test_only_complete_numbered_lists_use_the_grid():
    from plugins.operations.cover_lists import compatible, headings
    body = "1. 范围：逐项核对\n2. 时间\n3. 价格\n4. 限制"
    assert headings("四项注意事项", body) == ["范围", "时间", "价格", "限制"]
    assert headings("六项注意事项", body) == []
    old = {"title": "核对四项", "keywords": ["时间", "价格", "限制"]}
    assert not compatible(old, 3)
    assert compatible({**old, "subtitle": "节选 3 项"}, 3)


def test_preflight_saves_the_text_before_cover_generation(daily, monkeypatch):
    from plugins.operations import content, content_recovery, designer_apply
    store, policy, day, draft, settings = daily
    draft.update(title="所有门票都涨价", body="下个月所有门票都涨价100元。", asset_ids=[],
                 auto_revision_attempts=2, designer_applied_title=None, review_pending=True, visual_required=False)
    replace_draft(store, draft)
    monkeypatch.setattr(content, "check_content", lambda *args: {
        "pass": False, "issues": [{"code": "unsupported_fact", "quote": "100元"}], "reason": "没有价格依据"})
    monkeypatch.setattr(designer_apply, "automatic", lambda *args, **kwargs: pytest.fail("不应调用封面插件"))
    outcome = content_recovery.review(store, policy, day, 1, draft, store.objects("source"), None)
    assert not outcome["ready"]
    current = content_release.manuscript(store, draft["id"])
    decision = automatic_review.evaluate(store, current, settings)
    assert not decision["approved"] and decision["stage"] == "text" and decision["outcome"] == "revise"
    assert current["quality"]["preflight"]


def test_learn_only_verified_corrections_in_the_same_scope(daily):
    from plugins.operations.fact_checks import lessons
    store, *_ = daily
    for key in ("a", "b"):
        store.put("content", {"writing_skill": {"scope": "one"}, "automatic_review": {"approved": True}}, key)
        store.put("content_revision_attempt", {"content_id": key, "state": "completed",
                  "review": {"issues": [{"code": "unsupported_fact", "message": "未审核的模型文字"}]}})
        if key == "a":
            assert not lessons(store, "one")
    learned = lessons(store, "one")
    assert len(learned) == 1 and "证据不足" in learned[0] and "未审核的模型文字" not in learned[0]
    assert not lessons(store, "two")
    from plugins.operations.training import memory, book
    workbook = dict(book.empty(), portable="example")
    for action in ({"decision": "pause", "paused": True}, {"decision": "pause", "paused": False},
                   {"decision": "clear", "confirm": True}):
        memory.manage(workbook, action)
        with store.connection() as db:
            book.save(db, workbook, {"key": "one"})
        assert bool(lessons(store, "one")) == (action.get("paused") is False)


def test_report_and_filtered_list_count_a_rechecked_draft_once(daily, monkeypatch):
    from plugins.operations import review_reporting
    from plugins.operations.run_scope import ReportScope
    store, _, day, draft, settings = daily
    monkeypatch.setattr(visual_review, "for_content", lambda *_: {"pass": None, "technical": True, "reason": "格式异常"})
    automatic_review.evaluate(store, draft, settings)
    assert len(content_library.listing(store, filter="drafts", status="incomplete", compact=True)["content"]) == 1
    monkeypatch.setattr(visual_review, "for_content", lambda *_: good("visual"))
    current = content_release.manuscript(store, draft["id"])
    assert automatic_review.evaluate(store, current, settings, recheck=True)["approved"]
    assert not content_library.listing(store, filter="drafts", status="incomplete", compact=True)["content"]
    report = "".join(review_reporting.summary(ReportScope(store, day)))
    assert "首次自动审核通过 0/1" in report and "当前自动通过 1/1" in report
    assert "发生过检查中断 1 篇" in report


def test_cover_retry_reuses_the_original_pixels(daily, monkeypatch):
    from plugins.operations import designer_workflow
    from plugins.operations.content_recovery import mark_missing
    store, _, _, draft, _ = daily
    draft.update(asset_ids=[], designer_applied_title=None)
    replace_draft(store, draft)
    calls = []

    def step(owner, job, phase, brief, image=None):
        calls.append(phase)
        if phase == "design":
            return {"design": {"title": draft["title"], "template": "editorial"}, "reason": "使用原题", "panel": "top"}
        if len(calls) < 4:
            raise ModelOutputError("无效 JSON")
        return {"review": good("visual", 95)}

    monkeypatch.setattr(designer_workflow, "model_step", step)
    args = (store, "content", draft["id"], content_release.fingerprint(draft), draft["title"])
    with pytest.raises(ModelOutputError):
        designer_workflow.candidate(*args, purpose="bad-format", automatic=True)
    mark_missing(store, draft, "视觉检查不可用", technical=True)
    result = designer_workflow.candidate(*args, purpose="retry", automatic=True, feedback={"reason": "重查"},
                                         manuscript_body=draft["body"])
    assert result["state"] == "completed" and result["rechecked_job"]
    assert calls == ["design", "review", "review", "review"]


def test_template_penalty_requires_two_different_manuscripts_and_excludes_outages(daily):
    from plugins.operations.cover_lists import discouraged
    store, *_ = daily
    for key, passed in (("first", False), ("second", None), ("third", False)):
        store.put("content", {"writing_skill": {"scope": "one"}}, key)
        row = {"design": {"template": "checklist"}, "review": {"pass": passed}}
        store.put("designer_cover_job", {"origin_id": key, "state": "failed", "automatic": True, "rounds": [row, row]})
        if key == "second":
            assert not discouraged(store, "one")
    assert discouraged(store, "one") == ["checklist"]
    assert not discouraged(store, "two")


def test_publication_tracking_never_overwrites_the_review_or_resends(daily):
    from plugins.operations import review_queue
    from plugins.operations.store import encoded
    store, _, day, draft, _ = daily
    with store.connection() as db:
        for key, state in (("confirmed", "confirmed"), ("open", "submitted"), ("maybe", "unknown")):
            db.execute("INSERT INTO actions VALUES (?,?,1,?,?,?,?,?,?)",
                       (key, day, "publish", key, state, encoded({"release_revision": 1, "content": draft}), "{}", day))
            if state != "confirmed":
                review_queue.schedule(db, key, {"state": state}, initial=True)
    rows = {row["id"]: row for row in content_library.listing(store, filter="published", compact=True)["actions"]}
    assert len(rows) == 3 and all(row["review_outcome"] == "approved" for row in rows.values())
    assert rows["confirmed"]["publication_state"] == "confirmed" and "tracking" not in rows["confirmed"]
    assert rows["open"]["tracking"]["next_check_at"] and rows["maybe"]["tracking"]["state"] == "active"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
