"""One read-only agent session per morning study or intraday revision."""

from contextlib import closing

from .. import model
from . import limits
from .readings import check_inputs
from .session import PinnedSession, PinnedTools

GUIDANCE = (
    "先判断维持原计划的利弊，再针对会改变决定的疑点按需核对。"
    "可用 ops_source_search 检索本轮公开资料，ops_source_read 核对原文，"
    "ops_metric_compare 比较同口径作品，ops_plan_feedback 查看同类任务近七天的人工反馈。"
    "反馈统计只用于判断风险，不作为引用或授权。没有可比作品时不推断趋势。"
    "工具报错或证据不足时保留原安排或提出核对问题，不重复查询。"
)


class DecisionTools(PinnedTools):
    def __init__(self, store, policy, day, expected, metrics, sources, guidance):
        super().__init__(store, policy, day, "decision")
        self.expected = expected
        self.metrics = metrics
        self.sources = sources
        self.guidance = guidance

    def begin(self, message, agent):
        super().begin(message, agent)
        for row in self.data["sources"]:
            row.update(self.sources.references[row["id"]])

    def validate_evidence(self, db):
        limits.read(self.store, db).check(self.expected)
        check_inputs(db, self.day, self.metrics, self.sources, self.guidance)


def decide(store, policy, day, instruction, data, *, expected, metrics, sources, prior, due):
    from ..operator_research import memory_input

    instruction += GUIDANCE
    # Use the same enriched message for the version check and the model.
    prepared = memory_input(store, day, instruction, data)
    used = prior.include(prepared, due)
    tools = DecisionTools(store, policy, day, expected, metrics, sources, used)
    store.progress("正在核对运营证据和待办安排", {"tasks": len(data["tasks"]), "sources": len(data["sources"])})
    tools.check_current()
    with closing(PinnedSession(tools)) as session:
        return model.generate(store, policy, day, instruction, prepared, completion=session), used
