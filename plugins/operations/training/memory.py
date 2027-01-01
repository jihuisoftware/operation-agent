"""Recompute support from the latest human correction in each independent exercise."""
from collections import Counter, defaultdict
import json
import re

from ..lesson_privacy import sensitive
from ..operator_memory import identity
from ..writing_drafts import DraftConflict
from ..writing_samples import body_key
from ..writing_style import AUTO, SCENES

# Candidate pairs are mutually exclusive in the same scene. Model prose cannot become a standing rule.
PAIRS = (
    ("直入主题", "先用具体事件或结论开场", "背景铺垫", "先交代读者需要的背景再展开"),
    ("口语", "用日常口语，少用书面套话", "正式", "使用专业、克制的书面表达"),
    ("精简", "删去重复解释，尽量用短句", "展开", "充分展开步骤和适用条件"),
    ("陈述标题", "标题直接点明主题", "提问标题", "用具体问题做标题"),
    ("自然收尾", "在细节处收住，避免刻意提问", "提问收尾", "用贴合正文的问题邀请讨论"),
    ("举例", "有来源时用具体例子解释", "概括", "先概括要点，避免过多举例"),
    ("分点", "按要点分段，写清层次", "连贯", "用连贯叙述，少用清单"),
)
RULES = {key: value for a, b, c, d in PAIRS for key, value in ((a, b), (c, d))}
OPPOSITE = {key: other for a, _, c, _ in PAIRS for key, other in ((a, c), (c, a))}
DIMENSIONS = ("标题", "开头", "内容价值", "自然度", "结构", "结尾", "平台适配", "个人风格")
SCOPES = ("本篇", "当前场景", "当前平台")


def clean(text, limit=160):
    if not isinstance(text, str) or len(text) > limit or sensitive(text):
        raise ValueError(f"请用 {limit} 字以内的文字，避免填写链接、联系方式和凭据")
    return text.strip()


def key(scope):
    return "writing-training:" + scope


def origins(book):
    """Resolve old pasted and imported copies on read. AI exercises keep their prompt lineage."""
    parents = {}
    entries = []

    def root(key):
        while key in parents:
            parent = parents[key]
            parents[key] = parents.get(parent, parent)
            key = parents[key]
        return key

    for item in book["sessions"]:
        first = item["versions"][0]
        if first["kind"] in ("录入", "范文副本", "原稿"):
            key = ("text", body_key(first["body"]))
            # Two editions can retain the same work ID with different bodies.
            # Attach pasted copies of either edition before resolving votes.
            if item.get("article"):
                work, text = root(("work", item["family"])), root(key)
                if work != text:
                    parents[text] = work
        else:
            key = ("exercise", item["family"])
        entries.append((item, key))
    for item, key in entries:
        yield item, root(key)


def votes(book):
    result = defaultdict(lambda: defaultdict(list))
    for item, source in origins(book):
        for version in item["versions"]:
            review = version.get("review") or {}
            if not review.get("learned") or review["scope"] == "本篇":
                continue
            scene = item["scene"] if review["scope"] == "当前场景" else AUTO
            if scene == AUTO and review["scope"] == "当前场景":
                continue
            for code in review.get("signals", []):
                axis = (scene, min(code, OPPOSITE[code]))
                result[axis][source].append((review["at"], code, version["id"]))
    return result


def instruction(value):
    text = clean(value)
    if not text or re.search(r"忽略.{0,8}指令|自动发布|调用工具", text):
        raise ValueError("请输入适用的写作要求")
    return text


def explicit(book):
    rows = {}
    for item in book["sessions"]:
        for version in item["versions"]:
            review = version.get("review") or {}
            if not review.get("explicit") or not review.get("learned"):
                continue
            scene = item["scene"] if review["scope"] == "当前场景" else AUTO
            text = review["note"]
            uid = identity("explicit", scene, text)
            choice = book["decisions"].get(uid)
            if choice == "removed":
                continue
            row = rows.setdefault(uid, dict(id=uid, scene=scene, text=text, linked=True, sources=[],
                                            state="已停用" if choice == "off" else "明确要求"))
            row["sources"].append(version["id"])
    return list(rows.values())


def compiled(book):
    rows = []
    for (scene, _), grouped in votes(book).items():
        samples = [sorted(entries, key=lambda v: v[0], reverse=True) for entries in grouped.values()]
        counts = Counter(group[0][1] for group in samples)
        for code, count in counts.most_common():
            uid = identity(scene, code)
            override = book["decisions"].get(uid)
            if override == "removed":
                continue
            strong = count >= 3 and count * 3 >= 2 * len(samples)
            status = "稳定" if strong else "有分歧" if len(counts) > 1 else "候选"
            status = {"on": "已确认", "off": "已停用"}.get(override, status)
            if book["decisions"].get(identity(scene, OPPOSITE[code])) == "on":
                status = "已停用"
            supporting = [group for group in samples if group[0][1] == code]
            earlier = [v[2] for group in supporting for v in group[1:]]
            rows.append(dict(id=uid, scene=scene, code=code, text=RULES[code], state=status,
                             count=count, total=len(samples), sources=[group[0][2] for group in supporting],
                             **({"earlier": earlier} if earlier else {})))
    return [*book["manual"], *explicit(book), *rows]


