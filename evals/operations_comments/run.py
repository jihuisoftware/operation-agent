"""Generate and judge proactive comments without performing any interaction."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from evals.operations_comments.metrics import extract_proposal, question_statistics, validate_judgment

CASE_FILES = {"original": "cases.json", "extra": "extra_cases.json"}

JUDGE_INSTRUCTION = """请评估这条主动评论的质量，不要替它改写。只根据候选笔记内容评分；模型生成的评论不能作为事实依据。
各项 1-5 分：relevance（是否回应笔记重点）、specificity（是否具体）、naturalness（是否自然）、evidence（是否有笔记或已给上下文支持）、non_promotional（是否避免推销和空泛套话）。
疑问句比例只用于统计，不得仅因评论是疑问句而扣分。问题要有必要且与笔记相关。
返回 JSON 对象：{"scores":{"relevance":1,"specificity":1,"naturalness":1,"evidence":1,"non_promotional":1},"reason":"简短依据","red_flags":[]}。分数必须是整数。"""


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="结果目录")
    parser.add_argument("--suite", choices=["all", *CASE_FILES], default="all",
                        help="默认运行全部样本，original 仅原题，extra 仅新增题")
    parser.add_argument("--topic", default="生活方式与实用经验")
    parser.add_argument("--audience", default="对生活实用经验感兴趣的读者")
    parser.add_argument("--goal", default="围绕笔记内容真诚交流，提供有针对性的观察，不夸大、不推销")
    parser.add_argument("--style", default="自然、具体、友善")
    parser.add_argument("--brand", default="")
    return parser.parse_args()


def _load_cases(suite):
    files = CASE_FILES.values() if suite == "all" else [CASE_FILES[suite]]
    cases = []
    seen = set()
    for filename in files:
        rows = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{filename} 需要非空的笔记列表")
        for row in rows:
            if not isinstance(row, dict) or not all(
                isinstance(row.get(key), str) and row[key].strip() for key in ("id", "title", "text")
            ):
                raise ValueError(f"{filename} 的笔记需要有效的 id、title 和 text")
            if row["id"] in seen:
                raise ValueError(f"评测笔记 ID 重复：{row['id']}")
            seen.add(row["id"])
            cases.append(row)
    return cases


def _configured_policy(store, args):
    from plugins.operations.modules import ACTION_MODULE
    from plugins.operations.policy import DEFAULT

    policy = deepcopy(DEFAULT)
    policy.update(
        enabled=True,
        topic=args.topic,
        audience=args.audience,
        goal=args.goal,
        style=args.style,
        brand=args.brand,
    )
    policy["modules"][ACTION_MODULE["comment"]] = True
    policy["allowed"]["comment"] = True
    store.configure(policy, 0)
    return store.policy()[1]


def _judge(store, policy, day, candidate, text):
    from plugins.operations.model import generate
    from plugins.operations.model_errors import ModelOutputError

    context = {
        "kind": "comment_quality_judge",
        "policy": policy,
        "candidate": candidate,
        "comment": text,
    }
    result = generate(
        store,
        policy,
        day,
        JUDGE_INSTRUCTION,
        context,
        manual=True,
        output_limit=1200,
    )
    try:
        return validate_judgment(result)
    except ValueError as exc:
        raise ModelOutputError(f"模型评审结构无效：{exc}") from exc


def _evaluate_case(store, policy, day, candidate):
    from agent.auxiliary_unavailable import AuxiliaryClientUnavailable
    from hermes_cli.auth import AuthError
    from plugins.operations.comment_generation import generate_proposals
    from plugins.operations.model_errors import ModelOutputError, ModelServiceUnavailable

    record = {
        "case": candidate,
        "comment": None,
        "generation_error": None,
        "question_mark": False,
        "judge": None,
        "judge_error": None,
        "human_review": {"scores": None, "notes": ""},
    }
    error_field = "generation_error"
    try:
        result = generate_proposals(store, policy, day, "comment", [candidate])
        text, record["generation_error"] = extract_proposal(result, candidate["id"], policy["knowledge"])
        record["comment"] = text
        if text is None:
            return record, None
        record["question_mark"] = any(mark in text for mark in ("?", "？"))
        error_field = "judge_error"
        record["judge"] = _judge(store, policy, day, candidate, text)
    except ModelOutputError as exc:
        record[error_field] = str(exc)
    except (AuthError, AuxiliaryClientUnavailable, ModelServiceUnavailable, ValueError) as exc:
        record[error_field] = str(exc)
        return record, str(exc)
    return record, None


def run():
    args = _arguments()
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    jsonl_path = out / "comments.jsonl"
    summary_path = out / "summary.json"
    if jsonl_path.exists() or summary_path.exists():
        raise FileExistsError(f"结果文件已存在，拒绝覆盖：{out}")

    cases = _load_cases(args.suite)
    from hermes_cli.env_loader import load_hermes_dotenv

    load_hermes_dotenv()
    from plugins.operations.policy import local_day
    from plugins.operations.store import Store
    records = []
    fatal_error = None
    with TemporaryDirectory(prefix="operations-comment-eval-") as temp:
        store = Store(path=Path(temp) / "eval.sqlite", usage_db_path=Path(temp) / "state.db")
        policy = _configured_policy(store, args)
        day = local_day(policy)
        with jsonl_path.open("x", encoding="utf-8") as output:
            for candidate in cases:
                record, fatal_error = _evaluate_case(store, policy, day, candidate)
                records.append(record)
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
                if fatal_error is not None:
                    break

    summary = {
        "suite": args.suite,
        "requested_cases": len(cases),
        "completed_cases": len(records),
        "generated_comments": sum(record["comment"] is not None for record in records),
        "judged_comments": sum(record["judge"] is not None for record in records),
        "generation_errors": sum(record["generation_error"] is not None for record in records),
        "judge_errors": sum(record["judge_error"] is not None for record in records),
        "skipped_cases": sum(record["comment"] is None and record["generation_error"] is None for record in records),
        "question_statistics": question_statistics([record["comment"] for record in records]),
        "mean_scores": _mean_scores(records),
        "fatal_error": fatal_error,
    }
    with summary_path.open("x", encoding="utf-8") as output:
        output.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(f"评论与汇总已写入：{jsonl_path} 和 {summary_path}")
    if fatal_error is not None:
        print(f"评测提前停止：{fatal_error}", file=sys.stderr)
        return 1
    if not summary["judged_comments"] and (summary["generation_errors"] or summary["judge_errors"]):
        print("评测出现生成或评审错误，本次没有可用评分。", file=sys.stderr)
        return 1
    return 0


def _mean_scores(records):
    judged = [record["judge"]["scores"] for record in records if record["judge"]]
    if not judged:
        return {}
    keys = judged[0]
    return {key: round(sum(scores[key] for scores in judged) / len(judged), 2) for key in keys}


if __name__ == "__main__":
    raise SystemExit(run())
