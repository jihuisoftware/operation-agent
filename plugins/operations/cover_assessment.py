"""Single-cover selection. A good candidate does not grant publication authority."""

import math
import re

DIMENSIONS = ("readability", "layout", "relevance", "consistency")
ACCEPT = 90
QUALIFY = 80
MAX_ATTEMPTS = 3

# Installed older designers put all notes into issues, then force pass=False.
# Only promote narrowly recognized cosmetic notes. Ambiguous issues stay adverse.
COSMETIC = re.compile(
    r"留白|间距|行距|字距|重心|偏左|偏右|偏上|偏下|视觉平衡|配色|空白|对齐|色调|装饰|略显空|颜色|字号|视觉层次"
)
RISK = re.compile(
    r"裁切|截断|截掉|切掉|遮挡|重叠|超出|溢出|缺字|漏字|乱码|错字|错别字|错漏|看不清|不清晰|模糊|"
    r"难以[阅识]|不可读|无法[辨阅识]|不一致|无关|偏题|误导|事实|错误|虚假|夸大|承诺|侵权|版权|"
    r"授权|商标|违规|隐私|肖像|严重|风险|敏感|抄袭|禁止|伪造|水印|缺失|出界|失真|"
    r"被切|切断|裁掉|裁剪|截去|不够清晰|辨认困难|信息不准|丢失|截取|超界|不符|不匹配|歪曲|虚构|不实|侵犯|违法|遮住|截短|不完整|"
    r"cropp|truncat|copyright|mislead|infring|illegible|unreadable|false claim",
    re.IGNORECASE,
)


def average(scores):
    if not isinstance(scores, dict):
        return None
    values = [scores.get(key) for key in DIMENSIONS]
    values = [v.get("score") if isinstance(v, dict) else v for v in values]
    if any(
        type(v) not in (int, float) or not 0 <= v <= 100 or not math.isfinite(v)
        for v in values
    ):
        return None
    return sum(values) / len(values)


def notes(value):
    if not isinstance(value, list) or any(
        not isinstance(s, str) or not s.strip() for s in value
    ):
        raise ValueError("视觉意见格式无效")
    return [s.strip() for s in value]


def classify(raw):
    issues = notes(raw.get("issues"))
    suggestions = notes(raw.get("suggestions", []))
    critical = notes(raw.get("blockers", []))
    reason = str(raw.get("reason") or "")[:800]
    if raw.get("blocked") is True:
        critical.append(reason or "视觉检查明确拦截")
    legacy = "suggestions" not in raw and "blockers" not in raw
    for issue in issues:
        if (
            legacy
            and COSMETIC.search(issue)
            and not RISK.search(issue)
            and not re.search("含混|歧义", issue)
        ):
            suggestions.append(issue)
        else:
            critical.append(issue)
    risks = [s for s in suggestions if RISK.search(s)]
    critical.extend(risks)
    suggestions = [s for s in suggestions if s not in risks]
    if not raw["pass"] and not issues and not critical:
        critical.append(reason or "视觉检查明确否决")
    if not critical and re.search(
        r"(?:标题|文字|文案|主体)(?:已|明显|部分)?被(?:裁切|截断|遮挡)|(?<!不)(?<!未)(?<!没有)存在(?:侵权|事实错误)|涉嫌侵权",
        reason,
    ):
        critical.append(reason)
    blocked = bool(critical) and (
        raw.get("blocked") is True
        or not legacy
        or any(RISK.search(s) for s in critical)
    )
    return critical, suggestions, blocked


def assess(raw):
    if not isinstance(raw, dict) or type(raw.get("pass")) is not bool:
        raise ValueError("视觉检查未返回明确结论")
    critical, suggestions, blocked = classify(raw)
    score = average(raw.get("scores"))
    if score is None and not critical:
        raise ValueError("缺少有效的四项封面评分")
    eligible = not critical and score is not None and score >= QUALIFY
    decision = "block" if blocked else "redesign"
    if eligible:
        decision = "accept" if score >= ACCEPT else "polish"
    return {
        "pass": eligible,
        "model_pass": raw["pass"],
        "blocked": blocked,
        "issues": critical,
        "suggestions": suggestions,
        "score": score,
        "scores": raw["scores"] if score is not None else {},
        "reason": str(raw.get("reason") or "")[:800],
        "decision": decision,
    }


def allow_template(job):
    """Keep local recovery for design failures, never bypass a rejected safety check."""
    for candidate in job.get("rounds", []):
        result = candidate["review"]
        if (
            result.get("pass") is not False
            or result.get("blocked")
            or any(RISK.search(str(i)) for i in result.get("issues", []))
        ):
            return False
    return True


def best(job):
    return max(
        (r for r in job["rounds"] if r["review"].get("pass") is True),
        key=lambda r: r["review"]["score"],
        default=None,
    )


def choose(store, job, reason):
    """Restore the whole winning round including its background, after rechecking ownership."""
    from .designer_apply import verified
    from .designer_workflow import check_current

    winner = best(job)
    if not winner:
        return False
    check_current(store, job)
    selection = {
        **job,
        **{k: winner[k] for k in ("asset_id", "design", "panel", "background")},
        "state": "completed",
        "selected_round": job["rounds"].index(winner) + 1,
        "selection_reason": reason,
    }
    with store.connection() as db:
        verified(store, db, selection)
    job.update(selection)
    return True


def remember_suggestions(store, job, candidate):
    from .operator_memory import remember, identity

    review = candidate["review"]
    if (
        not review.get("suggestions")
        or review.get("blocked")
        or getattr(store, "debug_id", None)
    ):
        return
    asset = candidate["asset_id"]
    statement = "；".join(review["suggestions"])
    remember(
        store,
        "视觉风格",
        statement,
        [
            {
                "id": job["id"],
                "title": "封面评审建议",
                "score": review["score"],
                "design": candidate["design"],
            }
        ],
        platform="xiaohongshu",
        assets=[asset],
        key=identity("cover-suggestion", asset, statement),
    )
