"""Bounded research. The Agent can select public searches, never supply network arguments."""

from contextlib import closing
import json
import time

from .. import model
from ..collection_ledger import budget, check
from ..model_budget import quota_exempt, remaining_calls
from ..model_budget_ledger import TokenBudgetReached, budget_days
from ..operator_evidence import passages
from ..source_library import available_sources
from ..agent_tools import AgentTools
from ..writing_agent import TextSession
from .retrieval import Focus

MAX_ROUNDS = 3
MAX_SEARCHES = 2
MAX_READS = 3

DECIDE = (
    "你负责专项研究。先判断现有证据能否回答问题，证据够时直接给结论。"
    "每轮只能返回一种 JSON 对象。需要补证时优先调用 ops_learn_search，工具不可用时选择 options 中一个尚未使用的检索编号，"
    '返回 {"search":编号,"reads":读取篇数}，两项只用整数。'
    "如需聚焦某一条件，可用 keywords 数组从 public_terms 选最多三个词补充本次检索。"
    "不生成网址，不得提供列表外的词。"
    "依据 last_search 和新增 sources 调整方向，首次尽量只读一篇，为交叉核对留额度。核对原文时以 citation_passage 为引用依据。"
    "需要本人记录、私有信息或实时人工确认时不要联网，直接说明缺口。"
    "options 为空时必须结束。结束时仅返回 findings 和可选的 missing，"
    "只能引用已收到且仍在 allowed_ids 中的来源。"
)


def collect_public(store, policy, day, focus, queries, limit):
    from ..collection import collect

    previous = store.run_options
    store.run_options = {
        **(previous or {}),
        "learning_queries": queries,
        "learning_focus": focus,
        "query_limit": len(queries),
        "read_limit": limit,
    }
    try:
        return collect(store, policy, day) or {}
    finally:
        store.run_options = previous


def public_sources(store, policy, day, *, queries=()):
    # Limit initial recall to today's material and explicitly pinned history.
    from ..recycle_materials import marker, url_key

    sources = available_sources(store, policy, day, include_history=bool(queries))
    with store.connection() as db:
        hidden = {row[0] for row in db.execute("SELECT id FROM objects WHERE kind='source_block'")}
    return [
        s
        for s in sources
        if s.get("visibility", "public") == "public"
        and not s.get("debug_id")
        and not s.get("revoked")
        and (not hidden or marker("source-block", url_key(s.get("url"))) not in hidden)
        and s.get("scope_topic", policy["topic"]) == policy["topic"]
        and (
            not queries or any(o.get("query") in queries for o in s.get("origins", []))
        )
    ]


def _current_source(db, original, policy, day, gap, focus):
    from ..recycle_materials import blocked

    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='source'", (original["id"],)).fetchone()
    if not row:
        return None
    source = {**json.loads(row[0]), "id": original["id"]}
    topic = source.get("scope_topic", policy["topic"])
    same_topic = db.execute("SELECT ? COLLATE ops_topic=?", (topic, policy["topic"])).fetchone()[0]
    if not same_topic or source.get("debug_id") or blocked(db, source.get("url")):
        return None
    if passages([source], day, gap["question"], relevance=focus.passage) != [original]:
        return None
    return source


def unchanged(db, evidence, policy, day, gap):
    """Check the cited snapshot again under the same lock used for saving findings."""
    focus = Focus(policy, gap)
    return all(key == row["id"] and _current_source(db, row, policy, day, gap, focus)
               for key, row in evidence.items())


