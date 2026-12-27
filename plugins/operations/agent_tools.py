"""Execution-local tools for one operations session. Never inherit the general operations toolset."""

from contextlib import ExitStack
from copy import deepcopy
from functools import partial
import json
from threading import Lock
from uuid import uuid4

from . import agent_evidence as evidence
from . import session_authority
from .planning import evidence as planning_evidence

TEXT = {"type": "string", "minLength": 1, "maxLength": 160}
SEARCH = {"query": TEXT}
LOOKUP = {"id": TEXT}
TOOLS = {
    "ops_plan_feedback": (
        "用 tasks 中的任务 id 查看本主题同类任务近七日的人工确认、修改、接手和撤销统计。",
        LOOKUP, planning_evidence.feedback,
    ),
    "ops_metric_compare": (
        "用 metrics 中的指标 id 查找本轮不同作品的同口径读数。排除缺失、冲突和重复样本。",
        LOOKUP, planning_evidence.compare,
    ),
    "ops_collect_search": (
        "选择一个公开检索方向编号，返回本轮可评估的来源摘要。最多两轮，不能传入网址。",
        {"index": {"type": "integer"}, "english": TEXT}, evidence.collect_search,
    ),
    "ops_source_search": ("按关键词在当前任务允许的资料中查找片段。", SEARCH, evidence.search),
    "ops_source_read": (
        "按已提供的来源 ID 核对正文，可用 query 定位原文。",
        {**LOOKUP, **SEARCH},
        evidence.read,
    ),
    "ops_published": ("按关键词查找已发布文章，供去重，不能作为新证据。", SEARCH, evidence.published),
    "ops_note_detail": ("按本轮候选 ID 核对笔记详情。", LOOKUP, evidence.note),
    "ops_comment_history": ("按候选 ID 查询本账号已确认的主动评论，避免重复。", LOOKUP, evidence.comments),
    "ops_industry_history": (
        "按关键词查找同权限、证据仍有效的历史分析，仅供对照。",
        SEARCH,
        evidence.history,
    ),
    "ops_verify_public": (
        "按从 1 开始的公开关键词编号核对外部资料，仅供参考，不新增可引用 ID。",
        {"index": {"type": "integer", "minimum": 1}},
        evidence.verify,
    ),
    "ops_learn_search": (
        "选择 options 的 search 编号补充公开证据。可指定 reads 和 public_terms 中的 keywords。",
        {
            "search": {"type": "integer"},
            "reads": {"type": "integer"},
            "keywords": {"type": "array", "items": TEXT, "maxItems": 3},
        },
        evidence.learn,
    ),
}
SOURCES = ("ops_source_search", "ops_source_read")
ROLES = {
    "decision": (*SOURCES, "ops_plan_feedback", "ops_metric_compare"),
    "research": ("ops_collect_search",),
    "topics": (*SOURCES, "ops_published"),
    "content": (*SOURCES, "ops_published"),
    "learn": (*SOURCES, "ops_learn_search"),
    "comment": ("ops_note_detail", "ops_comment_history"),
    "site_reply": (),
    "industry_public": (*SOURCES, "ops_industry_history"),
    "industry_internal": ("ops_source_search", "ops_industry_history"),
}


