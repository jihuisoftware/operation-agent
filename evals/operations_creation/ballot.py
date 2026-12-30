"""Render a local, self-contained blind ballot from a completed comparison."""
import argparse
import hashlib
import json
from pathlib import Path
from random import SystemRandom
import sqlite3

from .cases import CASES


def receipts(folder, total):
    path = folder / "receipts.db"
    if not path.exists() or not total:
        return None
    from contextlib import closing
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        calls = db.execute("SELECT id,tokens,result IS NOT NULL FROM calls").fetchall()
    tokens = {"old": 0, "new": 0}
    for name, used, confirmed in calls:
        _, arm, _ = name.split("-")
        if arm not in tokens or not confirmed or used <= 0:
            raise ValueError("存在未核实的用量，不能计算每篇成本")
        tokens[arm] += used
    if sum(tokens.values()) != total:
        raise ValueError("回执与试验总量不一致，请核对评测目录")
    return tokens


def _trial(folder, *, allow_shuffle):
    raw = (folder / "results.json").read_bytes()
    results = json.loads(raw)
    pairs = results["pairs"]
    if len(pairs) != 10:
        raise ValueError("需要完整的十组样本，未成稿也保留在分母内")
    fingerprint = hashlib.sha256(raw).hexdigest()[:16]
    order_path = folder / f"order-{fingerprint}.json"
    if not order_path.exists():
        if not allow_shuffle:
            raise ValueError("缺少原始盲评顺序，不能重新随机后比对")
        order = [0, 1] * 5
        SystemRandom().shuffle(order)
        order_path.write_text(json.dumps(order), encoding="utf-8")
    order = json.loads(order_path.read_text(encoding="utf-8"))
    if not isinstance(order, list) or any(type(n) is not int for n in order) or sorted(order) != [0] * 5 + [1] * 5:
        raise ValueError("盲评顺序异常")
    return results, fingerprint, order


def _decode(pair, vote, flip):
    sides = ("左边", "右边")
    if not isinstance(vote, dict) or vote.get("task") != pair["task"] or vote.get("newSide") != sides[flip]:
        raise ValueError("题目或版本位置与该次盲评不符")
    ratings = vote.get("left"), vote.get("right")
    if any(mark not in ("原样可发", "需修改", "不发") for mark in ratings):
        raise ValueError("每篇稿件都需要可用程度")
    winner = vote.get("vote")
    if winner not in (*sides, "平局", "都不发") or not isinstance(vote.get("note", ""), str):
        raise ValueError("投票或备注格式无效")
    if winner in sides:
        winner = "新版" if winner == sides[flip] else "旧版"
    return {"题目": pair["task"], "选择": winner, "新版": ratings[flip], "旧版": ratings[1-flip],
            "备注": vote.get("note", "")}


def score(folder, export):
    results, fingerprint, order = _trial(folder, allow_shuffle=False)
    ballot = json.loads(export.read_text(encoding="utf-8-sig"))
    if not isinstance(ballot, dict) or ballot.get("trial") != fingerprint:
        raise ValueError("盲评批次与原始稿件不匹配")
    votes = ballot.get("results")
    if not isinstance(votes, list) or len(votes) != len(order):
        raise ValueError("盲评缺题或多题，请使用完整导出")
    pairs = results["pairs"]
    rows = [_decode(pair, vote, flip) for pair, vote, flip in zip(pairs, votes, order, strict=True)]
    counts = {key: sum(row["选择"] == key for row in rows) for key in ("新版", "旧版", "平局", "都不发")}
    ready = {label: sum(row[label] == "原样可发" for row in rows) for label in ("新版", "旧版")}
    met = counts["新版"] >= 7 and ready["新版"] >= 6 and ready["新版"] > ready["旧版"]
    expected = dict(wins=counts["新版"], losses=counts["旧版"], ready=ready["新版"], previous=ready["旧版"], met=met)
    reported = ballot.get("score")
    if not isinstance(reported, dict) or any(reported.get(key) != value for key, value in expected.items()):
        raise ValueError("导出汇总与逐题计算结果不符")
    costs = receipts(folder, results["tokens"])
    review_gap, per_ready = {}, {}
    for arm, label in (("new", "新版"), ("old", "旧版")):
        review_gap[label] = [row["题目"] for row, pair in zip(rows, pairs, strict=True)
                             if row[label] != "原样可发" and pair[arm]["passed"]]
        per_ready[label] = costs[arm] / ready[label] if costs and ready[label] else None
    return {"投票": counts, "原样可发": ready, "达到偏好门槛": met, "每篇原样可发所用Token": per_ready,
            "模型通过但本人未选原样可发": review_gap, "逐题": rows}


def render(folder):
    results, fingerprint, order = _trial(folder, allow_shuffle=True)
    pairs = results["pairs"]
    items = []
    for pair, flip, case in zip(pairs, order, CASES, strict=True):
        sides = [pair["new"], pair["old"]]
        if flip:
            sides.reverse()
        basis = None
        if (pair["task"], pair["purpose"], pair["material"]) == case[1:4]:
            basis = dict(source=case[4], avoid=case[5])
        items.append(dict(task=pair["task"], purpose=pair["purpose"], material=pair["material"], sides=sides, basis=basis))
    data = dict(key=fingerprint, order=order, items=items, model=results["model"], tokens=results["tokens"],
                usage=receipts(folder, results["tokens"]))
    template = Path(__file__).with_name("ballot.html").read_text(encoding="utf-8")
    html = template.replace("__PAYLOAD__", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c"))
    output = folder / "盲评.html"
    output.write_text(html, encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--votes", type=Path, help="只读核对已导出的逐题盲评结果")
    args = parser.parse_args()
    if args.votes:
        print(json.dumps(score(args.folder, args.votes), ensure_ascii=False, indent=2))
    else:
        print(render(args.folder))
