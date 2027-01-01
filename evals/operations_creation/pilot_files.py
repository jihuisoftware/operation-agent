"""Frozen inputs and separate local answer keys. No credentials, network or provider calls."""
import base64
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
from random import SystemRandom
from uuid import uuid4
from unicodedata import normalize

from .cases import CASES
from .compare import encode
from .pilot_cases import templates
from .pilot_score import require, STAGES

STAGES_ZH = {"screen": "候选标注", "title": "标题盲选", "writing": "新稿盲评"}
SIZES = {"screen": 12, "title": 6, "writing": 10}
ARMS = {"title": ("无标题", "有标题"), "writing": ("新版", "基线")}


def read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(data, dict), "文件应为 JSON 对象")
    return data


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def save(path, value):
    raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    if path.exists():
        require(path.read_text(encoding="utf-8") == raw, f"{path.name} 已存在且内容不同，请另建批次")
        return
    with path.open("x", encoding="utf-8") as out:
        out.write(raw)


def locked(folder, name, data):
    key = folder / name
    if not key.exists():
        save(key, dict(data, trial=digest(data)))
    frozen = read(key)
    trial = frozen.pop("trial", None)
    require(digest(frozen) == trial and frozen == data, "冻结的输入或评审顺序已变化，请核对原批次")
    return dict(frozen, trial=trial)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _photo(root, name):
    from PIL import Image

    require(_text(name) and not Path(name).is_absolute(), "请用相对于清单的本地图片路径")
    path = (root / name).resolve()
    require(path.is_relative_to(root) and path.is_file(), "图片必须位于清单目录内")
    require(0 < path.stat().st_size <= 16 * 1024 * 1024, "单张评审图片应在 16 MB 以内")
    raw = path.read_bytes()
    with Image.open(BytesIO(raw)) as image:
        require(image.format in ("PNG", "JPEG", "WEBP") and getattr(image, "n_frames", 1) == 1,
                "仅支持静态 PNG、JPEG、WebP 图片")
        mime = Image.MIME[image.format]
        image.verify()
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def _title_key(title):
    return "".join(ch for ch in normalize("NFKC", title).casefold() if ch.isalnum())


def materials(path, stage):
    data = read(path)
    require(data.get("authorized_images") is True, "请先核对所用图片及素材授权")
    rows = data.get("cases")
    originals = templates()[stage]
    require(isinstance(rows, list) and len(rows) == len(originals), "题数不完整")
    seen = {_title_key(row[1]) for row in CASES}
    seen.update(_title_key(row["task"]) for part, cases in templates().items() if part != stage for row in cases)
    result = []
    for row, template in zip(rows, originals, strict=True):
        require(isinstance(row, dict) and set(row) == set(template) and row["id"] == template["id"],
                "题目字段、编号或顺序有误")
        require(all(_text(row[k]) for k in row if k != "images"), "请填全题意与素材")
        title = _title_key(row["task"])
        require(title and title not in seen, "题目重复或复用了其他阶段的题目")
        seen.add(title)
        images = row["images"]
        require(isinstance(images, list) and 1 <= len(images) <= 18, "每题需有对应的 1 到 18 张已授权图片")
        photos = [_photo(path.resolve().parent, name) for name in images]
        require(len(set(photos)) == len(photos), "同一篇不能重复选用相同图片")
        result.append(dict(row, images=photos))
    return result


def freeze_writing(path, session):
    settings = read(path).get("settings")
    fields = {"model", "model_version", "account_style", "title_rule", "call_limit", "currency", "新版", "基线"}
    require(isinstance(settings, dict) and set(settings) == fields
            and all(_text(settings[k]) for k in fields - {"call_limit"}), "请固定模型、版本、两套代码、偏好和标题条件")
    require(type(settings["call_limit"]) is int and settings["call_limit"] > 0 and settings["新版"] != settings["基线"],
            "调用上限必须为正整数，两套代码版本须不同")
    frozen = []
    for case in materials(path, "writing"):
        frozen.append(dict(case, input_id=digest([session, case, settings])))
    return dict(stage="writing", settings=settings, cases=frozen, session=session)


