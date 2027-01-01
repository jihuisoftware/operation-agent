"""Compose a single locked draft without treating peer expression as a fact source."""
import re

from . import creative_claims
from .outcomes import StageSkipped
from .writing_style import choose, fill_examples

VERSION = "creative-v1"
LIGHT = (
    "只写创作卡里的一件事。日常只呈现瞬间，趣事把笑点留给画面，求助只问一个能直接回答的问题。"
    "像发消息，不写搜索经过、帖子分析、教程、采访提纲、免责声明式总结或强行互动。"
    "没有亲历依据不使用亲历叙述，不因画面不可用而改为提问。可以只写一句。"
)
PRO = (
    "保留结论成立所必需的事实、条件和限制。只用事实类来源核对结论，不用经验或截图代替证据。"
    "提纲中的 limit、资料缺口和禁写项用来删掉无依据的说法，禁止逐项写进正文。"
    "影响读者判断的限制随相应结论交代一次。题目确实在问证据是否充分时，直接回答还缺的关键依据。"
    "只够说一句就写一句，无须为了显得全面扩成多段。"
)
SCENE_GUIDES = {
    "经验分享": "按这次发生的顺序写，具体到一个前后变化就可收住。单次观察写清当时发生了什么，不推断普遍原因。"
            "用户确实要教方法时才展开步骤和适用条件。",
    "产品介绍": "只写本题要展示的特点。只看外观时，让照片交代整体，文字挑一处细节，用一两句说完。"
            "用户要求选购或测评时，才依可靠资料讨论规格、优缺点和适用人群。",
    "知识科普": "先回答读者的具体问题，紧接着给出支持结论的事实和适用条件。"
            "同一个限制只解释一次，保留必要的对照条件、口径和风险提示。",
}
LOCK = (
    "按 form 和 division 决定图文分工。表达形式不是事实依据，不得声称看过本人的照片。"
    "selected_topic.creative_brief 是本篇锁定的创作卡。严格保持 scene、intent 和 focus，标题可以润色但不可偷换主题。"
    "按 technique 学方法，不复刻原句、标签或别人的经历。只用 observation 中本人确认的观察描述具体画面。"
    "rhythm 只借断句与留白。若有 image_role，按它安排自有实拍、标题和正文各自传递的信息，不用正文解说整张图。"
    "灵感来源只用于追溯写法，编号仍放入 source_ids，不陈述原帖内容，不得据此推断答案。正文不得提及研究、评审和模型。"
    "不为了完整性补写设备参数、统计或背景；有硬性字数上限就遵守。依据不足按协议返回空标题及原因。"
)
QUESTIONS = re.compile("提问|问句|邀请讨论|询问|问题做标题")


def card_of(content):
    return (content.get("selected_topic") or {}).get("creative_brief")


def directions(card):
    if not card:
        return ""
    return LOCK + (LIGHT if card["route"] == "light" else PRO)


def exercise(current, skill, refs, rules, exam):
    from .creative_profile import CASUAL, strategy
    profile = strategy(current)
    if not profile or skill["platform"] != "xiaohongshu":
        return skill, rules
    scene = skill["scene"]
    selected = style(skill, {**profile, "edits": []} if exam else profile, scene)
    selected["表达任务"] = LIGHT if scene in CASUAL and profile["mode"] != "expert" else PRO
    if profile["limit"]:
        selected["length"] = f'{profile["limit"]}字以内'
    if not exam:
        selected["examples"] = matching_examples(refs, scene)
    else:
        selected.pop("edit_pairs", None)
    return selected, [rule for rule in rules if allowed_rule(rule, scene, selected["avoid"])]


def matching_examples(refs, scene):
    from .writing_style import SCENES
    if scene not in SCENES:
        return []
    return [row for row in refs if row.get("scene") == scene][:2]


def preview(current, skill, refs, scores):
    selected, rules = exercise(current, skill, refs, skill.get("training_rules", []), False)
    if "表达任务" in selected:
        selected["training_rules"] = rules
        scores = [row for row in scores if row["场景"] == selected["scene"]]
    return selected, scores


