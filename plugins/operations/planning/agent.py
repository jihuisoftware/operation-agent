"""One read-only agent session per morning study or intraday revision."""

from contextlib import closing

from .. import model
from ..model_errors import ModelServiceUnavailable
from ..outcomes import DecisionChanged, StageSkipped
from . import limits
from .readings import check_inputs
from .session import PlanningSession, PlanningTools

GUIDANCE = (
    "先判断维持原计划的利弊，再针对会改变决定的疑点按需核对。"
    "可用 ops_source_search 检索本轮公开资料，ops_source_read 核对原文，"
    "ops_metric_compare 比较同口径作品，ops_plan_feedback 查看同类任务近七天的人工反馈。"
    "反馈统计只用于判断风险，不作为引用或授权。没有可比作品时不推断趋势。"
    "工具报错或证据不足时保留原安排或提出核对问题，不重复查询。"
)


class DecisionTools(PlanningTools):
    def __init__(self, store, policy, day, expected, metrics, sources, guidance):
        super().__init__(store, policy, day, "decision")
        self.expected = expected
        self.metrics = metrics
        self.sources = sources
        self.guidance = guidance
        self.sent = 0
        self.stopped = None

    def begin(self, message, agent):
        super().begin(message, agent)
        for row in self.data["sources"]:
            row.update(self.sources.references[row["id"]])
        send = agent._interruptible_api_call

        def send_request(request):
            try:
                self.check_current()
            except DecisionChanged as exc:
                agent.interrupt(hard_cancel=True)
                # The runtime handles InterruptedError without entering provider retry.
                raise InterruptedError(str(exc)) from exc
            self.sent += 1
            return send(request)

        agent._interruptible_api_call = send_request

    def check_current(self):
        if self.stopped:
            raise DecisionChanged(self.stopped)
        try:
            with self.store.connection() as db:
                db.execute("BEGIN")
                limits.read(self.store, db).check(self.expected)
                check_inputs(db, self.day, self.metrics, self.sources, self.guidance)
        except StageSkipped as exc:
            self.stopped = str(exc)
            raise DecisionChanged(self.stopped) from exc

    def _check_access(self):
        super()._check_access()
        try:
            self.check_current()
        except DecisionChanged as exc:
            # AgentTools converts rejected reads into a non-disclosing tool result.
            raise ValueError(self.stopped) from exc


class DecisionSession(PlanningSession):
    def _request_count(self, result):
        # A blocked follow-up still counts as an iteration in the shared runtime.
        return self.access.sent

    def _run(self, messages, max_tokens, timeout):
        try:
            result = super()._run(messages, max_tokens, timeout)
        except ModelServiceUnavailable as exc:
            if self.access.stopped:
                raise DecisionChanged(self.access.stopped) from exc
            raise
        # A final answer can arrive after withdrawal without another tool turn.
        self.access.check_current()
        return result


def decide(store, policy, day, instruction, data, *, expected, metrics, sources, prior, due):
    from ..operator_research import memory_input

    instruction += GUIDANCE
    # Use the same enriched message for the version check and the model.
    prepared = memory_input(store, day, instruction, data)
    used = prior.include(prepared, due)
    tools = DecisionTools(store, policy, day, expected, metrics, sources, used)
    store.progress("正在核对运营证据和待办安排", {"tasks": len(data["tasks"]), "sources": len(data["sources"])})
    tools.check_current()
    with closing(DecisionSession(tools)) as session:
        return model.generate(store, policy, day, instruction, prepared, completion=session), used
