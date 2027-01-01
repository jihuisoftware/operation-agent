"""Bounded training evidence for a new manuscript, separate from its published text."""
import json

from .. import article_scores
from ..lesson_privacy import sensitive
from ..operator_memory import identity
from ..writing_style import AUTO, SCENES
from . import materials, memory


def _safe(text):
    if not text:
        return ""
    try:
        return memory.instruction(text)
    except ValueError:
        return ""


def _comments(review):
    notes = {}
    if note := _safe(review["note"]):
        notes["整体"] = [note]
    for mark in review.get("annotations", []):
        note = _safe(mark["note"])
        if note:
            field = "标题" if mark["field"] == "title" else "正文"
            notes.setdefault(field, []).append(field + "：" + note)
    for tag in review.get("tags", []):
        if tag in article_scores.KEEP:
            notes.setdefault("标签", []).append("保留：" + article_scores.KEEP[tag])
        elif tag in article_scores.CHANGE:
            notes.setdefault("标签", []).append("改进：" + article_scores.CHANGE[tag])
    return notes


def _sample(item, version):
    if (version["kind"] != "AI" or "reference" in version or item.get("article")
            or item.get("links") or item["mode"] in ("我的范文", "范文练习")):
        return None
    opening = version["body"][:220]
    if sensitive(opening) or not _safe(version["title"]):
        return None
    return {"scene": item["scene"], "title": version["title"], "body": opening,
            "score": version["review"]["score"]}


def _feedback(book, rules):
    usable = {(rule["scene"], rule["code"]) for rule in rules
              if rule.get("code") and rule["state"] in ("已确认", "稳定", "候选")}
    rows = []
    for item in book["sessions"]:
        for version in item["versions"]:
            review = version.get("review")
            if not review or not review.get("learned") or review["scope"] == "本篇" or review.get("skip_transfer"):
                continue
            scene = item["scene"] if review["scope"] == "当前场景" else AUTO
            if review.get("explicit") or any((scene, code) not in usable for code in review.get("signals", [])):
                continue
            sample = _sample(item, version) if review["score"] >= 4 else None
            notes = _comments(review)
            if notes or sample:
                rows.append(dict(scene=scene, genre=item["scene"], family=item["family"], at=review["at"], score=review["score"],
                                 title=_safe(version["title"]) or "训练稿", notes=notes, sample=sample))
    return sorted(rows, key=lambda row: row["at"], reverse=True)


def _references(feedback, scene):
    result, seen, samples = {}, set(), {}
    notes = []
    for row in feedback:
        if row["scene"] not in (AUTO, scene):
            continue
        family = row["family"]
        comments = []
        for field, values in row["notes"].items():
            if (family, field) not in seen:
                seen.add((family, field))
                comments.extend(values)
        if comments and len(notes) < 4:
            notes.append({"title": row["title"], "scene": row["genre"], "score": row["score"], "comments": comments[:4]})
        if family not in samples:
            samples[family] = row["sample"]
    if notes:
        result["training_feedback"] = notes
    ranked = sorted(filter(None, samples.values()), key=lambda row: (row["scene"] != scene, -row["score"]))
    if ranked:
        result["samples"] = ranked[:2]
    return result


def _for_scene(rules, feedback, scene):
    result = _references(feedback, scene)
    selected = [row for row in rules if row["scene"] in (scene, AUTO)]
    strong = memory.selected(selected, scene)
    if strong:
        result["training_rules"] = strong
    candidates = [row for row in selected if row["state"] == "候选"]
    if candidates:
        result["training_candidates"] = [
            {"写法": row["text"], "支持篇数": row["count"], "范围": "当前平台" if row["scene"] == AUTO else scene}
            for row in candidates[:6]
        ]
    return result


def prepare(db, current, policy, platform, *, all_scenes=False):
    row = db.execute("SELECT data FROM objects WHERE kind='writing_training' AND id=?",
                     (memory.key(current["key"]),)).fetchone()
    if not row:
        return {}
    from .creative import unpack
    book = unpack(json.loads(row[0]))
    eligible = []
    for item in book["sessions"]:
        if not any(version.get("review") for version in item["versions"]):
            continue
        try:
            materials.validate(db, policy, current, platform, item)
        except ValueError:
            continue
        eligible.append(item)
    book["sessions"] = eligible
    rules = memory.compiled(book)
    if book["paused"]:
        rules = [rule for rule in rules if rule["state"] != "候选"]
    rules.sort(key=lambda rule: (rule["state"] not in ("明确要求", "已确认"), -rule.get("count", 0)))
    feedback = [] if book["paused"] else _feedback(book, rules)
    scenes = (AUTO, *SCENES) if all_scenes or current["values"]["scene"] == AUTO else (current["values"]["scene"],)
    return {scene: plan for scene in scenes if (plan := _for_scene(rules, feedback, scene))}


def apply(skill, plans, scene, *, drafting=False):
    plan = plans.get(scene, {})
    for key in ("training_rules", "training_candidates", "training_feedback"):
        skill.pop(key, None)
        if key in plan:
            skill[key] = plan[key]
    if drafting and plan.get("samples"):
        chosen = skill.get("examples", [])
        skill["examples"] = [*chosen[:1], *plan["samples"], *chosen[1:]][:2]


def receipt(skill):
    examples = [{key: example[key] for key in ("scene", "title", "score") if key in example}
                for example in skill.get("examples", [])]
    return {**({"edits": skill["edit_pairs"]} if skill.get("edit_pairs") else {}),
            **({"avoided": skill["不要使用的表达"]} if skill.get("不要使用的表达") else {}),
            "rules": skill.get("training_rules", []), "candidates": skill.get("training_candidates", []),
            "feedback": skill.get("training_feedback", []), "examples": examples}


def save(store, signature, scope, report):
    store.put("training_application", {"report": report}, "training-application:" + identity(scope, signature))


def detail(store, db, policy, content):
    from ..writing_preferences import binding

    skill = content.get("writing_skill") or {}
    signature = content.get("production_input")
    if not signature or not skill.get("scope") or skill.get("platform") != "xiaohongshu":
        return None
    scope = identity(*binding(store, db, policy, "xiaohongshu"))
    if scope != skill["scope"]:
        return None
    row = db.execute("SELECT data FROM objects WHERE kind='training_application' AND id=?",
                     ("training-application:" + identity(scope, signature),)).fetchone()
    return json.loads(row[0])["report"] if row else None
