"""Opt-in creative strategy within the existing topic/platform/account preference binding."""
from collections import Counter

from .lesson_privacy import sensitive
from .operator_memory import identity
from .outcomes import StageSkipped
from .writing_style import SCENES

MODES = {"legacy": "沿用现有", "auto": "自主创作", "peer": "运营研究驱动", "example": "范文驱动", "expert": "专业资料驱动"}
CASUAL = ("日常记录", "趣事分享", "互动求助")
MIX = dict(zip(SCENES, (30, 25, 25, 15, 5, 0)))
PRO = dict(zip(SCENES, (0, 0, 10, 30, 45, 15)))
VALUE = dict(zip(SCENES, ("真实瞬间", "反差留白", "容易回应", "真实做法", "证据与解释", "可核实卖点")))
DIMENSIONS = (
    {"key": "fit", "label": "账号契合", "max": 25},
    {"key": "material", "label": "素材匹配", "max": 25},
    {"key": "novelty", "label": "近期差异", "max": 20},
    {"key": "value", "label": "类型价值", "max": 30},
)


def text(value, limit=160):
    if not isinstance(value, str) or len(value) > limit or sensitive(value):
        raise ValueError(f"请填写 {limit} 字以内的创作描述，不含网址、联系方式或凭据")
    return value.strip()


def validate(value):
    if not isinstance(value, dict) or value.get("mode") not in MODES:
        raise ValueError("请选择创作依据")
    mode = value["mode"]
    ratios = value.get("ratios", PRO if mode == "expert" else MIX)
    if not isinstance(ratios, dict) or set(ratios) != set(SCENES) or any(
        type(n) is not int or n < 0 or n > 100 for n in ratios.values()
    ) or sum(ratios.values()) != 100:
        raise ValueError("六类内容比例请填写非负整数，合计 100%")
    cap = value.get("limit", 0)
    if type(cap) is not int or not 0 <= cap <= 900:
        raise ValueError("请将篇幅上限设为 1–900 字，或用 0 表示随类型决定")
    study_images = value.get("study_images", False)
    vision = value.get("vision", False)
    if type(vision) is not bool or type(study_images) is not bool or (vision and not study_images):
        raise ValueError("研究配图读取和模型分析需要分别授权")
    return dict(mode=mode, ratios=ratios, limit=cap, persona=text(value.get("persona", "")),
                background=text(value.get("background", ""), 300), avoid=text(value.get("avoid", "")),
                study_images=study_images and mode == "peer", vision=vision and mode == "peer")


def _reference(db, policy, current, body):
    from .agent_evidence import eligible_source
    from .policy import local_day

    choice, key = body.get("choice"), body.get("source_id")
    if not isinstance(key, str) or not key or choice not in ("prefer", "ignore", "reset") or current.get("creation", {}).get("mode") != "peer":
        raise ValueError("研究选择无效")
    today = local_day(policy)
    if choice != "reset":
        try:
            _, revision = eligible_source(db, policy, key)
        except ValueError as error:
            raise ValueError("这篇作品已不可用，请重新选择") from error
        found = db.execute("SELECT 1 FROM objects WHERE kind='peer_insight' AND json_extract(data,'$.source_id')=? "
                           "AND json_extract(data,'$.organization_id')=? AND json_extract(data,'$.scope_topic') COLLATE ops_topic=? "
                           "AND json_extract(data,'$.debug_id') IS NULL AND (?='ignore' OR json_extract(data,'$.day')=?)",
                           (key, revision, policy["topic"], choice, today)).fetchone()
        if not found:
            raise ValueError("请选择当天已完成运营研究的作品")
    ignored = [item for item in current.get("ignored_sources", []) if item != key]
    if choice == "ignore":
        ignored.append(key)
    if choice == "prefer" or key == current.get("preferred_source"):
        current["preferred_source"] = key if choice == "prefer" else ""
        current["preferred_day"] = today
    current["ignored_sources"] = ignored


def _edit(current, body):
    from .training.memory import instruction

    scene = body.get("scene")
    if scene not in SCENES:
        raise ValueError("请选择修改示范的场景")
    before = instruction(body.get("before"))
    avoid = body.get("avoid_only", False)
    if type(avoid) is not bool or type(body.get("remove", False)) is not bool:
        raise ValueError("请选择保存示范或不喜欢的表达")
    if avoid and body.get("after"):
        raise ValueError("标记不喜欢的表达时请清空改法")
    after = "" if avoid else instruction(body.get("after"))
    if before == after:
        raise ValueError("请填写修改前后两种不同的表达")
    pair = dict(scene=scene, before=before, after=after)
    if avoid:
        pair["avoid_only"] = True
    previous = current.get("creative_edits", [])
    if body.get("remove"):
        current["creative_edits"] = [row for row in previous if row != pair]
        return
    pairs = [row for row in previous if (row["scene"], row["before"]) != (scene, before)]
    if len(pairs) >= 20:
        raise ValueError("最多保留 20 条修改示范，请先移除旧示范")
    current["creative_edits"] = [pair, *pairs]


