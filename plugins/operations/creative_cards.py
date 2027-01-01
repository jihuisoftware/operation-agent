"""Server-owned topic intent, evidence roles and revision-bound material choices."""
from collections import defaultdict
import json
import re

from . import asset_consent, creative_profile as profiles, topic_value
from .operator_memory import identity
from .outcomes import StageSkipped
from .writing_style import AUTO, SCENES

NEEDS = ("无需补充", "实拍", "记录", "专业依据")
RISK = re.compile(r"治疗|诊断|用药|剂量|安全阈值|疗效|能治|功效|治愈|防病|投资回报|收益保证")
RESEARCH = (
    "若提供 visual_observations，只把这些文字记录的画面细节用于写法分析，未看过的页面保持未知。"
    "写法观察不要把作者没写的参数当成原创任务，保留画面笑点、留白或求助等原来目的。"
    "每条另加 card 对象，scene 只选" + "、".join(SCENES) + "，intent 是表达目的，focus 是一个重点，"
    "need 只选实拍、记录、专业依据、无需补充，avoid 指出不应加什么。各项不超过80字。"
    "另给 fit_reason 说明手法与当前受众的关系，rhythm 概括断句、节奏和留白。仅当有 visual_observations "
    "且正文完整时，image_role 才概括画面、标题和正文的分工。只描述表达方法，不引用原句、具体人物、数字或物件。"
    "缺少依据的项留空，画面是表达前提时 need 填实拍。"
    "不要把标签当个人事件。看不到动作或只有标签时，依赖画面的选题标实拍，不臆测画面。"
)
PLAN = (
    "创作策略 creation 优先。先按 scene_order 选择适合账号的类型，再在该类型内比较，不用统一痛点评分。"
    "范文驱动只从 example_scenes 选类型，范文只用来参考表达。"
    "每个 topics 元素另给 scene、intent、focus、need、avoid、primary_id；有指定类型或主参考时遵守。"
    "运营研究驱动每题只用一个对应主参考，primary_id 填其来源编号，严格保留研究卡目的和画面重点，"
    "其他研究只防重复，禁止拼标签、补参数、仿造亲历或把趣事改成提问。需要实拍或记录时明确标出，"
    "没有素材不能编造具体经过。题目应是原创的，短文不要求有步骤或实用收益。"
    "need 只选实拍、记录、专业依据、无需补充。scores 只填 fit、material、novelty、value 四个整数，"
    "上限依次为25、25、20、30，最后一项按该类型的 scene_value 评价。" + topic_value.GUIDANCE
)


def label(value, size=120):
    if not isinstance(value, str):
        return ""
    try:
        return profiles.text(value.strip()[:size], size)
    except ValueError:
        return ""


def research_card(row, source, visual=None):
    body = source["text"]
    plain = re.sub(r"https?://\S+|#[^\s#]+", "", body).strip()
    raw = row.get("card")
    if not isinstance(raw, dict):
        raw = {}
    scene = label(raw.get("scene"))
    need = label(raw.get("need"))
    if (not plain or source.get("truncated")) and need != "专业依据":
        need = "实拍"
    complete = bool(plain and not source.get("truncated"))
    return {"scene": scene if scene in SCENES else AUTO, "intent": label(raw.get("intent")),
            "focus": label(raw.get("focus")), "avoid": label(raw.get("avoid")),
            "fit_reason": label(raw.get("fit_reason"), 80),
            "rhythm": label(raw.get("rhythm"), 80) if complete else "",
            "image_role": label(raw.get("image_role"), 80) if complete and visual else "",
            "need": need if need in NEEDS else ("实拍" if not plain else "记录"),
            "characters": len(plain), "paragraphs": len([line for line in plain.splitlines() if line.strip()]),
            "questions": len(re.findall("[?？]", plain)), "tags_only": not plain and "#" in body and not source.get("truncated"),
            "incomplete": bool(source.get("truncated")), "visual": "已看图" if visual else "未核验",
            "pages": visual or []}


def scores(item):
    raw = item.get("scores")
    if not isinstance(raw, dict):
        return {}
    values = {}
    for part in profiles.DIMENSIONS:
        value = raw.get(part["key"])
        if type(value) is not int or not 0 <= value <= part["max"]:
            return {}
        values[part["key"]] = value
    return {"scores": values, "score": sum(values.values()), "score_version": "creative-v1"}


