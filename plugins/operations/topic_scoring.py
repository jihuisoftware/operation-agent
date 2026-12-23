"""One grading rubric for the planning prompt, server ranking and desktop breakdown."""

# Each value is a contribution to the total, not a percentage to be weighted again.
RUBRIC = {
    "pain": ("用户痛点", 25, "目标读者在什么场景遇到什么具体困难，解决后能节省什么或避免什么损失"),
    "fit": ("目标契合度", 25, "是否服务于当前运营目标和受众，能否自然推动目标行为，避免强行转化"),
    "novelty": ("差异化", 20, "与旧稿及同批题目相比，是否新增证据、适用场景、方法或观点，换标题不算创新"),
    "discovery": ("流量潜力", 15, "是否贴合具体搜索意图，标题是否清楚且有吸引力，时效判断须有日期和数据支持"),
    "sharing": ("传播价值", 15, "是否有值得收藏复用的步骤、能引发共鸣的情境或值得分享讨论的取舍"),
}

GUIDANCE = (
    "先核对来源能否支持标题，再从不同读者场景比较候选，合并只换措辞的同题。"
    "标题写清问题或收益，避免夸大、制造焦虑或承诺效果。"
    "逐题在 scores 中填写以下五项整数分值，直接给各项得分，不输出总分。"
    + "。".join(f"{key}（{label}，0到{maximum}分）看{rule}" for key, (label, maximum, rule) in RUBRIC.items())
    + "。各项缺少依据给低分，有明确线索给中等分，有具体证据且优势突出才给高分。"
    "参考 operating_day 判断时效。没有搜索量或互动数据时只判断潜力，不编造热度、平台排名或转化率。"
    "reason 用一两句话说清目标读者、具体收益和推荐依据，点出与旧稿的差异或关键不确定性。"
    "分数只用于排序，不设及格线。"
)


def dimensions():
    return [{"key": key, "label": label, "max": maximum} for key, (label, maximum, _) in RUBRIC.items()]


def rating(item):
    scores = item.get("scores")
    if not isinstance(scores, dict):
        return {}
    points = {}
    for key, (_, maximum, _) in RUBRIC.items():
        value = scores.get(key)
        if type(value) is not int or not 0 <= value <= maximum:
            return {}
        points[key] = value
    return {"score": sum(points.values()), "scores": points}


def rank(rows, published):
    """Prefer the strongest validated duplicate. Ties retain the model's order."""
    seen = {str(row.get("title") or "").strip().casefold() for row in published}
    ordered = []
    for row in sorted(rows, key=lambda row: row.get("score", -1), reverse=True):
        key = row["title"].casefold()
        if key not in seen:
            seen.add(key)
            ordered.append(row)
    return ordered
