"""Single-cover quality decisions using a simulated designer and real local receipts."""

from copy import deepcopy

import pytest

from plugins.operations import (
    content_release,
    designer_apply,
    designer_jobs,
    designer_workflow,
)
from plugins.operations.policy import local_day
from plugins.operations.store import Store
from tests.plugins.operations_support import install_test_designer


def evaluation(score, **fields):
    return {
        "pass": True,
        "issues": [],
        "reason": "文字可读",
        "scores": dict.fromkeys(
            ("readability", "layout", "relevance", "consistency"), score
        ),
        **fields,
    }


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    install_test_designer(monkeypatch)
    store = Store()
    version, policy = store.policy()
    policy.update(topic="设计", goal="帮助读者", enabled=True, image_mode="basic")
    policy["modules"]["content"] = True
    version = store.configure(policy, version)
    draft = {
        "title": "评估指南",
        "body": "先建立基线",
        "source_ids": [],
        "asset_ids": [],
        "day": local_day(policy),
        "version": version,
        "authorship": {
            "kind": "human_original",
            "declared": True,
            "draft_id": "writer",
        },
    }
    key = store.put("content", draft)
    body = {
        "kind": "content",
        "origin_id": key,
        "revision": content_release.fingerprint(draft),
        "version": version,
        "request_id": "preview",
        "mode": "ai",
        "title": draft["title"],
    }
    return store, body


def simulate(monkeypatch, reviews, fail_at=None):
    calls = []

    def step(store, job, phase, brief, image=None):
        n = len(job["rounds"])
        calls.append(phase)
        if (phase, n) == fail_at:
            raise ValueError("封面样式无效：template")
        if phase == "review":
            return {"review": deepcopy(reviews[n])}
        return {
            "design": {"template": "editorial", "title": brief["title"] + str(n)},
            "panel": "top" if n == 0 else "bottom",
            "reason": "模拟排版",
            "background_prompt": "",
        }

    monkeypatch.setattr(designer_workflow, "model_step", step)
    return calls


def test_old_plugin_minor_comments_do_not_reject_a_94_point_cover(
    scenario, monkeypatch
):
    store, body = scenario
    issues = [
        "中部纵向留白偏大，主标题与底部步骤条之间略显空",
        "底部三个步骤条整体偏左，右侧空间较多，版面重心略偏左上，但可由右上圆环装饰部分平衡",
    ]
    review = {
        "pass": False,
        "issues": issues,
        "reason": "文字完整可读、无裁切",
        "scores": {"readability": 96, "layout": 88, "relevance": 97, "consistency": 95},
    }
    calls = simulate(monkeypatch, [review])
    job = designer_jobs.start(store, body, synchronous=True)
    assert job["state"] == "completed" and calls == ["design", "review"]
    result = job["rounds"][0]["review"]
    assert result["score"] == 94 and result["pass"] and result["issues"] == []
    assert result["suggestions"] == issues
    assert (
        designer_jobs.start(store, body, synchronous=True)["asset_id"]
        == job["asset_id"]
    )
    memory = store.workspace
    from plugins.operations.operator_memory import records

    with memory.connection() as db:
        experiences = records(db, store.scope["business_id"], "experience")
    assert len(experiences) == 1 and experiences[0]["status"] == "observing"
    assert (
        experiences[0]["assets"] == [job["asset_id"]]
        and "留白" in experiences[0]["statement"]
    )


@pytest.mark.parametrize(
    "scores,selected",
    [
        ([90], 1),
        ([80, 86], 2),
        ([89, 82], 1),
        ([88, 88], 1),
        ([77, 85, 70], 2),
        ([75, 72, 91], 3),
    ],
)
def test_boundaries_keep_best_eligible_round(scenario, monkeypatch, scores, selected):
    store, body = scenario
    calls = simulate(monkeypatch, [evaluation(s) for s in scores])
    job = designer_jobs.start(store, body, synchronous=True)
    assert job["state"] == "completed" and calls == ["design", "review"] * len(scores)
    assert job["selected_round"] == selected
    assert job["asset_id"] == job["rounds"][selected - 1]["asset_id"]
    assert job["design"] == job["rounds"][selected - 1]["design"]
    assert not store.objects("content_release")


