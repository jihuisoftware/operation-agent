"""Manual article scores guide a later writing session, never publication decisions."""
import json

import pytest

from plugins.operations import content, model, writing_learning, writing_preferences as prefs
from plugins.operations.store import Store
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.operations_support import editorial_outline, mock_writing_session
from tests.plugins.test_operations_content_writer import draft, response, setup
from tests.plugins.test_operations_writing_scenes import bind


def submit(store, key, score, **extra):
    catalog = prefs.catalog(store, "xiaohongshu", key)
    article = next(item for item in catalog["articles"] if item["id"] == key)
    return prefs.update(store, {"platform": "xiaohongshu", "stamp": catalog["stamp"],
                                "article": key, "text_key": article["text_key"],
                                "content_revision": article["revision"], "action": "score",
                                "score": score, **extra})


def test_score_is_independent_of_examples_review_and_other_accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    bind(store, "one")
    key = store.put("content", {"title": "文章", "body": "测试正文", "state": "needs_review"})
    initial = prefs.catalog(store, "xiaohongshu")
    item = initial["articles"][0]
    saved = prefs.update(store, {**initial, "article": key, "text_key": item["text_key"],
                                 "action": "feedback", "rating": "reference"})
    rated = submit(store, key, 5, tags=["natural"], note="保留这种口吻")
    assert rated["stamp"] != saved["stamp"]
    assert rated["feedback"] == saved["feedback"]
    assert rated["revision"] == saved["revision"] and rated["values"] == saved["values"]
    assert rated["score_summary"]["average"] == 5
    assert Store().objects("content")[0]["state"] == "needs_review"
    assert prefs.catalog(Store(), "xiaohongshu")["scores"][key]["note"] == "保留这种口吻"
    assert prefs.catalog(store, "zhihu")["scores"] == {}
    bind(store, "two")
    assert not prefs.catalog(store, "xiaohongshu")["scores"]
    bind(store, "one")
    assert submit(store, key, 2, tags=["generic"])["score_summary"]["count"] == 1
    assert submit(store, key, None)["scores"] == {}
    assert not store.objects("writing_outline")