def allowed_rule(rule, scene, avoid):
    question = QUESTIONS.search(rule["写法"])
    if not question:
        return True
    if re.search(r"(不|避免|拒绝|禁止).{0,6}(提问|反问|问句|互动)", avoid):
        return False
    return scene == "互动求助" or rule.get("范围") == scene


def style(skill, strategy, scene):
    selected = choose({**skill, "scene": scene}, "")
    if scene in SCENE_GUIDES:
        selected["scene_guide"] = SCENE_GUIDES[scene]
    selected.pop("automatic_scene", None)
    selected.pop("examples", None)
    selected["persona"] = strategy["persona"]
    selected["confirmed_background"] = strategy["background"]
    selected["avoid"] = "；".join(filter(None, (skill.get("avoid"), strategy["avoid"])))
    edits = [row for row in strategy["edits"] if row["scene"] == scene]
    selected["edit_pairs"] = [row for row in edits if not row.get("avoid_only")][:3]
    avoid = [row["before"] for row in edits if row.get("avoid_only")]
    if avoid:
        selected["不要使用的表达"] = avoid
    if scene != "互动求助" and selected.get("headline") == "直接提问":
        selected["headline"] = "自然表达"
    return selected


def style_inputs(skill, references, plans, strategy, card):
    from .training import application

    scene = card["scene"]
    selected = style(skill, strategy, scene)
    avoid = selected["avoid"] + "；" + card["avoid"]
    selected["avoid"] = avoid
    selected["length"] = str(card["limit"]) + "字以内" if card["limit"] else (
        "一句话或20至100字，按画面需要更短" if card["route"] == "light" else skill.get("length", "灵活"))
    application.apply(selected, plans, scene)
    excluded = []
    for key in ("training_rules", "training_candidates"):
        rules = selected.get(key, [])
        keep = [rule for rule in rules if allowed_rule(rule, scene, avoid)]
        if len(keep) != len(rules):
            excluded.append("排除了与本篇不符的提问或互动写法")
        selected[key] = keep
    selected["training_feedback"] = [
        item for item in selected.get("training_feedback", [])
        if item.get("scene") == scene
    ]
    samples = plans.get(scene, {}).get("samples", [])
    examples = [ref for ref in references if ref.get("body")] if card["mode"] == "example" else references
    chosen = matching_examples(examples, scene)
    if card["mode"] == "example" and not chosen:
        raise StageSkipped("待补素材：范文驱动需要一篇同类型的指定范文")
    matches = matching_examples(samples, scene)
    selected["examples"] = fill_examples(chosen, matches)
    if any(row.get("scene") != scene for row in [*references, *samples]):
        excluded.append("不同场景或类型未确认的示例不混用")
    return selected, excluded


def inspiration(rows, card):
    if not card or not card["primary_id"]:
        return rows
    return [{"id": row["id"], "organization_id": row.get("organization_id"), "role": "仅作灵感",
             "text": "只借鉴写法：" + card["technique"], "technique": card["technique"]}
            if row["id"] == card["primary_id"] else row for row in rows]


def local_outline(topic, card):
    return {"scene": card["scene"], "angle": card["intent"], "question": card["focus"],
            "points": [{"claim": card["focus"], "source_ids": topic["source_ids"],
                        "use": card["technique"] or card["intent"], "limit": card["avoid"]}]}


def bind(content, card, *, text_only=False):
    if not card:
        return
    if card["primary_id"] and card["primary_id"] not in content["source_ids"]:
        content["source_ids"].append(card["primary_id"])
    if text_only and card["asset_id"] and card["asset_id"] not in content["asset_ids"]:
        raise ValueError("原稿缺少本篇确认的实拍图，请先核对配图")
    if card["asset_id"] and not text_only:
        content["asset_ids"] = [card["asset_id"]]
    content["require_operator_release"] = True