@pytest.mark.parametrize("phase", ["design", "review"])
def test_failed_polish_applies_first_review_to_its_own_image(
    scenario, monkeypatch, phase
):
    store, body = scenario
    simulate(monkeypatch, [evaluation(86)], fail_at=(phase, 1))
    policy = store.policy()[1]
    draft = content_release.manuscript(store, body["origin_id"])
    result = designer_apply.automatic(store, draft, policy, body["version"])
    job = designer_jobs.status(store, result["designer_background_job"])
    assert job["selected_round"] == 1 and job["panel"] == "top"
    assert result["asset_ids"] == [job["rounds"][0]["asset_id"]]
    assert job["selection_reason"]
    assert store.objects("automatic_visual_review")[0]["result"]["score"] == 86
    assert not store.objects("content_release")


@pytest.mark.parametrize(
    "issue", ["标题被裁切", "事实错误", "存在侵权风险", "留白偏大且标题被遮挡"]
)
def test_high_scores_cannot_override_blockers(scenario, monkeypatch, issue):
    store, body = scenario
    calls = simulate(monkeypatch, [evaluation(99, issues=[issue])])
    draft = content_release.manuscript(store, body["origin_id"])
    with pytest.raises(ValueError, match="拦截"):
        designer_apply.automatic(store, draft, store.policy()[1], body["version"])
    assert calls == ["design", "review"]
    (job,) = store.objects(designer_jobs.KIND)
    assert job["state"] == "failed" and job["rounds"][0]["review"]["blocked"]
    with pytest.raises(ValueError, match="拦截"):
        designer_apply.apply(
            store, job["id"], {**body, "candidate_asset": job["asset_id"]}
        )
    assert not store.objects("content")[0]["asset_ids"]
    assert not store.objects("automatic_visual_review")


@pytest.mark.parametrize(
    "invalid", [None, True, 101, -1, "99", float("nan"), float("inf")]
)
def test_incomplete_or_invalid_score_never_qualifies(invalid):
    from plugins.operations.cover_assessment import assess

    raw = evaluation(98)
    raw["scores"]["layout"] = invalid
    with pytest.raises(ValueError, match="评分"):
        assess(raw)


def test_bundled_review_distinguishes_minor_notes_from_blockers(tmp_path, monkeypatch):
    import json
    from importlib import import_module
    from plugins.operations.cover_assessment import assess

    plugin = import_module("plugins.cover-designer.review")
    raw = evaluation(92, suggestions=["标题上下间距可以略微缩小"])

    def respond(path, instruction, prompt, *, thumbnail):
        assert thumbnail
        return json.dumps(raw), {"total_tokens": 100}

    monkeypatch.setattr(plugin, "vision_choice", respond)
    receipt = plugin.review(tmp_path, {"brief": {"title": "案例"}})
    assert receipt["usage"] == {"total_tokens": 100}
    assert assess(receipt["review"])["decision"] == "accept"
    raw["issues"] = ["正文与图中数值不一致"]
    assert assess(plugin.review(tmp_path, {"brief": {}})["review"])["blocked"]
    raw.update(issues=[], suggestions=["文字被裁切"])
    assert assess(plugin.review(tmp_path, {"brief": {}})["review"])["blocked"]


def test_regression_and_replay_use_matching_visual_evidence(scenario, monkeypatch):
    from plugins.operations import visual_review

    store, body = scenario
    reviews = [evaluation(88, suggestions=["底部留白可以更少"]), evaluation(81)]
    calls = simulate(monkeypatch, reviews)
    version, policy = store.policy()
    draft = content_release.manuscript(store, body["origin_id"])
    result = designer_apply.automatic(store, draft, policy, version)
    job = designer_jobs.status(store, result["designer_background_job"])
    assert result["asset_ids"] == [job["rounds"][0]["asset_id"]]
    assert visual_review.for_content(store, result)["score"] == 88
    assert designer_apply.automatic(store, result, policy, version) == result
    assert len(calls) == 4 and not store.objects("content_release")


def test_no_unscored_pass_and_no_unreviewed_template_after_failed_review(
    scenario, monkeypatch
):
    store, body = scenario
    simulate(monkeypatch, [{"pass": True, "issues": [], "suggestions": []}])
    with pytest.raises(ValueError, match="评分"):
        designer_apply.automatic(
            store,
            content_release.manuscript(store, body["origin_id"]),
            store.policy()[1],
            body["version"],
        )
    assert not store.objects("content")[0]["asset_ids"]


