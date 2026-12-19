"""Compare alternatives within current tasks. No permission or quota is granted here."""

from collections import defaultdict
from datetime import date, timedelta
from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field, ValidationError

INSTRUCTION = (
    "按 opportunities 中可追溯的机会制定候选方案。同一任务可给两个不同方案，最多六条，保留原安排也是选项。"
    "每个候选增加 benefit、urgency、cost、risk（整数1到5，越高越大），confidence（整数0到100，成功把握）。"
    "mode 取 adjust、later、skip，只有可选的随便逛逛可跳过。其他任务可以降低优先级。"
    "在 reason 中说明对长期目标的影响和与保留原安排相比的代价。review_on 填复查日期 YYYY-MM-DD，"
    "reconsider_if 填何种情况需要重新考虑。counter_evidence_ids 只引用本轮与建议相反的依据 ID，没有则填空数组。"
    "遇到高风险、依据冲突或执行结果反复不佳时，提出具体的审核问题。"
    "参考 planning_limits。needs 取 none（本地整理）、platform_account（需要小红书账号）或 manual_search（需用户手动搜索）。"
    "未核实账号时只能建议或准备本地稿件，手动站点不能自动操作。不得推断已获发布、评论或其他授权。"
)
SENSITIVE = re.compile(
    "赔偿|赔付|承诺|保证|涨价|降价|预算|加投|免审|退款|保证金|品牌立场|提高频率|加大发布"
)


class Adjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    id: str
    instruction: str = Field(min_length=1, max_length=800)
    reason: str = Field(min_length=1, max_length=550)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)
    counter_evidence_ids: list[str] = Field(default_factory=list, max_length=5)
    review_on: str = Field(default="", max_length=10)
    reconsider_if: str = Field(default="", max_length=300)
    priority: Literal["first", "normal", "later"] = "normal"
    requires_review: bool = True
    question: str = Field(default="", max_length=240)
    benefit: int = Field(default=3, ge=1, le=5)
    urgency: int = Field(default=3, ge=1, le=5)
    cost: int = Field(default=2, ge=1, le=5)
    risk: int = Field(default=2, ge=1, le=5)
    confidence: int = Field(default=65, ge=0, le=100)
    mode: Literal["adjust", "later", "skip"] = "adjust"
    needs: Literal["none", "platform_account", "manual_search"] = "none"


def opportunities(messages, metrics, prior):
    items = [
        {"id": m["id"], "reason": "不同对话反复提及", "count": m["occurrences"]}
        for m in messages
        if m["occurrences"] >= 2
    ]
    items.extend(
        {
            "id": r["id"],
            "reason": "连续两期同方向，需避免重复"
            if r["guidance"] == "avoid"
            else "连续两期同方向，适合小范围复用",
        }
        for r in prior
    )
    items.extend(
        {"id": r["id"], "reason": "有记录但缺少读数，先补证据"}
        for r in metrics
        if r["value"] is None
    )
    return items[:12]


def score(p, signals):
    repeated = max((signals.get(k, 0) for k in p.evidence_ids), default=0)
    return round(
        p.benefit * p.confidence / 100
        + 0.6 * p.urgency
        - 0.45 * p.cost
        - 0.65 * p.risk
        + min(1.5, 0.3 * repeated),
        2,
    )


def guard(p, task, quality, value):
    if p.mode == "skip" and task["stage"] != "browse":
        p.mode = "later"
    if p.mode == "later":
        p.priority = "later"
    elif "priority" not in p.model_fields_set and value >= 3:
        p.priority = "first"
    if p.risk >= 4 or p.confidence < 50 or SENSITIVE.search(p.instruction):
        p.question = p.question or "这项调整风险偏高或把握不足，是否继续？"
    if p.counter_evidence_ids:
        p.question = p.question or "有相反依据，请核对两方证据后决定是否采用。"
    if quality.get("caution"):
        p.question = (
            p.question or "近期人工多次纠正计划或任务连续失败，是否采用本次调整？"
        )
    if p.question or p.requires_review:
        return "review"
    return "skipped" if p.mode == "skip" else "ready"


def _validate(p, day, requested, evidence):
    support, counter = set(p.evidence_ids), set(p.counter_evidence_ids)
    if p.id not in requested or not (support | counter) <= evidence.keys() or support & counter:
        raise ValueError("任务或证据超出本轮范围，或支持与相反依据重复")
    today = date.fromisoformat(day)
    if p.review_on:
        review = date.fromisoformat(p.review_on)
        if review < today or review.isoformat() != p.review_on:
            raise ValueError("复查日期无效")


def select(decisions, requested, evidence, quality, signals, day):
    groups = defaultdict(list)
    declined = []
    for data in decisions[:6]:
        try:
            p = Adjustment.model_validate(data)
            _validate(p, day, requested, evidence)
        except ValidationError:
            declined.append("候选字段、评分或优先级无效")
            continue
        except ValueError:
            declined.append("任务、依据或复查日期无效")
            continue
        if len(groups[p.id]) < 2:
            groups[p.id].append((score(p, signals), p))
    winners = []
    for key, options in groups.items():
        options.sort(key=lambda pair: pair[0], reverse=True)
        value, p = options[0]
        if value <= 0 and not (p.question or p.requires_review):
            declined.append("预期收益不足，保留原安排")
            continue
        state = guard(p, requested[key], quality, value)
        alternatives = [
            {
                "instruction": alt.instruction,
                "reason": alt.reason,
                "score": v,
                "factors": [
                    alt.benefit,
                    alt.urgency,
                    alt.cost,
                    alt.risk,
                    alt.confidence,
                ],
                "evidence": alt.evidence_ids,
                "counter_basis": [evidence[k] for k in alt.counter_evidence_ids],
                "basis": [evidence[k] for k in alt.evidence_ids],
                "review_on": alt.review_on or (date.fromisoformat(day) + timedelta(days=7)).isoformat(),
                "default_review": not alt.review_on,
                "default_estimates": not {"benefit", "urgency", "cost", "risk", "confidence"} <= alt.model_fields_set,
                "reconsider_if": alt.reconsider_if,
            }
            for v, alt in options
        ]
        winners.append((p, state, alternatives))
    winners.sort(key=lambda w: w[2][0]["score"], reverse=True)
    return winners[:3], declined