def test_manual_scores_reach_next_plan_and_draft_without_extra_model_calls(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    turns = []

    def provider(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        turns.append(data)
        if data["writing_stage"] == "writing_outline":
            return response({**editorial_outline(data), "rating_lesson": "开头先说限制，再给一个具体步骤。"})
        return response(draft("一篇没有公开授权的旧稿正文。"))

    mock_writing_session(monkeypatch, provider)
    first = content.produce_content(store, policy, day, 1)
    key = first["content_id"]
    assert not store.objects("content")[0]["writing_skill"].get("rating_lesson")
    rated = submit(store, key, 2, tags=["generic"], note="希望多写操作细节")
    assert len(turns) == 2
    second = content.produce_content(store, policy, day, 1)
    assert second["content_id"] != key and len(turns) == 4
    evidence = turns[2]["article_scores"]
    assert evidence[0]["评分"] == 2 and evidence[0]["评语"] == "希望多写操作细节"
    assert "旧稿正文" not in str(evidence) and "rating_lesson" in turns[2]["stage_instruction"]
    assert turns[3]["outline"]["rating_lesson"] == "开头先说限制，再给一个具体步骤。"
    saved = next(row for row in store.objects("content") if row["id"] == second["content_id"])
    assert saved["writing_skill"]["rating_lesson"] == turns[3]["outline"]["rating_lesson"]
    assert "希望多写操作细节" not in str(saved)
    assert content.produce_content(store, policy, day, 1)["content_id"] == second["content_id"]
    assert len(turns) == 4
    observed = []
    monkeypatch.setattr(model, "generate", lambda *args, **kwargs: observed.append(args[4]) or
                        {"title": "试写", "body": "新的例子"})
    writing_learning.generate(store, {**rated, "mode": "preview", "seed": "测试"})
    assert observed[0]["article_scores"] == evidence


def test_score_rejects_stale_and_invalid_input_and_forgets_changed_text(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    key = store.put("content", {"title": "原题", "body": "原文"})
    for score in (True, "5", -1, 0, 6, 1.5):
        with pytest.raises(ValueError):
            submit(store, key, score)
    for extra in ({"tags": ["oops"]}, {"tags": ["natural", "natural"]},
                  {"note": "超"*161}, {"note": "密码：private"}):
        with pytest.raises(ValueError):
            submit(store, key, 3, **extra)
    before = prefs.catalog(store, "xiaohongshu")
    item = before["articles"][0]
    submit(store, key, 4)
    stale = {**before, "action": "score", "article": key, "text_key": item["text_key"],
             "content_revision": item["revision"], "score": 1}
    with pytest.raises(DraftConflict):
        prefs.update(store, stale)
    latest = prefs.catalog(store, "xiaohongshu")
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.body','新正文') WHERE id=?", (key,))
    with pytest.raises(DraftConflict):
        prefs.update(store, {**stale, "stamp": latest["stamp"]})
    assert prefs.catalog(store, "xiaohongshu")["scores"] == {}
    submit(store, key, 3)
    with store.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_content' WHERE id=?", (key,))
    assert prefs.catalog(store, "xiaohongshu")["score_summary"]["count"] == 0


def test_scores_use_current_scene_and_limit_feedback_not_user_history(tmp_path, monkeypatch):
    from plugins.operations.writing_style import AUTO

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    policy = store.policy()[1]
    anatomy = {"body": "一段正文。\n另起一段。", "analysis_context": {"private": "仅限原稿"}}
    first = store.put("content", {**anatomy, "title": "今天带小狗散步", "writing_skill": {"scene": "日常记录"}})
    submit(store, first, 5, tags=["specific"])
    for index in range(13):
        key = store.put("content", {"title": f"做饭教程 {index}", "body": "准备一只锅。"})
        submit(store, key, 2, tags=["slow"])
    totals = prefs.catalog(store, "xiaohongshu")["score_summary"]
    assert totals["count"] == 14 and totals["change"] == [{"label": "铺垫太长", "count": 13}]
    skill, _, selected = prefs.writing_inputs(store, policy, "xiaohongshu", "今天的小事")
    assert skill["automatic_scene"] and len(selected) == totals["sample_size"]
    assert selected[0] == {"评分": 5, "场景": "日常记录", "字数": len(anatomy["body"]),
                           "保留": ["细节具体"], "改进": []}
    current = prefs.catalog(store, "xiaohongshu")
    assert current["values"]["scene"] == AUTO
    prefs.update(store, {**current, "action": "save", "values": {**current["values"], "scene": "日常记录"}})
    assert prefs.writing_inputs(store, policy, "xiaohongshu", "做饭教程")[2] == selected[:1]


def test_invalid_takeaway_falls_back_to_scores_without_claiming_a_lesson(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    key = store.put("content", {"title": "旧稿", "body": "原文"})
    submit(store, key, 1, tags=["slow"])
    turns = []

    def provider(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        turns.append(data)
        if data["writing_stage"] == "writing_outline":
            return response({**editorial_outline(data), "rating_lesson": "https://private.example/"})
        return response(draft())

    mock_writing_session(monkeypatch, provider)
    content.produce_content(store, policy, day, 1)
    assert "rating_lesson" not in turns[1]["outline"]
    assert turns[1]["article_scores"][0]["改进"] == ["铺垫太长"]
    generated = next(row for row in store.objects("content") if row["id"] != key)
    assert generated["writing_skill"]["rating_count"] == 1
    assert not generated["writing_skill"]["rating_lesson"]
    assert "rating_count" not in prefs.instructions(generated["writing_skill"])


def test_score_api_and_style_suggestion_use_scoped_evidence(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server as ws

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    path = "/api/plugins/operations/writing-preferences"
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    key = store.put("content", {"title": "旧稿不应被复制", "body": "旧稿全文不应放进评分", "state": "needs_review"})
    calls = []

    def suggest(_store, policy, day, instruction, data, **options):
        calls.append(data)
        return {"values": data["当前偏好"], "reason": "保留具体细节"}

    monkeypatch.setattr(model, "generate", suggest)
    with TestClient(ws.app) as client:
        client.headers[ws._SESSION_HEADER_NAME] = ws._SESSION_TOKEN
        data = client.get(path, params={**scope, "article": key}).json()
        item = data["articles"][0]
        body = {"platform": data["platform"], "stamp": data["stamp"], "action": "score", "article": key,
                "score": 5, "note": "例子很贴切", "tags": ["specific"], "text_key": item["text_key"],
                "single": True, "content_revision": item["revision"]}
        result = client.put(path, params=scope, json=body)
        assert result.status_code == 200, result.text
        assert result.json()["scores"][key]["score"] == 5
        assert client.put(path, params=scope, json=body).status_code == 409
        assert not calls
        request = {"mode": "suggest", "values": data["values"], "stamp": result.json()["stamp"],
                   "platform": "xiaohongshu"}
        recommendation = client.post(path + "/generate", params=scope, json=request)
        assert recommendation.status_code == 200, recommendation.text
        assert recommendation.json()["basis"]["文章评分"] == 1
        assert calls[0]["文章评分"][0]["保留"] == ["细节具体"]
        assert "不应" not in str(calls[0]["文章评分"])
