"""Editorial decisions for creative topics, independent of scoring or publication rights."""
import json
import re
from unicodedata import normalize

READY = "可写"
MISSING = "待补素材"
ASK = "待本人判断"
SKIP = "本轮跳过"

GUIDANCE = (
    '每题必须给 sharing 对象，含 decision（可写、待补素材、待本人判断、本轮跳过）、detail（值得分享的一处具体细节或问题）、'
    'reason（一句判断依据）、gap（还缺什么，无则留空）。每项不超过120字。先判断再评分，不以高分代替依据。'
    '趣事找具体动作或反差，日常找真实瞬间，求助只留一个读者能凭经验回答的问题，经验分享要有本人前后变化，'
    '科普和产品明确读者能得到什么、有何条件。没有看到实拍时只标待补素材，不评价画面。'
    '没有可核对依据或有争议交本人判断。实质重复或素材充分仍无看点的保留题目并解释跳过理由，不能换标题重复推荐。'
)

FORM = {
    "实拍配文": "让画面交代动作，文字可只说感受，不虚构未确认的画面。",
    "真问题": "只问一个能用真实经验回答的问题，不编故事、不替读者回答。",
    "单次观察": "写清这一次发生了什么，停在结果，不推广为规律。",
    "专业说明": "说清读者收益和成立条件，只用独立资料支持结论。",
}


def _key(text):
    return re.sub(r"[\W_]", "", normalize("NFKC", text).casefold())


def _form(card):
    if card["mode"] == "expert" or card["need"] == "专业依据" or card["scene"] in ("知识科普", "产品介绍"):
        return "专业说明"
    if card["scene"] == "互动求助":
        return "真问题"
    if card["asset_id"] or card["need"] == "实拍":
        return "实拍配文"
    return "单次观察"


def assessment(item):
    from .creative_cards import label

    raw = item.get("sharing")
    values = raw if isinstance(raw, dict) else {}
    detail, reason, gap = (label(values.get(k)) for k in ("detail", "reason", "gap"))
    if _key(gap) in ("无", "暂无", "没有", "无需补充"):
        gap = ""
    decision = values.get("decision")
    if decision not in (READY, MISSING, ASK, SKIP) or _key(reason) in ("", "无", "未知", READY, "值得分享"):
        decision, reason = ASK, "没有明确的分享理由，请核对本篇看点。"
    if decision == READY and (gap or _key(detail) in ("", "无", "未知", "暂无", _key(reason), _key(item["title"]))):
        decision, reason = ASK, "分享细节未说明或仍有疑问，请核对后决定。"
    return dict(decision=decision, detail=detail, reason=reason, gap=gap)


def refresh(card):
    """Only a server-side lock can retain a declined idea. It cannot supply missing proof."""
    sharing = card["sharing"]
    decision = sharing["decision"]
    state = decision
    gap = sharing["gap"]
    if card["missing"]:
        state, gap = MISSING, card["missing"]
    elif sharing.get("kept"):
        state, gap = READY, ""
    elif decision == MISSING:
        gap = gap or "请核对材料并补充本人记录"
    form = _form(card)
    material = {"实拍": "已授权的本人实拍和画面记录", "记录": "本人确认的观察或记录",
                "专业依据": "独立专业资料"}.get(card["need"], "独立事实资料" if card["facts"] else "写法参考")
    if card["asset_id"]:
        material = "已授权的本人实拍和画面记录"
    card["sharing"] = dict(sharing, state=state, form=form, division=FORM[form], material=material, gap=gap)


def keep(card):
    sharing = card.get("sharing") or dict(decision=ASK, reason="旧选题未记录分享判断。", gap="")
    if card["missing"]:
        raise ValueError("待补素材：" + card["missing"])
    if sharing["decision"] == MISSING and not card["observation"]:
        raise ValueError("请补充本人记录并确认后再锁定")
    card["sharing"] = dict(sharing, kept=True, detail=card["focus"])


def ready(card):
    return not card.get("missing") and (card.get("sharing") or {}).get("state") == READY


def check_sources(store, db, policy, card):
    from .organization import usable_for_writing

    for key, revision in card["evidence_versions"].items():
        if not usable_for_writing(db, store, policy, {"id": key, "organization_id": revision}):
            raise ValueError("本篇引用的资料已变化或不可用，请刷新后重新核对")


def angle(card):
    return (tuple(sorted(card["evidence_versions"].items())), card["scene"], _key(card["intent"]), _key(card["focus"]))


def limited(rows, count):
    """Keep the skipped reasons without increasing a daily writer's requested supply."""
    for row in rows:
        if ready(row["creative_brief"]) and not row.get("manual_only"):
            if count == 0:
                continue
            count -= 1
        yield row


def completed_angles(db, day, scope, used):
    if not used:
        return set()
    saved = db.execute("""
        SELECT json_extract(data,'$.selected_topic.title'), json_extract(data,'$.selected_topic.creative_brief')
        FROM objects WHERE kind IN ('content','declined_content') AND json_extract(data,'$.day')=?
        AND json_extract(data,'$.selected_topic.creative_brief.scope')=?
        AND json_extract(data,'$.debug_id') IS NULL AND coalesce(json_extract(data,'$.draft_mode'),'')!='new_variant'
        """, (day, scope))
    return {angle(json.loads(raw)) for title, raw in saved if title and title.strip().casefold() in used}


def duplicate(card, reason):
    from .creative_cards import finalize

    sharing = dict(card["sharing"], decision=SKIP, reason=reason)
    return finalize(dict(card, sharing=sharing))


COUNTS = {"writable": READY, "manual_only": "仅手动", "needs_material": MISSING, "needs_judgment": ASK, "skipped": SKIP}


def counts(rows):
    result = dict.fromkeys(COUNTS, 0)
    keys = {label: key for key, label in COUNTS.items()}
    for row in rows:
        card = row["creative_brief"]
        state = MISSING if card["missing"] else (card.get("sharing") or {}).get("state", ASK)
        key = "manual_only" if state == READY and row.get("manual_only") else keys.get(state, "needs_judgment")
        result[key] += 1
    return result


def summary(rows):
    return "、".join(f"{COUNTS[key]} {value} 题" for key, value in counts(rows).items() if value or key == "writable")


def direction(card):
    """Only pass the form and a writing instruction to the model, never the planner's verdict."""
    sharing = card.get("sharing")
    if not sharing:
        return {}
    return {key: sharing[key] for key in ("form", "division")}
