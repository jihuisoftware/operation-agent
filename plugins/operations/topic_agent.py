"""Independent, read-only topic planning over the current organized sources."""
from contextlib import closing

from . import model
from .model_errors import ModelOutputError
from .planning.session import PinnedSession, PinnedTools, PlanningSession, PlanningTools

GUIDANCE = (
    "查询资料只用原生工具调用，不把工具请求或标签写入正文。最终回答只输出选题 JSON 对象。"
    "结合目标、读者需求和临时任务选择切入点。按需用 ops_source_search 检索本轮资料，"
    "用 ops_source_read 核对原文中的事实和适用条件。recent_content 只列已发布标题，"
    "优先核对原文。仅在 recent_content 非空时可用 ops_published 查重一次，旧稿不得作为新证据。"
    "每个选题的 source_ids 必须明确列出支持它的本轮资料编号。"
    "证据不足时少出题或不出题，不反复查询，不代替用户选定题目。"
)


class FeedbackTools(PinnedTools):
    def __init__(self, store, policy, day, references):
        super().__init__(store, policy, day, "topics")
        self.references = references

    def validate_evidence(self, db):
        from .topic_feedback import check
        check(self.store, db, self.references)


def generate(store, policy, day, instruction, data, *, feedback=None):
    from .model_budget import remaining_calls
    from .planning.tool_response import parsed_calls

    if feedback:
        access = FeedbackTools(store, policy, day, feedback)
        access.check_current()
        session = PinnedSession(access)
    else:
        access = PlanningTools(store, policy, day, "topics")
        session = PlanningSession(access)
    with closing(session):
        try:
            return model.generate(store, policy, day, instruction, data, completion=session)
        except ModelOutputError as exc:
            text = exc.diagnostics.get("raw_response") or ""
            if (session.history and not exc.diagnostics.get("response_truncated") and parsed_calls(text, access)
                    and remaining_calls(store, policy, day, role="topics") > 0):
                # Continue the same conversation once, with the original evidence and no tool access.
                session.iterations = 1
                return model.generate(store, policy, day, instruction, {
                    "final_instruction": "工具调用已结束。只依据已提供的资料和已取得的结果，按原要求直接返回选题 JSON，禁止再请求工具。"
                }, completion=session, evidence_only=True)
            if text.lstrip().startswith("<｜｜DSML｜｜"):
                raise ModelOutputError("模型返回了工具请求，未给出最终选题。请重新生成选题。",
                                       diagnostics=exc.diagnostics) from exc
            raise
