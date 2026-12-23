"""One read-only agent session per morning study or intraday revision."""

from contextlib import closing

import httpx
from openai import APIError

from .. import model
from ..agent_tools import AgentTools
from ..model_errors import ModelServiceUnavailable
from ..writing_agent import TextSession
from . import limits
from .readings import readings

GUIDANCE = (
    "先判断维持原计划的利弊，再针对会改变决定的疑点按需核对。"
    "可用 ops_source_search 检索本轮公开资料，ops_source_read 核对原文，"
    "ops_metric_compare 比较同口径作品，ops_plan_feedback 查看同类任务近七天的人工反馈。"
    "反馈统计只用于判断风险，不作为引用或授权。没有可比作品时不推断趋势。"
    "工具报错或证据不足时保留原安排或提出核对问题，不重复查询。"
)


class DecisionTools(AgentTools):
    def __init__(self, store, policy, day, expected, metrics, sources):
        super().__init__(store, policy, day, "decision")
        self.expected = expected
        self.metrics = metrics
        self.sources = sources
        self.provider_error = None

    def begin(self, message, agent):
        super().begin(message, agent)
        for row in self.data["sources"]:
            row.update(self.sources.references[row["id"]])
        agent._disable_streaming = True
        send = agent._interruptible_api_call

        def send_request(request):
            self.provider_error = None
            if request.get("tools") and (not self.remaining or agent._api_call_count >= agent.max_iterations):
                choice = {"type": "none"} if agent.api_mode == "anthropic_messages" else "none"
                request = {**request, "tool_choice": choice}
            try:
                return send(request)
            except (APIError, httpx.TransportError, TimeoutError, ConnectionError) as exc:
                self.provider_error = exc
                raise

        agent._interruptible_api_call = send_request

    def _check_access(self):
        super()._check_access()
        with self.store.connection() as db:
            db.execute("BEGIN")
            if limits.read(self.store, db) != self.expected or readings(db, self.day) != self.metrics:
                raise ValueError("运营范围或指标已变化")


class DecisionSession(TextSession):
    def _run(self, messages, max_tokens, timeout):
        try:
            return super()._run(messages, max_tokens, timeout)
        except ModelServiceUnavailable as exc:
            # Hermes flattens provider errors into text. The scheduler needs the
            # final transport exception to distinguish sleep, timeout and HTTP 429.
            if self.access.provider_error is not None:
                raise self.access.provider_error from exc
            raise


def decide(store, policy, day, instruction, data, *, expected, metrics, sources):
    tools = DecisionTools(store, policy, day, expected, metrics, sources)
    store.progress("正在核对运营证据和待办安排", {"tasks": len(data["tasks"]), "sources": len(data["sources"])})
    with closing(DecisionSession(tools)) as session:
        return model.generate(store, policy, day, instruction + GUIDANCE, data, completion=session)
