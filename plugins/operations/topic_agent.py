"""Independent, read-only topic planning over the current organized sources."""
from contextlib import closing

from . import model
from .agent_evidence import source_in
from .model_errors import ModelOutputError
from .outcomes import StageSkipped
from .planning.session import PlanningSession, PlanningTools

GUIDANCE = (
    "查询资料只用原生工具调用，不把工具请求或标签写入正文。最终回答只输出选题 JSON 对象。"
    "结合目标、读者需求和临时任务选择切入点。按需用 ops_source_search 检索本轮资料，"
    "用 ops_source_read 核对原文中的事实和适用条件。recent_content 只列已发布标题，"
    "可用 ops_published 查找旧稿片段避免重复，旧稿不得作为新证据。"
    "每个选题的 source_ids 必须明确列出支持它的本轮资料编号。"
    "证据不足时少出题或不出题，不反复查询，不代替用户选定题目。"
)


def public_evidence(store, policy, evidence):
    visible = []
    with store.connection() as db:
        db.execute("BEGIN")
        for row in evidence:
            try:
                source_in(db, policy, row, debug_id=getattr(store, "debug_id", None))
            except ValueError:
                continue
            visible.append(row)
    if not visible:
        raise StageSkipped("本轮没有可用的公开整理资料，请核对资料状态后重新选题")
    return visible


def generate(store, policy, day, instruction, data):
    access = PlanningTools(store, policy, day, "topics")
    with closing(PlanningSession(access)) as session:
        try:
            return model.generate(store, policy, day, instruction, data, completion=session)
        except ModelOutputError as exc:
            text = exc.diagnostics.get("raw_response") or ""
            if text.lstrip().startswith("<｜｜DSML｜｜"):
                raise ModelOutputError("模型返回了工具请求，未给出最终选题。请重新生成选题。",
                                       diagnostics=exc.diagnostics) from exc
            raise
