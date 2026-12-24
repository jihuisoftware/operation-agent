import json

import pytest

from cover_designer import design_agent, review
from cover_designer.cover_response import design_response, final_design_text


@pytest.mark.parametrize("wrapper", ["这里是设计结果：\n{}\n以上为方案。", "\ufeff\n```json\n{}\n```\n说明文字", "{}\n设计说明"])
def test_design_accepts_one_complete_object_with_extra_text(monkeypatch, wrapper):
    choice = {"template": "editorial", "palette": "pink", "reason": "保留{主标题}和标点",
              "purpose": "daily", "text_cute": False, "image_cute": False}
    text = wrapper.format(json.dumps(choice, ensure_ascii=False))
    monkeypatch.setattr(design_agent, "text_choice", lambda prompt: (text, {"total_tokens": 14}))
    result = design_agent.select({"title": "开发日志靠谱吗", "body": "逐项核对"})
    assert result["design"]["title"] == "开发日志靠谱吗"
    assert result["reason"] == choice["reason"] and result["usage"]["total_tokens"] == 14


@pytest.mark.parametrize("text", ['{"pass":true,"issues":[]} {"pass":false,"issues":["错误"]}',
                                  '[{"pass":true,"issues":[]}]', '{"pass":false,"pass":true,"issues":[]}',
                                  '{"pass":true,"issues":[]}\n但实际不通过', '没有结论'])
def test_ambiguous_review_cannot_approve(monkeypatch, tmp_path, text):
    monkeypatch.setattr(review, "vision_choice", lambda *args, **kw: (text, {}))
    with pytest.raises(ValueError):
        review.review(tmp_path, {"brief": {}})


@pytest.mark.parametrize("text", ['{"title":"甲"}{"title":"乙"}', '[{"title":"甲"}]', '{"title":', ''])
def test_no_guessing_between_competing_or_incomplete_proposals(text):
    with pytest.raises(ValueError, match="封面设计回复格式无效"):
        design_response(text)


def test_iteration_summary_is_not_a_design():
    with pytest.raises(ValueError, match="未采用本轮摘要"):
        final_design_text({"completed": False, "turn_exit_reason": "max_iterations_reached(1/1)",
                           "final_response": '{"title":"值"}'})