def test_previous_caption_problem_revises_then_accepts_minor_layout(
    scenario, monkeypatch
):
    store, body = scenario
    first = evaluation(91, **{"pass": False, "issues": ["底部标签语义略含混"]})
    second = evaluation(
        94, **{"pass": False, "issues": ["中部纵向留白偏大", "版面重心略偏左上"]}
    )
    calls = simulate(monkeypatch, [first, second], fail_at=("design", 2))
    job = designer_jobs.start(store, body, synchronous=True)
    assert calls == ["design", "review", "design", "review"]
    assert job["state"] == "completed" and job["selected_round"] == 2


def test_polishing_reuses_art_and_preserves_publishing_threshold(scenario, monkeypatch):
    from plugins.operations import designer_render, review_scores, template_fallback
    from tests.plugins.test_operations_designer import image

    store, body = scenario
    monkeypatch.setattr(template_fallback, "no_image_model", lambda: False)
    backgrounds = []

    def draw(owner, prompt):
        backgrounds.append(prompt)
        return owner.add_asset("background.png", image(), True)

    monkeypatch.setattr(designer_render, "generate_background", draw)

    def step(owner, job, phase, brief, image=None):
        index = len(job["rounds"])
        if phase == "review":
            return {"review": evaluation([85, 82][index], suggestions=["微调间距"])}
        if index:
            assert brief["image_model"] is False
            assert brief["review"]["decision"] == "polish"
        return {
            "design": {"title": str(index), "template": "editorial"},
            "panel": "top",
            "reason": "排版",
            "background_prompt": "底图",
        }

    monkeypatch.setattr(designer_workflow, "model_step", step)
    job = designer_jobs.start(store, body, synchronous=True)
    assert job["state"] == "completed" and job["selected_round"] == 1
    assert backgrounds == ["底图"] and job["image_calls"] == 1
    text = {
        "pass": True,
        "issues": [],
        "scores": dict.fromkeys(review_scores.TEXT, 100),
    }
    accepted, _, _ = review_scores.decide(
        {"mode": "score", "threshold": 90}, text, job["rounds"][0]["review"]
    )
    assert not accepted


def test_revoked_earlier_image_is_not_used_after_polish_failure(scenario, monkeypatch):
    store, body = scenario
    simulate(monkeypatch, [evaluation(86)])
    original = designer_workflow.model_step

    def revoke(owner, job, phase, brief, image=None):
        if phase == "design" and job["rounds"]:
            with owner.connection() as db:
                db.execute(
                    "UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?",
                    (job["rounds"][0]["asset_id"],),
                )
            raise ValueError("设计不可用")
        return original(owner, job, phase, brief, image)

    monkeypatch.setattr(designer_workflow, "model_step", revoke)
    with pytest.raises(ValueError, match="撤回"):
        designer_apply.automatic(
            store,
            content_release.manuscript(store, body["origin_id"]),
            store.policy()[1],
            body["version"],
        )
    assert not store.objects("content")[0]["asset_ids"]


def test_all_rounds_below_threshold_never_select_a_candidate(scenario, monkeypatch):
    store, body = scenario
    calls = simulate(monkeypatch, [evaluation(79), evaluation(78), evaluation(79.99)])
    job = designer_jobs.start(store, body, synchronous=True)
    assert calls == ["design", "review"] * 3
    assert job["state"] == "failed" and not job.get("selected_round")
    assert all(not r["review"]["pass"] for r in job["rounds"])
    assert not store.objects("content_release")


def test_polish_with_blocker_does_not_replace_safe_version(scenario, monkeypatch):
    store, body = scenario
    calls = simulate(
        monkeypatch, [evaluation(86), evaluation(99, issues=["标题被裁切"])]
    )
    draft = content_release.manuscript(store, body["origin_id"])
    result = designer_apply.automatic(store, draft, store.policy()[1], body["version"])
    job = designer_jobs.status(store, result["designer_background_job"])
    assert calls == ["design", "review"] * 2
    assert job["selected_round"] == 1 and job["rounds"][1]["review"]["blocked"]
    assert result["asset_ids"] == [job["rounds"][0]["asset_id"]]
    assert store.objects("automatic_visual_review")[0]["result"]["score"] == 86


def test_repeated_unresolved_legacy_issue_stops_early(scenario, monkeypatch):
    store, body = scenario
    issue = evaluation(94, **{"pass": False, "issues": ["标签语义含混"]})
    calls = simulate(monkeypatch, [issue, issue])
    job = designer_jobs.start(store, body, synchronous=True)
    assert calls == ["design", "review"] * 2
    assert job["state"] == "failed" and "同一问题" in job["error"]
