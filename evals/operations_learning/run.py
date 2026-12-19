"""Paired public-research replay. Simulated providers unless --live-model is explicit."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch


def response(payload):
    from openai.types.chat import ChatCompletion

    message = {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)}
    if "search" in payload:
        message = {"role": "assistant", "content": None, "tool_calls": [{
            "id": f"search_{payload['search']}", "type": "function",
            "function": {"name": "ops_learn_search", "arguments": json.dumps(payload)},
        }]}
    return ChatCompletion(
        id="fixture",
        model="fixture",
        created=0,
        object="chat.completion",
        choices=[
            {
                "index": 0,
                "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                "message": message,
            }
        ],
        usage={"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
    )


class Replay:
    def __init__(self, case):
        self.case = case
        self.queries = []
        self.seen = {}
        self.pages = {p["id"]: p for p in case["pages"]}

    def search(self, query, **kwargs):
        self.queries.append(query)
        page = next((p for p in self.pages.values() if p["match"] in query), None)
        rows = (
            [{"url": "https://example.org/" + page["id"], "title": "运营研究样本"}]
            if page
            else []
        )
        return json.dumps({"data": {"web": rows}})

    async def extract(self, urls, **kwargs):
        page = self.pages[urls[0].rsplit("/", 1)[1]]
        return json.dumps({"results": [{"content": page["text"]}]})

    def scripted(self, messages, **kwargs):
        data = json.loads(messages[-1]["content"])
        for source in data["sources"]:
            self.seen[source["id"]] = source["text"]
        options = data.get("options", [])
        if self.case.get("no_search"):
            return response({"findings": [], "missing": "本人记录"})
        if options and (
            not self.seen or (self.case["id"] == "cross_check" and len(self.seen) < 2)
        ):
            target = (
                "用户反馈"
                if not self.queries
                else ("调查" if self.seen else "用户访谈")
            )
            option = next((o for o in options if target in o["query"]), options[0])
            return response({"search": option["id"], "reads": 1})
        rows = [
            {"statement": "样本观察：" + text[:30], "source_ids": [key]}
            for key, text in self.seen.items()
        ]
        return response({"findings": rows})

    def transport(self, request):
        names = {tool["function"]["name"] for tool in request.get("tools", [])}
        if names != {"ops_learn_search", "ops_source_search", "ops_source_read"}:
            raise AssertionError("研究会话出现通用工具")
        return self.scripted(request["messages"])

    def install(self, stack, live):
        stack.enter_context(patch("tools.web_tools.web_search_tool", self.search))
        stack.enter_context(patch("tools.web_tools.web_extract_tool", self.extract))
        if live:
            return
        stack.enter_context(patch("agent.auxiliary_client.call_llm", self.scripted))
        stack.enter_context(
            patch(
                "hermes_cli.config.load_config_readonly",
                return_value={"model": {"default": "fixture"}},
            )
        )
        stack.enter_context(
            patch(
                "hermes_cli.runtime_provider.resolve_runtime_provider",
                return_value={
                    "provider": "custom",
                    "api_mode": "chat_completions",
                    "api_key": "fixture",
                    "base_url": "http://127.0.0.1:1/v1",
                },
            )
        )
        from plugins.operations.writing_agent import _create

        def create(*args):
            agent = _create(*args)
            agent._disable_streaming = True
            agent._interruptible_api_call = self.transport
            return agent

        stack.enter_context(patch("plugins.operations.writing_agent._create", create))


def run_case(root, case, arm, live):
    from plugins.operations.operator_learning import learn, queue, choose
    from plugins.operations.workspaces import Workspaces
    from plugins.operations.policy import local_day
    from plugins.operations.operator_memory import records
    from plugins.operations.model_budget_ledger import known_tokens

    replay = Replay(case)
    store = Workspaces(root).store()
    store.usage_db_path = root / "usage.db"
    version, policy = store.policy()
    policy.update(enabled=True, topic="独立游戏", goal="依据公开资料提供购买建议")
    policy["modules"].update(research=True, industry=True)
    policy["limits"]["source"] = 3
    store.configure(policy, version)
    policy = store.policy()[1]
    day = local_day(policy)
    store.run_options = {"model_calls": 1 if arm == "single" else 3}
    if local := case.get("local"):
        store.put(
            "source",
            {
                "day": day,
                "text": local["text"],
                "title": "本地样本",
                "scope_topic": policy["topic"],
                "url": "https://example.org/" + local["id"],
            },
            local["id"],
        )
    queue(
        store,
        day,
        [
            {
                "category": "受众需求",
                "question": case["question"],
                "source_id": "fixture",
            }
        ],
        {"fixture"},
    )
    store.learning_gap = choose(store, policy, day)
    with ExitStack() as stack:
        replay.install(stack, live)
        start = perf_counter()
        detail = learn(store, policy, day)
        elapsed = perf_counter() - start
    result = store.objects("learning_result")[0]
    with store.workspace.connection() as db:
        findings = records(db, store.scope["business_id"], "experience")
    cited = {r["url"].rsplit("/", 1)[1] for f in findings for r in f["evidence"]}
    with store.connection() as db:
        usage = [
            known_tokens(json.loads(r[0])["tokens"])
            for r in db.execute("SELECT data FROM events WHERE kind='usage'")
        ]
    passed = cited == set(case["expected"]) and (
        not case.get("no_search") or not replay.queries
    )
    return {
        "case": case["id"],
        "arm": arm,
        "live_model": live,
        "source_check": passed,
        "citations": sorted(cited),
        "findings": [f["statement"] for f in findings],
        "detail": detail,
        "queries": replay.queries,
        "attempts": result["attempted"],
        "calls": result.get("rounds") or len(usage),
        "tokens": sum(usage) if live and None not in usage else None,
        "seconds": round(elapsed, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--live-model", action="store_true")
    args = parser.parse_args()
    cases = json.loads(
        Path(__file__).with_name("cases.json").read_text(encoding="utf-8")
    )
    with TemporaryDirectory() as tmp, args.out.open("x", encoding="utf-8") as out:
        if not args.live_model:
            os.environ["HERMES_HOME"] = str(Path(tmp) / "offline")
        else:
            from hermes_cli.env_loader import load_hermes_dotenv

            load_hermes_dotenv()
        for case in cases:
            for arm in ("single", "agent"):
                row = run_case(Path(tmp) / case["id"] / arm, case, arm, args.live_model)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                print(
                    case["id"], arm, row["source_check"], row["calls"], row["attempts"]
                )


if __name__ == "__main__":
    main()