def _validate_calls(calls, limit):
    require(isinstance(calls, list) and len(calls) <= limit, "调用超出冻结上限或缺少调用清单")
    for row in calls:
        require(isinstance(row, dict) and set(row) == {"stage", "ok", "tokens", "cost"}
                and row["stage"] in STAGES and type(row["ok"]) is bool, "调用记录格式无效")
        tokens, cost = row["tokens"], row["cost"]
        require(tokens is None or type(tokens) is int and tokens >= 0, "用量应为非负整数或 null")
        require(cost is None or type(cost) in (int, float) and math.isfinite(cost) and cost >= 0,
                "费用应为非负数或 null")


def _draft(value):
    return isinstance(value, dict) and set(value) == {"title", "body"} and all(_text(t) for t in value.values())


def _arm(value, case, settings, name):
    fields = {"status", "initial", "final", "calls", "input_id", "revision", "hard_failure"}
    require(isinstance(value, dict) and set(value) == fields, "每版只接受一份初稿、终稿及完整调用记录")
    require(value["input_id"] == case["input_id"] and value["revision"] == settings[name], "两版输入或代码版本不匹配")
    require(type(value["hard_failure"]) is bool, "请核对是否有严重的事实、授权或重复提交问题")
    _validate_calls(value["calls"], settings["call_limit"])
    status = value["status"]
    require(status in ("ok", "failed", "timeout"), "必须记录成稿、失败或超时")
    if status == "ok":
        require(_draft(value["initial"]) and _draft(value["final"]), "请保留第一份有效初稿与最终稿")
        require(any(call["ok"] and call["stage"] == "写稿" for call in value["calls"]), "成稿缺少写稿回执")
    else:
        require(value["final"] is None and (value["initial"] is None or _draft(value["initial"])),
                "失败或超时不能补填终稿")
    return value


def writing_cases(plan, results):
    pairs = results.get("pairs")
    require(results.get("plan") == plan["trial"] and isinstance(pairs, list)
            and len(pairs) == SIZES["writing"], "输入批次不符或缺少对照组")
    cases = []
    for case, pair in zip(plan["cases"], pairs, strict=True):
        require(isinstance(pair, dict) and set(pair) == {"id", "新版", "基线"} and pair["id"] == case["id"],
                "题目或版本不完整")
        arms = {name: _arm(pair[name], case, plan["settings"], name) for name in ARMS["writing"]}
        cases.append({**case, **arms})
    return cases


def keyfile(folder, stage):
    return folder / ("key-" + stage + ".json")


def load_key(folder, stage):
    trial = read(keyfile(folder, stage))
    require(trial.get("stage") == stage and len(trial.get("cases", [])) == SIZES[stage], "题目数量或评审类型有误")
    expected = trial.pop("trial", None)
    require(expected == digest(trial), "本地底稿或盲评顺序不符，不可重新抽签")
    if stage in ARMS:
        order = trial["order"]
        require(all(type(n) is int for n in order) and sorted(order) == sorted([0, 1] * (SIZES[stage] // 2)),
                "盲评位置不平衡")
    return dict(trial, trial=expected)


def _side(case, name):
    arm = case[name]
    if arm["status"] != "ok":
        return None
    return arm["final"]


def render(folder, stage, cases, *, settings=None, mode="recorded"):
    require(len(cases) == SIZES[stage], "题目数量不正确")
    key = keyfile(folder, stage)
    output = folder / (STAGES_ZH[stage] + ".html")
    if key.exists():
        saved = load_key(folder, stage)
        order, session = saved["order"], saved["session"]
    else:
        require(not output.exists(), "缺少原始顺序，不得为已有评审重新抽签")
        order, session = [], uuid4().hex
        if stage in ARMS:
            order = [0, 1] * (len(cases) // 2)
            SystemRandom().shuffle(order)
    trial = locked(folder, key.name, dict(stage=stage, cases=cases, order=order, session=session,
                                         settings=settings, mode=mode))
    display = []
    for index, case in enumerate(cases):
        view = {k: case[k] for k in ("id", "scene", "material", "images", "purpose", "avoid") if k in case}
        if stage != "title":
            view["task"] = case["task"]
        if stage in ARMS:
            names = ARMS[stage]
            view["sides"] = [_side(case, names[order[index] ^ side]) for side in (0, 1)]
        display.append(view)
    payload = dict(stage=stage, trial=trial["trial"], cases=display, demo=mode == "fixture")
    template = Path(__file__).with_name("pilot.html").read_text(encoding="utf-8")
    save(output, template.replace("__PAYLOAD__", encode(payload).replace("<", r"\u003c")))
    return output