class Research:
    def __init__(self, store, policy, day, gap):
        self.store, self.policy, self.day, self.gap = store, policy, day, gap
        self.focus = Focus(policy, gap)
        queries = [*self.focus.queries(), *self.focus.queries(alternate=True)]
        self.options = dict(enumerate(dict.fromkeys(queries), 1))
        self.terms = list(dict.fromkeys([*self.focus.facets, *policy["keywords"]]))[:16]
        self.counts = dict(
            rounds=0, searches=0, candidates=0, attempted=0, reads=0, relevant=0
        )
        self.last = None
        self.evidence = {}
        self.deadline = time.monotonic() + model.REQUEST_TIMEOUT
        allocations = getattr(store, "read_allocations", {}) or {}
        self.cap = min(
            MAX_READS,
            allocations.get("learn", MAX_READS),
            (store.run_options or {}).get("read_limit", MAX_READS),
        )

    def remaining_reads(self):
        daily = self.policy["limits"]["source"] - budget(self.store, self.day)
        return max(0, min(daily, self.cap - self.counts["attempted"]))

    def gather(self, queries=()):
        sources = public_sources(self.store, self.policy, self.day, queries=queries)
        fresh = [s for s in sources if s["id"] not in self.evidence]
        rows = passages(
            fresh, self.day, self.gap["question"], limit=3, relevance=self.focus.passage
        )
        self.evidence.update((row["id"], row) for row in rows)
        self.counts["relevant"] = len(self.evidence)
        return rows

    def search(self, key, decision):
        query = self.options.pop(key)
        keywords = decision.get("keywords")
        if isinstance(keywords, list):
            # Emit only server-owned terms, never arbitrary model text or URLs.
            extra = [
                word for word in self.terms if word in keywords and word not in query
            ]
            query = " ".join([query, *extra[:3]])
        requested = decision.get("reads")
        limit = min(
            self.remaining_reads(), max(1, requested) if type(requested) is int else 1
        )
        stats = collect_public(
            self.store, self.policy, self.day, self.focus, [query], limit
        )
        rows = self.gather([query])
        self.counts["searches"] += 1
        self.counts["attempted"] += stats.get("attempted", 0)
        self.counts["reads"] += stats.get("succeeded", 0)
        self.counts["candidates"] += stats.get("candidates", 0)
        self.last = {
            "id": key,
            "candidates": stats.get("candidates", 0),
            "reads": stats.get("succeeded", 0),
            "relevant": len(rows),
            "search_errors": stats.get("search_errors", 0),
            "failed": stats.get("failed", 0),
        }
        self.store.event(
            "learning_search", {"day": self.day, **self.last, "query": query}
        )
        return rows

    def lookup(self, identity):
        if identity not in self.evidence or self.stop_reason():
            raise ValueError
        with self.store.connection() as db:
            source = _current_source(db, self.evidence[identity], self.policy, self.day, self.gap, self.focus)
            if not source:
                raise ValueError
            return source

    def local_search(self, query):
        if self.stop_reason():
            raise ValueError
        sources = public_sources(self.store, self.policy, self.day)
        matches = [row for row in sources if query.casefold() in
                   (str(row.get("title") or "") + row.get("text", "")).casefold()]
        rows = passages(matches, self.day, self.gap["question"], limit=3, relevance=self.focus.passage)
        self.evidence.update((row["id"], row) for row in rows)
        self.counts["relevant"] = len(self.evidence)
        return {"sources": rows, "allowed_ids": list(self.evidence)}

    def tool_search(self, args, offered):
        key = args["search"]
        if (type(key) is not int or key not in self.options or not any(o["id"] == key for o in offered)
                or self.counts["searches"] >= MAX_SEARCHES or not self.remaining_reads() or self.stop_reason()):
            raise ValueError
        rows = self.search(key, args)
        remaining = self.remaining_reads()
        options = [o for o in offered if o["id"] in self.options] if (
            remaining and self.counts["searches"] < MAX_SEARCHES) else []
        return {"sources": rows, "allowed_ids": list(self.evidence), "last_search": self.last,
                "remaining_reads": remaining, "options": options}

    def turn(self, session, instruction, rows, options):
        data = {
            "sources": rows,
            "reference_passages": [
                {k: r[k] for k in ("id", "title", "section")} for r in rows
            ],
            "allowed_ids": list(self.evidence),
            "options": [{"id": k, "query": q} for k, q in options.items()],
            "remaining_reads": self.remaining_reads(),
            "public_terms": self.terms if options else [],
            "last_search": self.last,
        }
        if self.counts["rounds"]:
            # Business context was already included in the first user message.
            data["business_experience"] = []
        else:
            data.update(
                question=self.gap["question"],
                category=self.gap["category"],
                topic=self.policy["topic"],
                goal=self.policy["goal"],
                audience=self.policy["audience"],
            )
        self.counts["rounds"] += 1
        self.store.progress(
            "专项学习：评估资料与下一步", {"round": self.counts["rounds"]}
        )
        return model.generate(
            self.store,
            self.policy,
            self.day,
            DECIDE + instruction,
            data,
            completion=session,
            output_limit=2400,
        )

    def run(self, instruction):
        with closing(TextSession(AgentTools(self.store, self.policy, self.day, "learn", research=self))) as session:
            return self._run(session, instruction)

    def stop_reason(self):
        check(self.store, self.policy)
        if time.monotonic() >= self.deadline:
            return "已到研究时限"
        with self.store.connection() as db:
            try:
                budget_days(
                    self.store, db, self.policy, enforce=not quota_exempt(self.store)
                )
            except TokenBudgetReached:
                return "当日模型额度已用完"
            if not unchanged(db, self.evidence, self.policy, self.day, self.gap):
                return "研究资料已变更，未继续使用旧内容"
        if remaining_calls(self.store, self.policy, self.day) <= 0:
            return "本轮模型额度已用完"
        return ""

    def _run(self, session, instruction):
        rows = self.gather()
        while self.counts["rounds"] < MAX_ROUNDS:
            if reason := self.stop_reason():
                return None, reason
            remaining = min(
                MAX_ROUNDS - self.counts["rounds"], remaining_calls(self.store, self.policy, self.day)
            )
            can_search = (
                remaining > 1
                and self.counts["searches"] < MAX_SEARCHES
                and self.remaining_reads()
            )
            options = self.options if can_search else {}
            if not options and not self.evidence:
                return None, self.empty_reason()
            session.iterations = remaining
            result = self.turn(session, instruction, rows, options)
            self.counts["rounds"] += session.followups
            if "search" not in result:
                return result, ""
            key = result["search"]
            if (type(key) is not int or key not in options or "findings" in result
                    or self.counts["rounds"] >= MAX_ROUNDS or self.counts["searches"] >= MAX_SEARCHES
                    or not self.remaining_reads()):
                return None, "检索选择无效或超出本轮额度"
            if reason := self.stop_reason():
                return None, reason
            rows = self.search(key, result)

    def empty_reason(self):
        if self.counts["reads"]:
            return "未找到与问题相关的可引用正文"
        if self.last and self.last["search_errors"]:
            return "检索出错，未取得可用资料"
        if self.counts["attempted"]:
            return "未成功读取正文"
        return "未找到可引用的公开资料"
