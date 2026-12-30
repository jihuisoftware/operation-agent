"""Validated standing authorization, independent of model output."""
from copy import deepcopy
from datetime import datetime, UTC
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .modules import TIMES, ACTION_MODULE
from .business_themes import validate_business_selection
from .model_budget_settings import DEFAULT_CALLS, POLICY_DEFAULTS, topic_config, validate as validate_model_budget

LIMITS = {"source": 10_000, "publish": 1, "comment": 5, "reply": 20, "dm": 10, "follow": 5}
DEFAULT = {"schema_version": 5, "manual_confirmation": False, "modules": {k: False for k in TIMES}, "enabled": False, "paused": False, "topic": "", "audience": "", "goal": "",
           "style": "真实、清楚、具体", "brand": "", "image_mode": "magazine", "designer_style": "清爽编辑风", "designer_daily_limit": 1, "publish_method": "normal", "web_visual_fallback": False, "web_visual_controls": False, "account_id": "", "timezone": "Asia/Shanghai",
           "sources": [], "rss_sources": [], "keywords": [], "knowledge": [], "follow_terms": [],
           "web_distribution": False, "scheduled_inboxes": {}, "inbox_drafts": [], "notification_platforms": ["xiaohongshu"], "receive_reactions": True, "receive": None, "allowed": {k: k != "follow" for k in LIMITS if k != "source"}, "limits": LIMITS,
           "work_start": "08:00", "work_end": "22:00", "draft_goal": 1, "inbox_interval": 180,
           "times": TIMES, "deadline": "", "priority": 1, "model_calls": DEFAULT_CALLS, **POLICY_DEFAULTS,
           "business_theme": "", "business_subtype": ""}


def now_iso():
    return datetime.now(UTC).isoformat()


def local_day(policy, now=None):
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(policy["timezone"])).date().isoformat()


