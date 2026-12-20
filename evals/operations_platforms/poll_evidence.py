"""Validate paired T17 HTTP reports before comparing timings from different builds."""
import argparse
import json
import math
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cases():
    for topics in (1, 4, 8):
        for clients in (1, 2, 3):
            yield topics, clients, "连续空闲", 112
            yield topics, clients, "持续积压", 112
    yield 8, 3, "长测前空闲", 112
    yield 8, 3, "长负载", 1120
    yield 8, 3, "两秒空闲", 112
    yield 8, 3, "两秒复测", 112


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def latency(row, field):
    values = [row[field][name] for name in ("p50", "p95", "max")]
    require(all(map(number, values)) and values == sorted(values), f"{field} 分位数无效")


def service(row, topics, rounds):
    low = rounds // (topics * 2)
    served = [rounds - (topics - 1) * low] + [low] * (topics - 1)
    require(row["serviced"] == served and row["cold_unserved"] == 0, "各主题领取数量与入队计划不符")
    require(row["acknowledged"] == rounds, "回执不完整")
    require(number(row["opens_per_ack"]) and row["opens_per_ack"] > 0, "缺少回执数据库开销")
    longest = row["cold_max_turns"]
    require(longest is None if topics == 1 else type(longest) is int and 1 <= longest <= topics, "低频主题轮转异常")
    for field in ("queue_ms", "ack_ms", "ack_begin_immediate_ms"):
        latency(row, field)


def check_groups(row):
    groups = row["open_groups"]
    require(len({group["opens"] for group in groups}) == len(groups), "同一连接次数出现多个分组")
    for group in groups:
        for key in ("opens", "requests"):
            require(type(group[key]) is int and group[key] > 0, "分组计数异常")
        for key in ("poll_p50_ms", "poll_max_ms", "transaction_p50_ms"):
            require(number(group[key]), "分组耗时异常")
        require(group["poll_p50_ms"] <= group["poll_max_ms"], "分组中位数异常")
    require(sum(group["requests"] for group in groups) == row["polls"], "分组丢失轮询请求")
    require(sum(group["opens"] * group["requests"] for group in groups) == row["opens"], "分组连接总数不符")
    require(max(group["poll_max_ms"] for group in groups) == row["poll_ms"]["max"], "分组最大耗时不符")


def check(row, case):
    topics, clients, phase, rounds = case
    require(row["transport"] == "loopback_http" and row["authenticated"] is True, "缺少经过鉴权的本机 HTTP 演练")
    require((row["topics"], row["clients"], row["rounds"]) == (topics, clients, rounds), "场景顺序或规模不符")
    require(row.get("interval", 0) == (2 if phase in ("两秒空闲", "两秒复测") else 0), "轮询间隔不符")
    if "open_groups" in row or phase == "两秒复测":
        check_groups(row)
    require(row["polls"] == clients * rounds and row["tcp_connections"] >= clients, "轮询或连接次数不符")
    require(type(row["opens"]) is int and row["opens"] > 0 and
            round(row["opens"] / row["polls"], 2) == row["opens_per_poll"], "数据库连接次数不符")
    for field in ("rss_start_mib", "rss_peak_mib", "cpu_ms", "wall_ms"):
        require(number(row[field]) and row[field] > 0, f"{field} 无效")
    require(row["rss_peak_mib"] >= row["rss_start_mib"], "内存峰值无效")
    for field in ("poll_ms", "begin_immediate_ms"):
        latency(row, field)
    if phase in ("持续积压", "长负载"):
        service(row, topics, rounds)
    else:
        require(not {"serviced", "acknowledged", "queue_ms", "ack_ms"}.intersection(row), "空闲场景含有任务")


def read(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    expected = list(cases())
    require(len(lines) == len(expected), f"{path.name} 场景不完整或存在额外记录")
    rows = []
    for line, case in zip(lines, expected, strict=True):
        try:
            row = json.loads(line)
            require(re.fullmatch("[0-9a-f]{40}", row["build"]), "缺少完整构建提交")
            require(not rows or rows[0]["build"] == row["build"], "同一份结果包含不同构建")
            check(row, case)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{path.name} 第 {len(rows) + 1} 条记录无效，{exc}") from exc
        rows.append(row)
    return rows


def comparison(before, after):
    first, second = read(before), read(after)
    require(first[0]["build"] != second[0]["build"], "请选择两个不同构建")
    yield f'{first[0]["build"][:10]} → {second[0]["build"][:10]}'
    yield "每格按前后版本列出数据，耗时单位为毫秒。"
    yield ""
    yield "| 主题 × 客户端 | 场景 | 轮询连接数 | 回执连接数 | 轮询 P95 | 排队 P95 | 回执 P95 | 事务开始 P95 | CPU | 内存峰值 MiB |"
    yield "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for case, a, b in zip(cases(), first, second, strict=True):
        cells = [f"{case[0]} × {case[1]}", case[2]]
        for key in ("opens_per_poll", "opens_per_ack", "poll_ms", "queue_ms", "ack_ms",
                    "begin_immediate_ms", "cpu_ms", "rss_peak_mib"):
            if key not in a:
                cells.append("—")
                continue
            values = (row[key]["p95"] if isinstance(row[key], dict) else row[key] for row in (a, b))
            cells.append(" → ".join(f"{value:.2f}" for value in values))
        yield "| " + " | ".join(cells) + " |"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        print("\n".join(comparison(args.before, args.after)))
    except ValueError as error:
        parser.error(str(error))