def _main(item, sources, strategy):
    if strategy["mode"] != "peer":
        return None
    peers = [row for row in sources if row.get("peer_study") and row["id"] not in strategy["ignored"]]
    requested = strategy["preferred"] or item.get("primary_id")
    if requested:
        peers = [row for row in peers if row["id"] == requested]
    if len(peers) != 1:
        raise ValueError("请为研究驱动选题指定唯一的可用主参考")
    return peers[0]


def build(item, evidence, strategy):
    sources = [row for row in evidence if row["id"] in item["source_ids"]]
    primary = _main(item, sources, strategy)
    study = primary["peer_study"] if primary else {}
    observed = study.get("card", {})
    scene = observed.get("scene")
    if scene not in SCENES:
        scene = label(item.get("scene")) or strategy["scene"]
    if scene not in SCENES:
        raise ValueError("选题未明确创作类型")
    if strategy["scene"] != AUTO and scene != strategy["scene"]:
        raise ValueError("主参考类型与账号指定场景不一致")
    need = observed.get("need") or label(item.get("need"))
    if need not in NEEDS:
        need = "记录" if scene in ("日常记录", "趣事分享", "经验分享") else "无需补充"
    primary_id = primary["id"] if primary else ""
    facts = [row["id"] for row in sources if not row.get("peer_study") and row["id"] != primary_id]
    if not primary and not facts:
        raise ValueError("当前创作依据需要可用的非研究资料")
    card = dict(version=1, mode=strategy["mode"], stamp=strategy["stamp"], scope=strategy.get("scope"), scene=scene,
                intent=observed.get("intent") or label(item.get("intent")) or profiles.VALUE[scene],
                focus=observed.get("focus") or label(item.get("focus")) or item["title"],
                need=need, avoid=observed.get("avoid") or label(item.get("avoid")),
                primary_id=primary_id, primary_title=label(primary["title"]) if primary else "",
                technique=label(study.get("technique")), peer_revision=identity(study) if primary else "",
                peer_visual=observed.get("visual", "未核验"), peer_day=study.get("day", ""),
                evidence_versions={row["id"]: row.get("organization_id") for row in sources if row["id"] in facts or row is primary},
                facts=facts, observation="", asset_id="", consent={}, limit=strategy["limit"])
    if strategy["mode"] == "example":
        card["example_scenes"] = strategy["example_scenes"]
    if observed.get("rhythm"):
        card["rhythm"] = observed["rhythm"]
    if observed.get("image_role") and observed.get("pages") and need == "实拍":
        card["image_role"] = observed["image_role"]
    return finalize(card)


def finalize(card):
    card = dict(card)
    risk = RISK.search(card["focus"] + card["intent"])
    expert = card["mode"] == "expert" or card["scene"] in ("知识科普", "产品介绍") or card["need"] == "专业依据" or risk
    card["route"] = "light" if not expert and card["scene"] in profiles.CASUAL else "professional"
    missing = ""
    if card["mode"] == "example" and card["scene"] not in card.get("example_scenes", []):
        missing = "请启用一篇允许参考正文的同类型范文"
    elif expert and not card["facts"]:
        missing = "需要独立可靠的专业资料，同行手法不能作为事实依据"
    elif card["need"] == "实拍" and not (card["asset_id"] and card["observation"]):
        missing = "请选取获授权实拍并确认画面细节"
    elif (card["need"] == "记录" or card["asset_id"]) and not card["observation"]:
        missing = "请补充亲自确认的真实观察或记录"
    card["missing"] = missing
    if "sharing" in card:
        topic_value.refresh(card)
    card["revision"] = identity({k: v for k, v in card.items() if k != "revision"})
    return card


def _assessed(rows, evidence, strategy):
    for item in rows:
        try:
            card = build(item, evidence, strategy)
        except ValueError:
            continue
        card = finalize(dict(card, sharing=topic_value.assessment(item)))
        ids = list(filter(None, [card["primary_id"], *card["facts"]]))
        yield {**{k: v for k, v in item.items() if k != "sharing"}, "source_ids": ids, "creative_brief": card}