def public_url(value):
    parsed = urlsplit(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("信息源必须是无凭证的 HTTP/HTTPS 地址")
    return value


def receiving(policy, kind):
    selected = policy.get('receive')
    return (selected.get(kind, policy['allowed'][kind]) if selected is not None else policy['allowed'][kind]) and policy['modules'][ACTION_MODULE[kind]]


def notification_sources(policy):
    receive = policy.get("receive") or {}
    return [kind for kind, enabled in (
        ("reply", receive.get("reply", policy["allowed"]["reply"])),
        ("reaction", policy["receive_reactions"]),
        ("follow", receive.get("follow", policy["allowed"]["follow"])),
    ) if enabled]


def stored_policy(value):
    result = {**DEFAULT, **value}
    if "notification_platforms" not in value and "modules" in value:
        # Preserve old effective reads without enabling new notification categories.
        modules = value["modules"]
        flags = result.get("receive") or result["allowed"]
        reply = bool(modules.get("comments") and flags.get("reply"))
        follow = bool(modules.get("follow") and flags.get("follow", result["allowed"].get("follow")))
        result["modules"] = {**modules, "dm": bool(modules.get("dm") or reply or follow)}
        result["receive"] = {"reply": reply, "follow": follow, "dm": bool(flags.get("dm"))}
        result["receive_reactions"] = False
    for key in ("modules", "times"):
        if isinstance(result[key], dict) and "peer_study" not in result[key]:
            result[key] = {**result[key], "peer_study": deepcopy(DEFAULT[key]["peer_study"])}
    budget = validate_model_budget(topic_config(value))
    result.update(model_budget_mode=budget['mode'], model_tokens=budget['tokens'])
    return result


def valid_notification_platforms(platforms):
    return (isinstance(platforms, list)
            and all(p in ("xiaohongshu", "zhihu", "weibo") for p in platforms)
            and len(set(platforms)) == len(platforms))


def validate_policy(value):
    if not isinstance(value, dict) or set(value) - set(DEFAULT):
        raise ValueError("未知运营配置字段")
    if value.get('schema_version', 5) != 5:
        raise ValueError('不支持旧运营规则，请重新配置')
    result = deepcopy(stored_policy(value))
    if not valid_notification_platforms(result['notification_platforms']) or type(result['receive_reactions']) is not bool:
        raise ValueError('通知接收配置无效')
    from .scheduled_inboxes import valid
    if not valid(result["scheduled_inboxes"], result["inbox_drafts"]):
        raise ValueError("定时收件配置无效")
    receive = result['receive']
    if receive is not None and (not isinstance(receive, dict) or set(receive) not in ({'reply', 'dm'}, {'reply', 'dm', 'follow'}) or
                                any(type(v) is not bool for v in receive.values())):
        raise ValueError('消息接收开关无效')
    for key in ("enabled", "paused", "web_distribution", "manual_confirmation", "web_visual_fallback", "web_visual_controls"):
        if not isinstance(result[key], bool):
            raise ValueError(f"{key} 必须是布尔值")
    for key in ("topic", "audience", "goal", "style", "account_id", "deadline", "brand", "business_theme", "business_subtype"):
        if not isinstance(result[key], str) or len(result[key]) > 8000:
            raise ValueError(f"{key} 格式错误")
    if not isinstance(result["image_mode"], str) or result["image_mode"] not in {"magazine", "basic", "designer"}:
        raise ValueError("请选择有效的自动配图方式")
    if type(result["designer_daily_limit"]) is not int or not 0 <= result["designer_daily_limit"] <= 100:
        raise ValueError("每日自动封面限额必须为 0 至 100 张")
    if not isinstance(result["designer_style"], str) or len(result["designer_style"]) > 400:
        raise ValueError("封面风格最多400字")
    # Keep the wire key and old screenshot-only publishing for unmigrated plans.
    if result["publish_method"] not in ("normal", "hybrid", "computer_use"):
        raise ValueError("网页操作方式无效，请选择普通模式或混合模式")
    if result["publish_method"] != "hybrid":
        result["web_visual_fallback"] = False
        result["web_visual_controls"] = False
    validate_business_selection(result["business_theme"], result["business_subtype"])
    if type(result["priority"]) is not int or not 1 <= result["priority"] <= 5:
        raise ValueError("优先级必须是 1 到 5 的整数")
    ZoneInfo(result["timezone"])
    from .daily_tasks import validate
    validate(result)
    _validate_collections(result)
    if result["schema_version"] != 5 or set(result["modules"]) != set(TIMES) or any(type(v) is not bool for v in result["modules"].values()):
        raise ValueError("运营模块格式错误")
    if result["enabled"] and not any(result["modules"].values()):
        raise ValueError("启用前至少选择一个运营模块")
    if result["enabled"] and not all(result[k].strip() for k in ("topic", "goal")):
        raise ValueError("启用前请填写主题和目标")
    if result["deadline"]:
        datetime.fromisoformat(result["deadline"])
    return result


def _validate_collections(result):
    for key in ("sources", "rss_sources", "keywords", "knowledge", "follow_terms"):
        if not isinstance(result[key], list) or len(result[key]) > 100:
            raise ValueError(f"{key} 最多 100 条")
        if any(not isinstance(v, str) or len(v) > 8000 for v in result[key]):
            raise ValueError(f"{key} 必须是文本列表")
    for url in result["sources"] + result["rss_sources"]:
        public_url(url)
    if set(result["limits"]) != set(LIMITS):
        raise ValueError("每日额度字段不完整")
    for kind, value in result["limits"].items():
        maximum = 10_000 if kind == "source" else 1000
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError(f"{kind} 额度必须是 0 到 {maximum} 的整数")
    if set(result["allowed"]) != set(DEFAULT["allowed"]) or any(type(v) is not bool for v in result["allowed"].values()):
        raise ValueError("动作开关格式错误")
    if set(result["times"]) != set(TIMES):
        raise ValueError("每日时间表不完整")
    for values in result["times"].values():
        if not isinstance(values, list) or not 1 <= len(values) <= 12:
            raise ValueError("每类任务需配置 1 到 12 个时间")
        for value in values:
            if datetime.strptime(value, "%H:%M").strftime("%H:%M") != value:
                raise ValueError("时间应使用 HH:MM")


def permitted(policy, action):
    if not policy["enabled"] or policy["paused"]:
        return "运营计划未启用或已暂停"
    if not policy["modules"].get(ACTION_MODULE.get(action["kind"]), False) or not policy["allowed"].get(action["kind"], False):
        return "该动作未授权"
    if not isinstance(action.get("account_id"), str) or not action["account_id"].strip():
        return "尚未识别实际登录账号"
    if policy["account_id"] and action.get("account_id") != policy["account_id"]:
        return "目标账号不匹配"
    if action['kind'] in ('reply','dm','follow') and policy.get('receive') is not None and not receiving(policy, action['kind']):
        return '该来源已关闭接收'
    handlers = {"dm": _permit_dm, "follow": _permit_follow}
    check = handlers.get(action["kind"])
    return check(policy, action) if check else ""


def interaction_copy(kind, proposal, confirmed_knowledge):
    ids = proposal.get("knowledge_ids", [])
    if not isinstance(ids, list) or any(type(i) is not int or not 0 <= i < len(confirmed_knowledge) for i in ids):
        raise ValueError("回复引用的知识条目不存在")
    text = proposal.get("text", "")
    if kind == "dm" and text not in [confirmed_knowledge[i] for i in ids]:
        raise ValueError("私信回复超出已确认知识，转人工处理")
    if kind != "follow" and (not isinstance(text, str) or not 1 <= len(text) <= 500):
        raise ValueError("互动文本为空或过长")
    if kind == "comment" and not text.strip():
        raise ValueError("评论文本不能为空白")
    return text, ids


def _permit_dm(policy, action):
    ids = action.get("knowledge_ids", [])
    if not action.get("inbound") or not ids:
        return "私信必须有收到的消息及知识依据"
    if any(type(i) is not int or not 0 <= i < len(policy["knowledge"]) for i in ids):
        return "知识条目已变更，请重新评估"
    if action.get("text") not in [policy["knowledge"][i] for i in ids]:
        return "私信超出当前已确认知识"
    return ""


def matching_follow_terms(policy, item):
    text = item.get('text', '').casefold()
    return [term.strip() for term in policy['follow_terms'] if term.strip() and term.strip().casefold() in text]


def _permit_follow(policy, action):
    item = action.get("item", {})
    if not policy["follow_terms"]:
        return "尚未配置回关条件"
    if item.get("already_following") or not item.get("follows_me") or not matching_follow_terms(policy, item):
        return "不满足当前回关条件"
    return ""
