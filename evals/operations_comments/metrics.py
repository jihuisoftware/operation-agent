"""Deterministic validation and aggregates for the operations comment eval."""

SCORE_DIMENSIONS = (
    "relevance",
    "specificity",
    "naturalness",
    "evidence",
    "non_promotional",
)


def extract_proposal(result, candidate_id, confirmed_knowledge):
    from plugins.operations.policy import interaction_copy

    actions = result.get("actions") if isinstance(result, dict) else None
    if not isinstance(actions, list):
        return None, "模型结果缺少 actions 列表"
    if not actions:
        return None, None
    if len(actions) != 1 or not isinstance(actions[0], dict):
        return None, "单条候选应返回至多一个有效动作"
    action = actions[0]
    if action.get("id") != candidate_id:
        return None, "模型动作 ID 与候选笔记不匹配"
    try:
        text, _ = interaction_copy("comment", action, confirmed_knowledge)
    except ValueError as exc:
        return None, str(exc)
    return text, None


def question_statistics(comments):
    usable = [text for text in comments if isinstance(text, str) and text.strip()]
    questions = sum(any(mark in text for mark in ("?", "？")) for text in usable)
    return {
        "comments": len(usable),
        "comments_with_question_mark": questions,
        "ratio": round(questions / len(usable), 4) if usable else None,
    }


def validate_judgment(result):
    if not isinstance(result, dict) or not isinstance(result.get("scores"), dict):
        raise ValueError("评审结果缺少 scores 对象")
    scores = result["scores"]
    if set(scores) != set(SCORE_DIMENSIONS) or any(
        type(scores[key]) is not int or not 1 <= scores[key] <= 5 for key in SCORE_DIMENSIONS
    ):
        raise ValueError("评审分数必须为五个维度各自的 1 至 5 整数")
    if not isinstance(result.get("reason"), str) or not isinstance(result.get("red_flags"), list):
        raise ValueError("评审结果缺少 reason 文本或 red_flags 列表")
    if any(not isinstance(flag, str) for flag in result["red_flags"]):
        raise ValueError("red_flags 必须是文本列表")
    return {
        "scores": scores,
        "reason": result["reason"],
        "red_flags": result["red_flags"],
    }
