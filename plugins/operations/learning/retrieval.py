"""Question-specific retrieval for public learning, separate from general collection."""

from urllib.parse import urlsplit

from ..login_status import PLATFORMS
from ..operator_memory import terms
from .evidence import TOPICS


# Only these public concepts, registered platforms and configured search terms
# may leave the process. The question can contain names, numbers or instructions.
AUDIENCES = ("玩家", "读者", "顾客", "家长", "学生", "消费者", "新手", "游客")
FACETS = (
    *TOPICS,
    "购买",
    "折扣",
    "时长",
    "难度",
    "预算",
    "评价",
    "售后",
    "体验",
    "质量",
    "配送",
    "时间",
    "位置",
    "口味",
    "偏好",
    "风险",
    "成本",
)
ANGLES = {
    "专业知识": (
        "专业指南 研究报告 标准",
        "资深从业者 访谈 案例复盘",
        "行业调研 实践经验",
        "专家答疑 适用条件",
    ),
    "受众需求": ("用户反馈", "决策因素 调查", "用户访谈", "评论 真实体验"),
    "视觉风格": (
        "摄影师 构图 自然光 作品解析",
        "设计师 平面设计 字体 色彩 案例",
        "视觉设计 实例",
        "作品分析 设计技巧",
    ),
    "平台特点": (
        "创作者规则 运营案例",
        "内容社区 创作者 真实使用体验",
        "官方指南",
        "创作者 经验分享",
    ),
}


def _matches(question, vocabulary):
    return sorted(
        dict.fromkeys(word for word in vocabulary if word and word in question),
        key=question.index,
    )


def _words(text):
    return {word for word in terms(text) if not word.isdigit() and len(word) > 1}


def previous_attempts(gap):
    # Older pending questions only recorded their next eligible day.
    return gap.get("attempts", int(bool(gap.get("retry_on"))))


class Focus:
    def __init__(self, policy, gap):
        question = gap["question"]
        self.retry = previous_attempts(gap) % 2
        self.topic = policy["topic"]
        self.category = gap["category"]
        self.platforms = {
            name: urlsplit(url).hostname.removeprefix("www.")
            for _, name, url in PLATFORMS
            if name in question
        }
        self.audiences = _matches(question, AUDIENCES)
        self.facets = [
            word
            for word in _matches(question, (*policy["keywords"], *FACETS))
            if word not in self.topic
            and word not in self.category
            and not word.isdigit()
        ]
        self.words = (
            _words(question)
            - _words(self.category)
            - _words("如何 哪些 是否 关于 什么 值得 验证 经验 资料 目前")
        )
        self.topic_words = _words(self.topic)

    def queries(self, *, alternate=False):
        angles = ANGLES[self.category]
        retry = self.retry != alternate
        start = 2 * retry
        base = [self.topic, *list(self.platforms)[:2], *self.audiences[:2]]
        focus = self.facets[:8]
        # Split longer comparisons across the two searches without losing either side.
        groups = [focus, focus] if len(focus) <= 2 else [focus[::2], focus[1::2]]
        queries = [
            " ".join(dict.fromkeys([*base, *group, angle]))
            for group, angle in zip(groups, angles[start : start + 2])
        ]

        if retry and len(self.platforms) == 1:
            queries[0] += " site:" + next(iter(self.platforms.values()))
        return queries

    def platform_match(self, text, url):
        if not self.platforms:
            return False
        host = urlsplit(url).hostname or ""
        return any(
            name in text or host == domain or host.endswith("." + domain)
            for name, domain in self.platforms.items()
        )

    def candidate(self, row, url):
        text = " ".join(
            str(row.get(k) or "")[:500] for k in ("title", "description", "snippet")
        )
        return (
            8 * self.platform_match(text, url)
            + 3 * sum(word in text for word in self.facets + self.audiences)
            + len((self.words | self.topic_words) & _words(text))
        )

    def passage(self, source, excerpt):
        # A platform mentioned in a headline can establish scope, but a headline
        # alone cannot substitute for a passage about the question.
        text = str(source.get("title") or "") + " " + excerpt
        platform = self.platform_match(text, source.get("url") or "")
        if self.platforms and self.category == "受众需求" and not platform:
            return 0
        words = _words(excerpt)
        hits = len(self.words & words)
        facets = sum(word in excerpt for word in self.facets)
        audience = any(word in excerpt for word in self.audiences)
        if self.facets and not facets:
            return 0
        topic_match = bool(self.topic_words & words)
        if self.category == "受众需求" and self.audiences and not audience:
            if not topic_match or facets < 2:
                return 0
        if not (facets or audience or hits >= 2 or topic_match):
            return 0
        return 1 + hits + 3 * facets + 2 * audience + 4 * platform