REVIEW = (
    "另对照锁定的创作卡，不得以成稿重选类型。返回 creative_check 对象，含 intent_ok、focus_ok、"
    "materials_ok、original_ok 四个布尔值，reason 为具体判断依据，quote 为偏离原句，suggestion 为最小改法，"
    "naturalness 为可选的口吻建议。问题替代笑点、照抄、假称亲历、编造画面、引用资料缺口作正文均不通过。"
    "primary_id 的原帖只用于检查复刻，不能作为事实或本人经历。逐句比对 observation 与标题和正文，"
    "专门检查新增动作、表情、时长、频次、数字以及把未观察到说成没发生。不能由一次观察推出规律。"
    "事实资料只能支持资料中的陈述，不能证明作者亲测。比喻可以保留，但比喻中具体的画面也要有依据。"
    "对照 rhythm 和 image_role 检查是否保留原定的留白与图文分工，结合本人记录判断，不声称看过自有实拍。"
    "普通观察无需解释原理，求助不用代替读者回答。"
    "表达优先删除赘述，不因短而扩写。不确定就不通过。"
)


def conflicts(content, card):
    text = content["body"]
    if card["missing"]:
        return "创作卡仍缺素材"
    if card["asset_id"] and card["asset_id"] not in content["asset_ids"]:
        return "本篇确认的配图已变化"
    if card["limit"] and len(text.strip()) > card["limit"]:
        return "超过本篇明确的字数上限"
    if card["primary_id"] and card["primary_id"] not in content["source_ids"]:
        return "原研究依据已丢失"
    if card["primary_title"] and content["title"].strip() == card["primary_title"]:
        return "标题与主参考相同"
    if card["route"] == "professional" and card["facts"] and not set(card["facts"]).intersection(content["source_ids"]):
        return "缺少独立事实依据"
    return ""


def reproduction(content, card, sources):
    if not card["primary_id"]:
        return ""
    peer = next((row for row in sources if row["id"] == card["primary_id"]), None)
    if not peer:
        return "主参考已不可核对"
    original = re.sub(r"[\W_]", "", peer.get("text", "")).casefold()
    body = re.sub(r"[\W_]", "", content["body"]).casefold()
    if len(original) >= 6 and original == body:
        return "正文与主参考相同"
    if len(original) >= 16 and any(body[i:i + 16] in original for i in range(len(body) - 15)):
        return "正文存在与主参考连续相同的长句，请核对并改写"
    return ""


def issue(content, card, sources):
    if problem := conflicts(content, card):
        return "", problem, "按原卡核对正文、引用与配图"
    sources = list(sources)
    if problem := reproduction(content, card, sources):
        return "", problem, "保留本人观察，用自己的话重写"
    return creative_claims.unsupported(content, card, sources)


def review(content, result, sources=()):
    card = card_of(content)
    if not card:
        return result
    check = result.get("creative_check")
    if not isinstance(check, dict):
        check = {}
    fields = ("intent_ok", "focus_ok", "materials_ok", "original_ok")
    problem = ""
    if gap := issue(content, card, sources):
        quote, problem, suggestion = gap
        check = {**check, "quote": quote or check.get("quote", ""),
                 "suggestion": suggestion if quote else check.get("suggestion") or suggestion, "materials_ok": False}
    if not all(check.get(key) is True for key in fields) or not isinstance(check.get("reason"), str) or not check["reason"].strip():
        problem = problem or str(check.get("reason") or "创作一致性未核实，请人工核对")
    check = {key: check[key] for key in fields if type(check.get(key)) is bool} | {
        key: check[key][:400] for key in ("reason", "quote", "suggestion", "naturalness") if isinstance(check.get(key), str)}
    result["creative_check"] = {**check, "consistent": not problem, "revision": card["revision"],
                                "evidence_version": creative_claims.VERSION}
    if problem:
        result["creative_check"]["reason"] = problem[:400]
        result["pass"] = False
        result["reason"] = "创作偏离：" + problem + "；" + str(result.get("reason", ""))
        result.setdefault("issues", []).append({"code": "creative", "quote": check.get("quote", ""),
            "message": problem, "suggestion": check.get("suggestion") or "按原卡恢复目的，优先删除跑题部分"})
    return result
