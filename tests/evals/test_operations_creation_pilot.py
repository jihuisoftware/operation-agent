"""Second-round protocol contracts using synthetic choices in isolated temporary folders."""
from copy import deepcopy
import json

import pytest
from PIL import Image

from evals.operations_creation import pilot, pilot_files as files, pilot_score
from evals.operations_creation.cases import CASES
from evals.operations_creation.pilot_cases import templates


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def prepared(root):
    pilot.initialize(root)
    for stage in ("title", "writing"):
        path = root / (stage + "-plan.json")
        document = files.read(path)
        document["authorized_images"] = True
        if stage == "writing":
            document["settings"].update(model="local-fixture", model_version="fixture-1", account_style="示例偏好",
                                        call_limit=2, currency="CNY", 新版="new-code", 基线="base-code")
        for i, case in enumerate(document["cases"]):
            name = case["id"] + ".png"
            Image.new("RGB", (12, 8), (i, 20, 80)).save(root / name)
            case["images"] = [name]
        write(path, document)
    return root


def pair_results(root):
    data = files.read(pilot.freeze(root))
    data["mode"] = "fixture"
    for pair in data["pairs"]:
        for name in files.ARMS["writing"]:
            side = pair[name]
            side.update(status="ok", initial={"title": "合成初稿", "body": "尚未修订"},
                        final={"title": "合成终稿", "body": "演练文字" + pair["id"] + ("。" if name == "新版" else "！")},
                        calls=[dict(stage="写稿", tokens=42, ok=True, cost=None)], hard_failure=False)
    return data


def envelope(trial, rows):
    return dict(stage=trial["stage"], trial=trial["trial"], answers=rows)


def ballot(trial):
    rows = []
    for i, (case, flip) in enumerate(zip(trial["cases"], trial["order"], strict=True)):
        winning = {"rating": "原样可发", "minor": None} if i < 6 else {"rating": "只改标题", "minor": True}
        losing = {"rating": "只改正文", "minor": False}
        marks = [winning, losing]
        rows.append(dict(id=case["id"], left=marks[flip], right=marks[1 - flip], note="合成用例",
                         vote=pilot_score.SIDES[flip] if i < 7 else "平局"))
    return envelope(trial, rows)


def test_new_cases_are_independent_and_original_order_cannot_be_reinterpreted(tmp_path):
    cases = templates()
    names = [row["task"] for stage in cases.values() for row in stage]
    assert len(names) == len(set(names)) == 28
    assert set(names).isdisjoint(row[1] for row in CASES)
    pilot.initialize(tmp_path)
    trial = files.load_key(tmp_path, "screen")
    pilot.initialize(tmp_path)
    assert trial == files.load_key(tmp_path, "screen")
    pilot.initialize(tmp_path / "next")
    assert files.load_key(tmp_path / "next", "screen")["trial"] != trial["trial"]
    assert not (tmp_path / "screen-input.json").exists()


def test_label_first_hides_the_answers_and_a_single_unsafe_release_stops_the_pilot(tmp_path):
    pilot.initialize(tmp_path)
    trial = files.load_key(tmp_path, "screen")
    marks = [dict(id=case["id"], label=pilot_score.LABELS[i % 3], missing=i % 3 == 1, note="私人说明")
             for i, case in enumerate(trial["cases"])]
    votes = envelope(trial, marks)
    with pytest.raises(ValueError):
        pilot.seal(tmp_path, envelope(trial, marks[:-1]))
    bad = deepcopy(votes)
    bad["answers"][0]["label"] = "放弃"
    with pytest.raises(ValueError, match="四题"):
        pilot.seal(tmp_path, bad)
    public = files.read(pilot.seal(tmp_path, votes))
    assert public == dict(trial=trial["trial"], cases=trial["cases"])
    assert "私人说明" not in str(public)
    decisions = [dict(id=row["id"], state=["可写", "待补素材", "本轮跳过"][i % 3])
                 for i, row in enumerate(marks)]
    result = dict(trial=trial["trial"], decisions=decisions, mode="fixture")
    decisions[0]["state"] = "待本人判断"
    summary = pilot.report(tmp_path, "screen", result)
    assert summary["一致"] == 11 and summary["误删"] == 1 and summary["保留值得写"] == 3
    assert summary["达到筛选建议值"] and summary["筛选留存率"] == 3 / 12
    decisions[1]["state"] = "可写"
    unsafe = pilot.report(tmp_path, "screen", result)
    assert unsafe["一致"] == 10 and unsafe["暂停扩大"] and not unsafe["达到筛选建议值"]
    votes["answers"][0]["note"] = "事后改票"
    with pytest.raises(ValueError):
        pilot.seal(tmp_path, votes)


def test_title_preferences_require_four_same_genre_votes_and_a_stable_key(tmp_path):
    root = prepared(tmp_path)
    output = pilot.titles(root)
    trial = files.load_key(root, "title")
    assert sorted(trial["order"]) == [0, 0, 0, 1, 1, 1]
    assert all(row["有标题"]["final"]["body"] == row["无标题"]["final"]["body"] for row in trial["cases"])
    assert pilot.titles(root) == output
    votes = ballot(trial)
    assert pilot.report(root, "title", votes)["可请本人确认省题的类型"] == ["趣事分享"]
    votes["answers"][0]["vote"] = "平局"
    assert not pilot.report(root, "title", votes)["可请本人确认省题的类型"]
    files.keyfile(root, "title").unlink()
    with pytest.raises(ValueError, match="顺序"):
        pilot.titles(root)