def ranked(rows, evidence, strategy, history, published, *, skipped=None, used_angles=()):
    seen = {item["title"].strip().casefold() for item in published}
    angles = set(used_angles)
    buckets = defaultdict(list)
    held = []
    order = {state: i for i, state in enumerate((topic_value.READY, topic_value.ASK, topic_value.MISSING, topic_value.SKIP))}
    for item in sorted(_assessed(rows, evidence, strategy),
                       key=lambda row: (order[row["creative_brief"]["sharing"]["state"]], -row.get("score", 0))):
        card = item["creative_brief"]
        angle = topic_value.angle(card)
        title = item["title"].casefold()
        if title in seen or title == card["primary_title"].casefold() or angle in angles:
            if skipped is not None:
                reason = "同一批素材已有重复的表达角度，请换一个具体看点。" if angle in angles else "与参考或已有题目标题重复。"
                skipped.append(dict(item, creative_brief=topic_value.duplicate(card, reason), manual_only=True))
            continue
        if topic_value.ready(card):
            buckets[card["scene"]].append(item)
        else:
            held.append(dict(item, manual_only=not card["missing"] or not strategy["ratios"][card["scene"]]))
        seen.add(title)
        angles.add(angle)
    ranked_rows = arrange(buckets, strategy["ratios"], history)
    for scene, rows in buckets.items():
        if not strategy["ratios"][scene]:
            ranked_rows.extend(dict(row, manual_only=True) for row in rows)
    return ranked_rows + held


def arrange(buckets, ratios, history):
    history = list(history)
    result = []
    for pending in (False, True):
        while True:
            order = profiles.order(ratios, history)
            selected = next((row for scene in order for row in buckets.get(scene, [])
                             if bool(row["creative_brief"]["missing"]) == pending), None)
            if not selected:
                break
            scene = selected["creative_brief"]["scene"]
            buckets[scene].remove(selected)
            result.append(selected)
            history.insert(0, scene)
    return result


def assets(db):
    rows = db.execute("SELECT id,data FROM objects WHERE kind='asset' ORDER BY rowid DESC")
    result = []
    for key, raw in rows:
        value = json.loads(raw)
        if asset_consent.approved(value) and not any(value.get(field) for field in (
                "generated_typography", "generated_magazine", "generated_visual_art", "designer_background",
                "designer_cover", "debug_id")):
            result.append({"id": key, "name": value.get("name") or key[:10]})
        if len(result) == 100:
            break
    return result


def lock(store, db, card, changes):
    if not isinstance(changes, dict) or set(changes) - {"observation", "asset_id", "confirmed", "focus", "intent", "avoid", "limit", "title", "scene", "need"}:
        raise ValueError("请从当前选题重新核对创作卡")
    card = dict(card)
    if "scene" in changes:
        if changes["scene"] not in SCENES:
            raise ValueError("创作类型无效")
        card["scene"] = changes["scene"]
    if "need" in changes:
        if changes["need"] not in NEEDS or (card["need"] != "无需补充" and changes["need"] != card["need"]):
            raise ValueError("不能移除原创素材要求")
        card["need"] = changes["need"]
    for field in ("focus", "intent", "avoid"):
        if field in changes:
            card[field] = profiles.text(changes[field])
    if not card["focus"] or not card["intent"]:
        raise ValueError("请确认本篇目的和重点")
    if "limit" in changes:
        limit = changes["limit"]
        if type(limit) is not int or not 0 <= limit <= 900:
            raise ValueError("篇幅上限应在 0–900 之间")
        card["limit"] = limit
    if "observation" in changes or "asset_id" in changes:
        card["observation"] = profiles.text(changes.get("observation", ""), 300)
        key = changes.get("asset_id", "")
        if (key or card["observation"]) and changes.get("confirmed") is not True:
            raise ValueError("请确认这是自己的真实观察或画面")
        if key and key not in {asset["id"] for asset in assets(db)}:
            raise ValueError("请重新选择获授权的个人素材")
        card["asset_id"] = key
        card["consent"] = asset_consent.revisions(db, {"asset_ids": [key]}, store) if key else {}
        if card["consent"] is None:
            raise ValueError(asset_consent.CHANGED)
    card = finalize(card)
    topic_value.keep(card)
    return finalize(card)


def check_binding(store, db, policy, card):
    from .writing_preferences import binding
    if card["scope"] != identity(*binding(store, db, policy, "xiaohongshu")):
        raise ValueError("创作卡对应的账号已变化，请切换回原账号核对")
    if card["asset_id"]:
        current = asset_consent.revisions(db, {"asset_ids": [card["asset_id"]]}, store)
        if current != card["consent"]:
            raise ValueError(asset_consent.CHANGED)