def update(db, policy, current, body):
    if body.get("platform") != "xiaohongshu":
        raise ValueError("创作策略试点仅用于小红书")
    if body["action"] == "creation":
        current["creation"] = validate(body.get("creation"))
    elif body["action"] == "creative_reference":
        _reference(db, policy, current, body)
    elif body["action"] == "creative_edit":
        if not strategy(current):
            raise ValueError("请先在小红书创作偏好中启用创作策略")
        _edit(current, body)
    else:
        raise ValueError("未知的创作设置")
    current["creation_version"] = current.get("creation_version", 0) + 1


def view(current, policy=None):
    from .policy import local_day
    preferred = current.get("preferred_source", "")
    if preferred and policy and current.get("preferred_day") != local_day(policy):
        preferred = ""
    return {"creation": current.get("creation", validate({"mode": "legacy"})),
            "creation_version": current.get("creation_version", 0),
            "creative_edits": current.get("creative_edits", []),
            "preferred_source": preferred,
            "suggest_peer": bool(policy and "creation" not in current and
                                 {key for key, enabled in policy["modules"].items() if enabled} == {"peer_study", "topics", "content"}),
            "ignored_sources": current.get("ignored_sources", [])}


def strategy(current, policy=None):
    if current.get("creation", {}).get("mode", "legacy") == "legacy":
        return None
    fields = view(current, policy)
    stamp = identity("creative-v1", current["key"], current["revision"], fields, current["values"])
    return {**fields["creation"], "stamp": stamp, "scope": current["key"],
            "preferred": fields["preferred_source"], "ignored": fields["ignored_sources"],
            "edits": fields["creative_edits"], "scene": current["values"].get("scene", "自动判断")}


def read(store, policy, db=None):
    from .writing_preferences import binding, _load
    if db is None:
        with store.connection() as conn:
            return read(store, policy, conn)
    key = identity(*binding(store, db, policy, "xiaohongshu"))
    row = _load(db, key)
    if row and row.get("creation", {}).get("mode", "legacy") != "legacy":
        from .writing_preferences import read as preferences
        current = preferences(store, db, policy, "xiaohongshu")
        profile = strategy(current, policy)
        if profile["mode"] == "example":
            from .training.materials import writing_examples
            from .writing_style import examples
            refs = examples(db, current) + writing_examples(db, current, policy, "xiaohongshu")
            profile["example_scenes"] = sorted({item["scene"] for item in refs if item["scene"] in SCENES and item.get("body")})
            profile["stamp"] = identity(profile["stamp"], refs)
        return profile
    return None


def recent(store, scope, day):
    with store.connection() as db:
        rows = db.execute("""
            SELECT coalesce(json_extract(data,'$.revision_root_id'),id), json_extract(data,'$.writing_skill.scene')
            FROM objects AS draft WHERE kind='content' AND json_extract(data,'$.debug_id') IS NULL
            AND json_extract(data,'$.writing_skill.scope')=?
            AND (json_extract(data,'$.day')=? OR EXISTS (
                SELECT 1 FROM objects AS rel WHERE rel.kind='content_release'
                AND json_extract(rel.data,'$.content_id')=draft.id AND json_extract(rel.data,'$.state')!='cancelled')
                OR EXISTS (SELECT 1 FROM actions AS act WHERE act.kind='publish'
                AND act.state IN ('published','confirmed') AND json_extract(act.data,'$.content.id')=draft.id))
            ORDER BY created DESC, rowid DESC LIMIT 100""", (scope, day))
        history = {}
        for root, scene in rows:
            if scene in SCENES:
                history.setdefault(root, scene)
            if len(history) == 20:
                break
    return list(history.values())


def order(ratios, history):
    recent_types = history[:20]
    counts = Counter(recent_types)
    return sorted((scene for scene in SCENES if ratios[scene]), key=lambda scene: (
        recent_types[:2] == [scene, scene], counts[scene] * 100 - ratios[scene] * (len(recent_types) + 1)))


def planning(store, policy, day, strategy, evidence):
    if not strategy:
        return {}
    history = recent(store, strategy["scope"], day)
    if strategy["mode"] == "example":
        eligible = strategy["example_scenes"]
        if not eligible or (strategy["scene"] != "自动判断" and strategy["scene"] not in eligible):
            raise StageSkipped("待补素材：请在范文库启用一篇同类型、允许参考正文的范文")
    if strategy["mode"] != "peer" and not any(not row.get("peer_study") for row in evidence):
        raise StageSkipped("当前只有同行研究，缺少独立资料。可选择运营研究驱动或补充本主题资料")
    if strategy["mode"] == "peer":
        if not policy["modules"].get("peer_study"):
            raise StageSkipped("研究驱动需要开启运营研究，请调整计划或更换创作依据")
        available = [item for item in evidence if item.get("peer_study") and item["id"] not in strategy["ignored"]]
        if not available:
            raise StageSkipped("没有可用的主参考，请先运行运营研究或更换创作依据")
        if strategy["preferred"] and not any(row["id"] == strategy["preferred"] for row in available):
            raise StageSkipped("指定的主参考本轮不可用，请在运营研究中重新选择")
    return {"mode": MODES[strategy["mode"]], "persona": strategy["persona"], "avoid": strategy["avoid"],
            **({"example_scenes": eligible} if strategy["mode"] == "example" else {}),
            "scene": strategy["scene"], "preferred": strategy["preferred"], "recent": history,
            "scene_order": order(strategy["ratios"], history), "scene_value": VALUE, "dimensions": DIMENSIONS}