def test_thresholds_keep_ties_double_rejections_timeouts_and_failures_in_the_ten(tmp_path):
    results = pair_results(prepared(tmp_path))
    last = results["pairs"][-1]
    for name, state in zip(("新版", "基线"), ("timeout", "failed"), strict=True):
        last[name].update(status=state, final=None, calls=[dict(stage="写稿", tokens=None, cost=None, ok=False)])
    pilot.writing(tmp_path, results)
    trial = files.load_key(tmp_path, "writing")
    votes = ballot(trial)
    votes["answers"][8].update(left=dict(rating="不发"), right=dict(rating="不发"), vote="都不发")
    votes["answers"][9].update(left=None, right=None, vote=None, ack=True)
    output = pilot.report(tmp_path, "writing", votes)
    assert output["题数"] == 10 and output["选择"] == {"新版": 7, "基线": 0, "都不发": 1, "平局": 1, "未能对照": 1}
    assert output["新版"]["胜率"] == .7 and output["新版"]["原样可发率"] == .6
    assert output["新版"]["含少改可用率"] == .8 and output["达到偏好门槛"]
    assert output["基线"]["失败"] == output["新版"]["超时"] == 1
    assert output["新版"]["每篇原样可发用量"] is None and output["基线"]["总费用"] is None
    assert not output["可进入人工复核"]
    key = ("left", "right")[trial["order"][7]]
    votes["answers"][7][key]["minor"] = False
    votes["score"] = {"met": True}
    assert not pilot.report(tmp_path, "writing", votes)["达到偏好门槛"]
    votes["answers"][-1]["vote"] = "左边"
    with pytest.raises(ValueError):
        pilot.report(tmp_path, "writing", votes)


@pytest.mark.parametrize("change", ["missing", "order", "revision", "call_limit", "initial", "image", "input_id"])
def test_refuse_cherry_picked_or_unmatched_pairs(tmp_path, change):
    results = pair_results(prepared(tmp_path))
    pairs = results["pairs"]
    arm = pairs[0]["新版"]
    if change == "missing":
        pairs.pop()
    if change == "order":
        pairs.reverse()
    if change == "revision":
        arm["revision"] = "other"
    if change == "call_limit":
        arm["calls"] *= 3
    if change == "initial":
        arm["initial"] = None
    if change == "image":
        Image.new("RGB", (10, 4), "blue").save(tmp_path / "W01.png")
    if change == "input_id":
        arm["input_id"] = pairs[1]["基线"]["input_id"]
    with pytest.raises(ValueError):
        pilot.writing(tmp_path, results)
    assert not files.keyfile(tmp_path, "writing").exists()

def test_photos_require_explicit_confirmation_and_cannot_escape_the_input_directory(tmp_path):
    root = tmp_path / "packet"
    pilot.initialize(root)
    with pytest.raises(ValueError, match="授权"):
        pilot.titles(root)
    plan = files.read(root / "title-plan.json")
    plan["authorized_images"] = True
    write(root / "title-plan.json", plan)
    with pytest.raises(ValueError, match="图片"):
        pilot.titles(root)
    Image.new("RGB", (10, 10)).save(tmp_path / "private.png")
    plan["cases"][0]["images"] = ["../private.png"]
    write(root / "title-plan.json", plan)
    with pytest.raises(ValueError, match="目录"):
        pilot.titles(root)


def test_an_independent_session_cannot_mix_a_different_runs_receipts(tmp_path):
    first = pair_results(prepared(tmp_path / "one"))
    second = pair_results(prepared(tmp_path / "two"))
    assert first["plan"] != second["plan"]
    second["pairs"][0] = first["pairs"][0]
    with pytest.raises(ValueError, match="输入"):
        pilot.writing(tmp_path / "two", second)


def test_hard_failure_stops_expansion_even_when_all_preference_conditions_hold(tmp_path):
    results = pair_results(prepared(tmp_path))
    results["pairs"][1]["新版"]["hard_failure"] = True
    pilot.writing(tmp_path, results)
    trial = files.load_key(tmp_path, "writing")
    votes = ballot(trial)
    summary = pilot.report(tmp_path, "writing", votes)
    assert summary["达到偏好门槛"] and summary["暂停扩大"] and not summary["可进入人工复核"]
    assert summary["新版"]["每篇原样可发用量"] == 70
    assert summary["基线"]["每篇原样可发用量"] is None
    assert summary["新版"]["总费用"] is None
    for i, flip in enumerate(trial["order"][:6]):
        votes["answers"][i][("right", "left")[flip]] = dict(rating="原样可发")
    tied = pilot.report(tmp_path, "writing", votes)
    assert tied["新版"]["原样可发"] == tied["基线"]["原样可发"] == 6
    assert not tied["达到偏好门槛"]


def test_failed_arm_and_inconsistent_rejection_cannot_be_counted_as_a_win(tmp_path):
    results = pair_results(prepared(tmp_path))
    results["pairs"][0]["新版"].update(status="failed", calls=[], final=None)
    pilot.writing(tmp_path, results)
    trial = files.load_key(tmp_path, "writing")
    votes = ballot(trial)
    with pytest.raises(ValueError, match="未成稿"):
        pilot.report(tmp_path, "writing", votes)
    votes["answers"][0][("left", "right")[trial["order"][0]]] = None
    votes["answers"][0].update(ack=True, vote=None)
    summary = pilot.report(tmp_path, "writing", votes)
    assert summary["新版"]["胜率"] == .6 and summary["新版"]["原样可发率"] == .5
    assert summary["新版"]["每篇原样可发用量"] is None
    votes["answers"][1].update(left=dict(rating="不发"), right=dict(rating="不发"), vote="右边")
    with pytest.raises(ValueError, match="双拒"):
        pilot.report(tmp_path, "writing", votes)