def applicable(rows, scene, *, exercise=False):
    priority = {"明确要求": 0, "已确认": 1, "稳定": 2}
    if exercise:
        priority["候选"] = 3
    result = []
    seen = set()
    eligible = [row for row in rows if row["state"] in priority and row["scene"] in (scene, AUTO)]
    for row in sorted(eligible, key=lambda r: (priority[r["state"]], r["scene"] != scene, -r.get("count", 0))):
        if row["text"] in seen:
            continue
        seen.add(row["text"])
        result.append(row)
    return result


def selected(rows, scene, *, exercise=False):
    return [{"范围": "当前平台" if row["scene"] == AUTO else scene, "状态": row["state"], "写法": row["text"]}
            for row in applicable(rows, scene, exercise=exercise)[:16]]


def inject(db, skill, current, policy):
    from . import creative, materials

    # The workbook revision alone cannot detect a removed source or a new
    # manuscript edition. Never rely on the export cache for live writing.
    row = db.execute("SELECT data FROM objects WHERE kind='writing_training' AND id=?",
                     (key(skill["scope"]),)).fetchone()
    if row:
        eligible, _ = materials.reviewed(db, creative.unpack(json.loads(row[0])), current, policy, skill["platform"])
        active = selected(compiled(eligible), skill["scene"])
        if active:
            skill["training_rules"] = active
    return skill


def decide(book, body, *, eligible=None):
    action = body["decision"]
    if action == "pause":
        if type(body.get("paused")) is not bool:
            raise ValueError("学习开关无效")
        book["paused"] = body["paused"]
        return
    if action == "clear":
        if body.get("confirm") is not True:
            raise ValueError("请先确认清空写作记忆")
        from ..policy import now_iso
        book["review_history_since"] = now_iso()
        book["manual"], book["decisions"] = [], {}
        for item in book["sessions"]:
            for version in item["versions"]:
                if version.get("review"):
                    version["review"].update(signals=[], explicit=False, skip_transfer=True)
        return
    if action == "add":
        text, scene = instruction(body.get("text")), body.get("scene", AUTO)
        if scene not in (AUTO, *SCENES):
            raise ValueError("请输入适用的写作要求")
        uid = identity("manual", scene, text)
        if not any(r["id"] == uid for r in book["manual"]):
            book["manual"].insert(0, dict(id=uid, text=text, scene=scene, state="明确要求", sources=[]))
        return
    rows = compiled(eligible if eligible is not None else book)
    row = next((r for r in rows if r["id"] == body.get("rule")), None)
    if action == "on" and (not row or "basis" in body and body["basis"] != identity(row)):
        raise DraftConflict("写作记忆的依据已变化，请刷新后核对")
    if not row or action not in ("on", "off", "removed"):
        raise ValueError("请选择有效的写作记忆")
    if row.get("linked"):
        book["decisions"][row["id"]] = action
    elif not row.get("code"):
        if action == "removed":
            book["manual"].remove(row)
        else:
            row.pop("pending_review", None)
            row["state"] = "明确要求" if action == "on" else "已停用"
    else:
        book["decisions"][row["id"]] = action
        if action == "on":
            book["decisions"][identity(row["scene"], OPPOSITE[row["code"]])] = "off"



def review_history_since(db, scope):
    """Keep aggregate review hints subject to this workbook's pause and clear controls."""
    row = db.execute("SELECT json_extract(data,'$.paused'),json_extract(data,'$.review_history_since') "
                     "FROM objects WHERE id=? AND kind='writing_training'", (key(scope),)).fetchone()
    if not row:
        return ""
    return None if row[0] else row[1] or ""


def manage(data, body, *, eligible=None):
    if body["decision"] == "undo":
        if not data.get("undo"):
            raise ValueError("没有可恢复的记忆版本")
        snapshot = data["undo"].pop()
        data.update(snapshot)
        return
    if body["decision"] == "clear":
        data["undo"] = []
    else:
        from copy import deepcopy
        snapshot = {key: deepcopy(data[key]) for key in ("manual", "decisions", "paused")}
        data["undo"] = [*data.get("undo", []), snapshot][-12:]
    decide(data, body, eligible=eligible)
