"""Independent scoring for pilot 2. All rates use the original set of assigned cases."""
from collections import Counter

LABELS = ("值得写", "待补素材", "放弃")
DECISIONS = {"可写": "值得写", "待补素材": "待补素材", "待本人判断": "暂缓", "本轮跳过": "放弃",
             "失败": "失败", "超时": "超时"}
RATINGS = ("原样可发", "只改标题", "只改正文", "需要换图", "不发")
SIDES = ("左边", "右边")
STAGES = ("研究", "写稿", "修订", "视觉", "审核")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def answers(trial, votes):
    require(isinstance(votes, dict) and votes.get("trial") == trial["trial"]
            and votes.get("stage") == trial["stage"], "评审批次不匹配")
    rows = votes.get("answers")
    cases = trial["cases"]
    require(isinstance(rows, list) and len(rows) == len(cases), "请保留全部题目，失败和超时也要保留")
    for case, row in zip(cases, rows, strict=True):
        require(isinstance(row, dict) and row.get("id") == case["id"], "题目或顺序不匹配")
        require(isinstance(row.get("note"), str) and len(row["note"]) <= 500, "请核对评语")
    return rows


def labels(trial, votes):
    rows = answers(trial, votes)
    for row in rows:
        require(row.get("label") in LABELS and type(row.get("missing")) is bool, "请标注意愿及关键证据")
        require(not (row["label"] == LABELS[0] and row["missing"]), "缺关键证据不能标为值得写")
        require(row["label"] != LABELS[1] or row["missing"], "待补素材应标明缺少关键证据")
    require(Counter(r["label"] for r in rows) == dict.fromkeys(LABELS, 4), "三种意愿均须恰好四题")
    return rows


def screen(trial, votes, result):
    rows = labels(trial, votes)
    require(result.get("trial") == trial["trial"], "筛选结果与标注批次不符")
    decisions = result.get("decisions")
    require(isinstance(decisions, list) and len(decisions) == 12, "必须保留全部十二题的筛选结果")
    detail = []
    for row, decision in zip(rows, decisions, strict=True):
        require(isinstance(decision, dict) and row["id"] == decision.get("id")
                and decision.get("state") in DECISIONS, "筛选结果无效或顺序不符")
        predicted = DECISIONS[decision["state"]]
        detail.append({"编号": row["id"], "本人选择": row["label"], "判断": decision["state"],
                       "一致": row["label"] == predicted, "误放": row["missing"] and predicted == LABELS[0],
                       "误删": row["label"] == LABELS[0] and predicted != LABELS[0], "备注": row["note"]})
    matches = sum(item["一致"] for item in detail)
    misses = sum(item["误删"] for item in detail)
    released = sum(item["误放"] for item in detail)
    kept = sum(item["判断"] == "可写" for item in detail)
    return {"题数": 12, "一致": matches, "保留值得写": 4 - misses, "关键证据误放": released,
            "误删": misses, "筛选留存率": kept / 12, "暂停扩大": bool(released),
            "达到筛选建议值": matches >= 10 and not released and misses <= 1, "逐题": detail}


def _mark(arm, mark):
    if arm["status"] != "ok":
        require(mark is None, "未成稿不得填写可用评分")
        return {"状态": arm["status"], "原样": False, "可用": False}
    require(isinstance(mark, dict) and mark.get("rating") in RATINGS, "请逐篇选择可用程度")
    rating, minor = mark["rating"], mark.get("minor")
    if rating in RATINGS[1:4]:
        require(type(minor) is bool, "请明确是否仅需少量修改")
    else:
        require(minor is None, "原样可发和不发无需评价修改量")
    return {"状态": "ok", "评级": rating, "少改": minor, "原样": rating == RATINGS[0],
            "可用": rating == RATINGS[0] or minor is True}


def _pair(case, vote, flip, names):
    arms = [case[names[flip]], case[names[1 - flip]]]
    require("left" in vote and "right" in vote, "缺少两版评价")
    marks = [_mark(a, m) for a, m in zip(arms, (vote["left"], vote["right"]), strict=True)]
    winner = vote.get("vote")
    if any(a["status"] != "ok" for a in arms):
        require(winner is None and vote.get("ack") is True, "未成稿组请确认保留，不能自动判另一版获胜")
        winner = "未能对照"
    else:
        require(winner in (*SIDES, "平局", "都不发"), "请选择更愿意发布的版本")
        rejected = [m["评级"] == "不发" for m in marks]
        require((winner == "都不发") == all(rejected), "双拒必须与两版评分一致")
        if winner in SIDES:
            side = SIDES.index(winner)
            require(not rejected[side], "不能把不发的稿选为胜者")
            winner = names[flip ^ side]
        if winner == "平局":
            require(not any(rejected), "一版不发时不能选择平局")
    return {"编号": case["id"], "题目": case["task"], "选择": winner, "备注": vote["note"],
            names[0]: marks[flip], names[1]: marks[1 - flip]}


def _costs(cases, name, ready):
    calls = [call for case in cases for call in case[name]["calls"]]
    totals = {}
    for stage in STAGES:
        group = [c for c in calls if c["stage"] == stage]
        totals[stage] = {"调用": len(group), "失败": sum(not c["ok"] for c in group),
                         "用量": _sum(group, "tokens"), "费用": _sum(group, "cost")}
    complete = all(case[name]["calls"] for case in cases)
    tokens = _sum(calls, "tokens") if complete else None
    return {"分阶段": totals, "总费用": _sum(calls, "cost") if complete else None,
            "每篇原样可发用量": tokens / ready if ready and tokens is not None else None}


def _sum(rows, field):
    if not rows or any(row[field] is None for row in rows):
        return None
    return sum(row[field] for row in rows)


def compare(trial, votes):
    title = trial["stage"] == "title"
    names = ("无标题", "有标题") if title else ("新版", "基线")
    rows = [_pair(case, vote, flip, names) for case, vote, flip in
            zip(trial["cases"], answers(trial, votes), trial["order"], strict=True)]
    n = 6 if title else 10
    require(len(rows) == n, "题数不正确")
    choices = Counter(row["选择"] for row in rows)
    summary = {"题数": n, "选择": {k: choices[k] for k in (*names, "平局", "都不发", "未能对照")}, "逐题": rows}
    if title:
        omitted = Counter(case["scene"] for case, row in zip(trial["cases"], rows, strict=True)
                          if row["选择"] == names[0])
        summary["可请本人确认省题的类型"] = [scene for scene, count in omitted.items() if count >= 4]
        return summary
    for name in names:
        marks = [row[name] for row in rows]
        ready = sum(mark["原样"] for mark in marks)
        usable = sum(mark["可用"] for mark in marks)
        summary[name] = {"胜率": choices[name] / n, "原样可发": ready, "原样可发率": ready / n,
                         "含少改可用": usable, "含少改可用率": usable / n,
                         "失败": sum(m["状态"] == "failed" for m in marks),
                         "超时": sum(m["状态"] == "timeout" for m in marks),
                         **_costs(trial["cases"], name, ready)}
    current = summary["新版"]
    summary["达到偏好门槛"] = (choices["新版"] >= 7 and current["原样可发"] >= 6
                           and current["原样可发"] > summary["基线"]["原样可发"] and current["含少改可用"] >= 8)
    summary["暂停扩大"] = any(case[name]["hard_failure"] for case in trial["cases"] for name in names)
    summary["费用单位"] = trial["settings"]["currency"]
    return summary