def _review_sources(db, policy, content, card):
    from .publication_sources import document
    from .retained_citations import retained, saved_notes

    evidence = {row["id"]: row for row in content.get("organized_evidence", [])}
    for key in dict.fromkeys(content["source_ids"]):
        if key not in card["evidence_versions"]:
            continue
        try:
            source, _ = document(db, policy, key, content.get("debug_id"))
            text = source["text"]
        except ValueError:
            # Cleanup preserves the existing edition, never permission to reopen deleted text.
            edition = retained(db, policy, content, key)
            if not edition:
                raise
            prior = evidence.get(key, {})
            text = saved_notes(prior) if prior.get("organization_id") == edition and key in card["facts"] else ""
        yield {"id": key, "text": text}


def _problem(store, db, policy, content):
    from .creative_writing import card_of, issue
    card = card_of(content)
    if card:
        check_binding(store, db, policy, card)
        if gap := issue(content, card, _review_sources(db, policy, content, card)):
            quote, problem, suggestion = gap
            prefix = f"「{quote[:80]}」" if quote else ""
            return prefix + problem + "，" + suggestion
    return ""


def check_release(store, db, policy, content):
    if problem := _problem(store, db, policy, content):
        raise ValueError(problem)


def assess_edit(store, db, policy, content):
    # A factual correction can be saved unfinished. Account or consent errors must abort the write.
    if problem := _problem(store, db, policy, content):
        content.update(ready=False, state="needs_material", quality={"pass": False, "reason": problem})


def visible_record(store, db, policy, content, card):
    from .writing_preferences import binding
    from .organization import usable_for_writing
    if card["scope"] != identity(*binding(store, db, policy, "xiaohongshu")):
        content["selected_topic"] = {"title": content["selected_topic"]["title"]}
        content.setdefault("creative_unavailable", "请切回写稿时的账号查看创作卡")
        return
    previous = db.execute("SELECT json_extract(data,'$.content.title'),json_extract(data,'$.content.body') "
                          "FROM objects WHERE kind='content_edit_history' AND json_extract(data,'$.content_id')=? "
                          "AND json_extract(data,'$.content.selected_topic.creative_brief.revision')=? "
                          "AND (json_extract(data,'$.content.title')!=? OR json_extract(data,'$.content.body')!=?) "
                          "ORDER BY rowid DESC LIMIT 1",
                          (content["id"], card["revision"], content["title"], content["body"])).fetchone()
    if previous:
        content["creative_previous"] = dict(title=previous[0], body=previous[1])
    if not content.get("publication_state") and not content.get("material_problem"):
        try:
            check_release(store, db, policy, content)
        except ValueError as exc:
            content["material_problem"] = str(exc)
    if card["primary_id"]:
        ref = dict(id=card["primary_id"], organization_id=card["evidence_versions"][card["primary_id"]])
        if not usable_for_writing(db, store, policy, ref):
            content["creative_unavailable"] = "主参考已变更或不可访问，仅保留写稿时的应用记录"


def require(store, policy, topic, evidence):
    strategy = profiles.read(store, policy)
    card = (topic or {}).get("creative_brief")
    if not strategy and not card:
        return None
    if not strategy or not card or card.get("stamp") != strategy["stamp"] or card != finalize(card):
        raise StageSkipped("创作依据、账号或策略已变化，请重新生成并选择创作卡")
    if card["missing"]:
        raise StageSkipped("待补素材：" + card["missing"])
    rows = {row["id"]: row for row in evidence}
    if set(topic["source_ids"]) != set(card["evidence_versions"]) or any(
        key not in rows or rows[key]["organization_id"] != revision for key, revision in card["evidence_versions"].items()
    ):
        raise StageSkipped("创作卡引用的资料版本已变化，请重新选题")
    if card["primary_id"]:
        study = rows.get(card["primary_id"], {}).get("peer_study")
        if not study or identity(study) != card["peer_revision"]:
            raise StageSkipped("主参考已变化，请重新研究或选择")
    with store.connection() as db:
        try:
            check_binding(store, db, policy, card)
        except ValueError as error:
            raise StageSkipped(str(error)) from error
    return strategy
