"""Daily planning can suggest work within a scope, never grant a platform permission."""
from collections import Counter
from dataclasses import dataclass
import json

from ..business_run import active
from ..outcomes import StageSkipped
from ..policy import stored_policy
from ..search_lesson_quality import TRIAL_ISSUES
from ..session_authority import revision
from .. import trial_attribution
from ..web_control import account_state, scope_account


def _state(data):
    if data.get("blocked"):
        return "页面已变化，需重新示范"
    if data.get("paused"):
        return "已停用"
    if not data.get("rule"):
        return "未示范"
    if data.get("passes") != 2:
        issue = TRIAL_ISSUES.get(data.get("trial_issue"))
        return issue or "待验证"
    if article := data.get("article"):
        if article.get("blocked"):
            return "搜索已验证，正文版式已变化"
        return "搜索与正文已验证，逐次确认" if article.get("passes") == 2 else "搜索已验证，正文待验证"
    return "已验证，逐次确认"


def _sites(db, slot, prefix):
    from ..manual_platforms import pages

    return [(page["id"], bool(page.get("needs_home_confirmation"))) for page in pages(db, slot, prefix)]


def _lessons(db, slot, topic):
    sites = _sites(db, slot, "directory.")
    if not sites:
        return ()
    rows = db.execute("""SELECT site,revision,data FROM directory.search_lessons
                         WHERE topic=? AND account=?""", (topic, slot))
    saved = {site: (version, _state(json.loads(data))) for site, version, data in rows}
    return tuple((site, 0, "入口待核对") if hidden else (site, *saved.get(site, (0, "未示范")))
                 for site, hidden in sites)


def _account(db, slot, prefix="directory."):
    state = account_state(db, slot, prefix, cleanup=False)
    row = db.execute(f"""SELECT a.identity,l.record FROM {prefix}accounts a
        LEFT JOIN {prefix}account_logins l ON l.account_id=a.id AND l.platform='xiaohongshu'
        WHERE a.id=?""", (slot,)).fetchone()
    login = json.loads(row["record"]) if row["record"] else {}
    principal = login.get("account_id") if login.get("state") == "logged_in" else ""
    if state["held"] or state["conflict"]:
        return "", "账号正在接管或存在冲突"
    if not row["identity"]:
        return "", "小红书账号未绑定"
    if not principal or principal != row["identity"]:
        return "", "小红书账号待核对"
    return principal, ""


def _changes(db, slot, business, prefix="directory."):
    from ..execution.phone_scope import last_revision
    phone = last_revision(db, slot, prefix)
    return (revision(db, "binding", business, prefix), revision(db, "login", slot, prefix), phone or None,
            trial_attribution.generation(db, business, prefix))


def stamp(db, business):
    row = db.execute("SELECT account FROM businesses WHERE id=?", (business,)).fetchone()
    if not row:
        return ()
    slot = row[0]
    # A rejected trial keeps its rule revision. Only a changed diagnostic
    # affects today's plan, not another failed attempt or a live lease.
    changes = db.execute("""SELECT l.topic,l.site,l.revision,json_extract(l.data,'$.trial_issue'),
        json_extract(l.data,'$.booking.id'),json_extract(l.data,'$.booking.state'),
        json_extract(l.data,'$.booking.until')<=unixepoch() FROM search_lessons l
        JOIN topics t ON t.id=l.topic WHERE l.account=? AND t.business_id=? AND t.archived=0
        ORDER BY l.topic,l.site""", (slot, business))
    return (_changes(db, slot, business, ""), _account(db, slot, ""),
            _sites(db, slot, ""), [tuple(row) for row in changes])


@dataclass(frozen=True)
class Limits:
    version: int
    revisions: tuple
    stopped: str
    account: str
    issue: str
    lessons: tuple
    disputed: int

    def check(self, expected):
        if self.revisions[-1] != expected.revisions[-1]:
            raise StageSkipped("经营指标已更新，保留原计划，本轮建议未采用")
        if self != expected:
            raise StageSkipped("经营范围、账号或平台技能已变化，保留原计划")

    def summary(self):
        # No site IDs, URLs, keywords, credentials or account identifiers in this view.
        result = [text for text in (self.stopped, self.issue) if text]
        if self.disputed:
            result.append(f"有 {self.disputed} 份试运营作品与登记信息有差异，相关指标暂停用于经营分析，请核对原作品。")
        if self.lessons:
            counts = Counter(state for _, _, state in self.lessons)
            items = "。".join(f"{count} 个平台{name}" for name, count in sorted(counts.items()))
            result.append(f"手动平台共 {len(self.lessons)} 个，{items}。搜索与正文读取均须用户逐次确认。")
        return result

    def question(self, proposal, task):
        if proposal.needs == "manual_search":
            return "手动平台搜索需要你单独确认。是否先核对资料，再决定如何调整？"
        accounts = task["target"].get("accounts", {})
        if proposal.needs == "platform_account" or "xiaohongshu" in accounts:
            if self.issue or accounts.get("xiaohongshu", self.account) != self.account:
                return (self.issue or "任务账号已变化") + "，是否先保留为本地建议？"
        return ""


def read(store, db, policy=None):
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    current = stored_policy(json.loads(raw))
    if policy is not None and policy != current:
        raise StageSkipped("运营规则已变化，保留原计划")
    slot = scope_account(store, db)
    scope = store.scope
    stopped = ""
    if not active(store, db) or slot != scope["account"]:
        stopped = "业务未运行或已切换，保留原计划"
    elif not current["enabled"] or current["paused"]:
        stopped = "主题未启用或已暂停，保留原计划"
    account, issue = _account(db, slot)
    if account and current["account_id"] and account != current["account_id"]:
        account, issue = "", "小红书账号与主题设置不符"
    return Limits(version, _changes(db, slot, scope["business_id"]), stopped, account, issue,
                  _lessons(db, slot, scope["id"]), trial_attribution.count(db))


def capture(store, policy):
    with store.connection() as db:
        db.execute("BEGIN")
        value = read(store, db, policy)
    if value.stopped:
        raise StageSkipped(value.stopped)
    return value
