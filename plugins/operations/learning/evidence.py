"""Evaluate provenance and recency without auto-authorizing learned statements."""

from datetime import date, timedelta
import json
import re
from urllib.parse import urlsplit

TYPES = {
    "运营人员确认": 5,
    "本账号试验": 4,
    "平台规则资料": 3,
    "专业资料": 3,
    "从业者案例": 2,
    "用户体验": 1,
    "公开资料": 1,
    "待核对指标": 0,
    "人工修改记录": 3,
}
TOPICS = (
    "价格",
    "预约",
    "服务",
    "同城",
    "曝光",
    "咨询",
    "互动",
    "收藏",
    "分享",
    "回访",
    "转化",
    "构图",
    "留白",
    "明暗",
    "层次",
    "色彩",
    "光线",
    "字体",
    "排版",
    "封面",
    "标题",
    "系列",
    "评论",
    "内容推荐",
    "发布频率",
    "创作者规则",
    "图文",
    "视频",
    "品牌",
    "口碑",
    "受众",
    "客户体验",
)
NEGATIVE = re.compile(
    "不建议|应该避免|避免|不宜|不应|不要|禁止|不得|不允许|不能|不适合|不推荐|减少|少用"
)
POSITIVE = re.compile("建议|适合|推荐|优先|增加|可用|允许|多用|应该|应当|可以")
PUNCT = re.compile(r"[^a-z0-9\u4e00-\u9fff]")


def query_terms(policy, question):
    """Send only known public topic vocabulary and configured keywords to search."""
    vocab = (*policy["keywords"], *TOPICS)
    selected = [
        term.strip()
        for term in vocab
        if term.strip() and term in question and term not in policy["topic"]
    ]
    return " ".join(dict.fromkeys([policy["topic"], *selected[:4]]))


def source_type(source):
    from ..platform_discovery import KNOWN

    url = str(source.get("url") or "")
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return "公开资料"
    title = str(source.get("title") or "")
    if any(
        host == domain or host.endswith("." + domain) for domain in KNOWN
    ) and re.search("创作者中心|官方规则|社区公约|平台规范", title):
        return "平台规则资料"
    if re.search("论坛|体验|感受|踩坑|吐槽", title):
        return "用户体验"
    if re.search("报告|标准|论文|指南|研究院|学会", title):
        return "专业资料"
    if re.search("访谈|从业|复盘|实战|经验分享", title):
        return "从业者案例"
    return "公开资料"


def classify(row):
    if row.get("unverified_metric"):
        return "待核对指标"
    if row.get("observations") or row.get("candidate_id") and row.get("metric_ids"):
        return "本账号试验"
    sources = [e for e in row.get("evidence", []) if isinstance(e, dict)]
    if any(e.get("title") == "运营人员确认" and not e.get("id") for e in sources):
        return "运营人员确认"
    if (
        row["category"] == "长期偏好"
        and sources
        and all(e.get("id") and not e.get("url") for e in sources)
    ):
        return "人工修改记录"
    if any(e.get("content_id") and e.get("definition") for e in sources):
        return "本账号试验"
    return max((source_type(e) for e in sources), key=TYPES.get, default="公开资料")


def provenance(row, day):
    kind = classify(row)
    verified = kind == "运营人员确认" or row["category"] == "长期偏好"
    stamp = row.get("confirmed_at") or row.get("created", "")
    dates = [
        e["day"]
        for e in row.get("evidence", [])
        if isinstance(e, dict) and e.get("day")
    ]
    if dates and not row.get("confirmed_at"):
        stamp = max(dates)
    lifetime = 30 if row["category"] == "平台特点" else 90
    stale = bool(
        not verified
        and stamp
        and stamp[:10]
        < (date.fromisoformat(day) - timedelta(days=lifetime)).isoformat()
    )
    weight = TYPES[kind] * (0.25 if stale else 1)
    return {"source_type": kind, "stale": stale, "weight": weight}


def contradiction(text):
    normalized = PUNCT.sub("", text.lower())
    negative = bool(NEGATIVE.search(normalized))
    subject = POSITIVE.sub("", NEGATIVE.sub("", normalized))
    if len(subject) < 3:
        return None
    return subject, negative


def conflicts(rows, day):
    """Only flag opposite recommendations about the same normalized subject and scope."""
    groups = {}
    disputed = {}
    for row in rows:
        if (
            row["status"] not in ("observing", "adopted")
            or row.get("question")
            or (row.get("valid_until") and row["valid_until"] < day)
        ):
            continue
        signature = contradiction(row["statement"])
        if not signature:
            continue
        subject, negative = signature
        key = (row["category"], row.get("platform", ""), subject)
        peers = groups.setdefault(key, {True: [], False: []})
        for other in peers[not negative]:
            if (
                row.get("topic_only")
                and other.get("topic_only")
                and row["topic_id"] != other["topic_id"]
            ):
                continue
            for a, b in ((row, other), (other, row)):
                disputed.setdefault(a["id"], []).append(
                    {"id": b["id"], "statement": b["statement"], "status": b["status"]}
                )
        peers[negative].append(row)
    return disputed


def request_review(store, db, day, finding):
    """Queue a separate investigation for new evidence that disagrees with an adopted rule."""
    from ..operator_memory import identity, save

    business = store.scope["business_id"]
    rows = [
        json.loads(r[0])
        for r in db.execute(
            """SELECT data FROM resources WHERE business_id=? AND kind='experience'
        AND json_extract(data,'$.category')=? AND json_extract(data,'$.status')='adopted'""",
            (business, finding["category"]),
        )
    ]
    disputed = conflicts([finding, *rows], day).get(finding["id"], [])
    if not disputed:
        return
    key = identity("disputed", finding["id"], sorted(r["id"] for r in disputed))
    if db.execute(
        "SELECT 1 FROM resources WHERE business_id=? AND kind='gap' AND id=?",
        (business, key),
    ).fetchone():
        return
    category = {"行业知识": "专业知识", "受众反馈": "受众需求"}.get(
        finding["category"], finding["category"]
    )
    save(
        db,
        business,
        "gap",
        {
            "id": key,
            "category": category,
            "topic_id": store.scope["id"],
            "day": day,
            "question": ("核实适用条件和反例：" + finding["statement"])[:240],
            "source_id": finding["id"],
            "status": "pending",
            "disputed": True,
        },
    )