class AgentTools:
    tool_limit = 3

    def __init__(self, store, policy, day, role, *, research=None, analytics=None, account=None):
        self.store, self.policy, self.day = store, deepcopy(policy), day
        self.role, self.research, self.analytics, self.account = role, research, analytics, account
        self.toolset = "operations_" + role + "_read"
        self.names = ROLES[role]
        self.verified = False
        self.remaining = 0
        if role == "industry_public" and policy["modules"].get("research"):
            self.terms = [term for term in policy["keywords"] if term.strip() and len(term) <= 80][:16]
            if self.terms:
                self.names += ("ops_verify_public",)
        self.scope = "ops-" + uuid4().hex
        # The runtime registration scope is a capability, never an audit identifier.
        self.receipt_session = uuid4().hex
        self.receipt = None
        self._tools = {name: deepcopy(TOOLS[name]) for name in self.names}
        self._authority = None
        self._closed = False
        self._turn = None
        self.cleanup = ExitStack()
        self.cleanup.callback(self.revoke)
        self.lock = Lock()

    def check_session(self):
        if self._closed:
            raise ValueError(session_authority.STALE)
        try:
            current = session_authority.capture(self.store, self.account)
        except ValueError:
            self.revoke()
            raise
        if self._authority is None:
            self._authority = current
        elif current != self._authority:
            self.revoke()
            raise ValueError(session_authority.STALE)

    def end_turn(self):
        self.remaining = 0
        self._turn = None

    def revoke(self):
        self._closed = True
        self.end_turn()

    def register(self):
        from tools.registry import registry

        self.check_session()
        for name in self.names:
            description, properties, _ = self._tools[name]
            if name == "ops_verify_public":
                description += "可选关键词 " + json.dumps(dict(enumerate(self.terms, 1)), ensure_ascii=False)
            schema = {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": deepcopy(properties),
                    "required": [next(iter(properties))],
                    "additionalProperties": False,
                },
            }
            registry.register(name, self.toolset, schema, partial(self.dispatch, name), scope=self.scope)
            entry = registry.snapshot_registration(name, scope=self.scope)
            if entry is None:
                raise ValueError("运营会话工具未注册")
            self.cleanup.callback(registry.restore_registration, name, entry, None, scope=self.scope)

    def begin(self, message, agent):
        self.check_session()
        self.agent = agent
        data = json.loads(message)
        self.data = data["input"] if "workflow_outputs" in data else data
        if receipt := self.receipt:
            receipt.begin(self.names, message, self.data, self.tool_limit if agent.max_iterations > 1 else 0)
        self._turn = object()
        self.remaining = self.tool_limit
        self.failed_reads = set()
        self.checked_published = False

    def _check_access(self):
        from .collection_ledger import check
        self.check_session()
        check(self.store, self.policy)
        if self.analytics is not None:
            from .industry_batches import check_current
            check_current(self.store, self.analytics, self.policy, self.day, self.analytics["version"])

    def dispatch(self, name, args, **kwargs):
        with self.lock:
            receipt = self.receipt
            counts = receipt.start(name) if receipt else None
            result = self._dispatch(name, args)
            if counts and not (isinstance(result, dict) and "error" in result):
                counts["issues"] -= 1
            return json.dumps(result, ensure_ascii=False)

    def _dispatch(self, name, args):
        turn = self._turn
        if (
            turn is None or not self.remaining
            or name not in self.names
            or self.agent._api_call_count >= self.agent.max_iterations
        ):
            return {"error": "当前任务无此权限或工具次数已用完"}
        if self.role == "topics" and name == "ops_published":
            if self.checked_published:
                return {"error": "已核对旧稿，请优先核对本轮原文并输出选题"}
            self.checked_published = True
        self.remaining -= 1
        _, properties, handler = self._tools[name]
        try:
            self._check_access()
            _validate(properties, args)
            result = handler(self, args)
            self._check_access()
            if self._turn is not turn:
                raise ValueError(session_authority.STALE)
        except ValueError:
            result = {"error": "参数无效、资料不可用或授权已变化"}
        return result


def _validate(properties, args):
    if not isinstance(args, dict) or set(args) - properties.keys() or next(iter(properties)) not in args:
        raise ValueError
    for key, value in args.items():
        kind = properties[key]["type"]
        if kind == "string" and (not isinstance(value, str) or not 0 < len(value.strip()) <= 160):
            raise ValueError
        if kind == "integer" and type(value) is not int:
            raise ValueError
        if kind == "array" and (
            not isinstance(value, list)
            or len(value) > 3
            or not all(isinstance(word, str) and 0 < len(word) <= 160 for word in value)
        ):
            raise ValueError
