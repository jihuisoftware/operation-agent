"""Offline CLI for selection, title preference and paired writing in the second pilot."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from . import pilot_files as files, pilot_score as scoring
from .pilot_cases import templates
from .pilot_score import require


def initialize(folder):
    folder.mkdir(exist_ok=True, parents=True)
    cases = templates()
    output = files.render(folder, "screen", cases["screen"])
    settings = dict(model="", model_version="", account_style="", title_rule="显示公开标题",
                    call_limit=None, currency="", 新版="", 基线="")
    for stage in ("title", "writing"):
        path = folder / (stage + "-plan.json")
        if not path.exists():
            data = dict(authorized_images=False, cases=cases[stage])
            if stage == "writing":
                data["settings"] = settings
            files.save(path, data)
    return output


def seal(folder, votes):
    trial = files.load_key(folder, "screen")
    rows = scoring.labels(trial, votes)
    files.save(folder / "labels-private.json", dict(trial=trial["trial"], stage="screen", answers=rows))
    output = folder / "screen-input.json"
    files.save(output, {"trial": trial["trial"], "cases": trial["cases"]})
    files.save(folder / "screen-results-template.json", dict(trial=trial["trial"], mode=None,
               decisions=[dict(id=case["id"], state=None) for case in trial["cases"]]))
    return output


def titles(folder):
    cases = files.materials(folder / "title-plan.json", "title")
    for case in cases:
        case["有标题"] = dict(status="ok", final=dict(title=case["task"], body=case["body"]))
        case["无标题"] = dict(status="ok", final=dict(title="", body=case["body"]))
    return files.render(folder, "title", cases)


def _plan(folder):
    path = folder / "writing-frozen.json"
    session = files.read(path)["session"] if path.exists() else uuid4().hex
    data = files.freeze_writing(folder / "writing-plan.json", session)
    return files.locked(folder, path.name, data)


def freeze(folder):
    plan = _plan(folder)
    pairs = []
    for case in plan["cases"]:
        pair = {"id": case["id"]}
        for name in files.ARMS["writing"]:
            pair[name] = dict(input_id=case["input_id"], revision=plan["settings"][name],
                              status=None, initial=None, final=None, calls=[], hard_failure=None)
        pairs.append(pair)
    template = folder / "writing-results-template.json"
    files.save(template, dict(plan=plan["trial"], mode=None, pairs=pairs))
    return template


def writing(folder, results):
    require((folder / "writing-frozen.json").is_file() and (folder / "writing-results-template.json").is_file(),
            "请先冻结两版共同输入")
    plan = _plan(folder)
    require(results.get("mode") in ("recorded", "fixture"), "请标明正式记录或合成演练")
    cases = files.writing_cases(plan, results)
    return files.render(folder, "writing", cases, settings=plan["settings"], mode=results["mode"])


def report(folder, stage, source):
    trial = files.load_key(folder, stage)
    if stage == "screen":
        require(source.get("mode") in ("recorded", "fixture"), "请标明筛选记录类型")
        result = scoring.screen(trial, files.read(folder / "labels-private.json"), source)
        mode = source["mode"]
    else:
        result = scoring.compare(trial, source)
        mode = trial["mode"]
    result["记录类型"] = "合成演练，不能验收" if mode == "fixture" else "导入记录，需核对原始回执与本人选择"
    if stage == "writing":
        result["可进入人工复核"] = mode == "recorded" and result["达到偏好门槛"] and not result["暂停扩大"]
    return result


def main():
    parser = argparse.ArgumentParser(description="二期创作评审，只处理本地材料和导出的选择")
    parser.add_argument("operation", choices=("init", "seal", "screen", "titles", "freeze", "writing", "score-title", "score-writing"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--input", type=Path)
    args = parser.parse_args()
    simple = {"init": initialize, "titles": titles, "freeze": freeze}
    imports = {"seal": seal, "writing": writing}
    try:
        if args.operation in simple:
            require(not args.input, "本步骤只需要评审目录")
            print(simple[args.operation](args.folder))
            return
        require(args.input is not None, "请用 --input 指定输入文件")
        data = files.read(args.input)
        if args.operation in imports:
            print(imports[args.operation](args.folder, data))
        else:
            output = report(args.folder, args.operation.removeprefix("score-"), data)
            print(json.dumps(output, ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
