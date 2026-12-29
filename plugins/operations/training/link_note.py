"""An explicit retry can use the existing, account-bound, read-only note worker."""
import uuid

from .. import collection_ledger as ledger
from ..execution.xhs_account import account_problem, account_target
from ..execution.xhs_read import note_link
from ..execution_pause import ExecutionPaused
from ..policy import local_day
from ..workspace_execution import check_running
from .article_text import checked


def account(store, policy, expected=None):
    ledger.check(store, policy)
    check_running(store, web=True)
    with store.connection() as db:
        business = store.scope["business_id"]
        target = expected or account_target(db, business)
        problem = account_problem(db, business, target, policy["account_id"])
        if problem or not target["identity"]:
            raise ValueError(problem or "请在运营平台确认小红书账号，或直接粘贴文章")
        return target


def read(store, navigation, expected):
    from ..workflow import browser
    canonical, navigation = note_link(navigation)
    if canonical != expected or not store.workspace:
        raise ValueError("笔记地址已变化，请重新识别")
    _, policy = store.policy()
    if not policy["modules"]["research"] or not policy["enabled"] or policy["paused"]:
        raise ValueError("当前业务未开启资料采集，请直接粘贴文章")
    if not store.online():
        raise ValueError("请先打开当前业务的运营端内嵌窗口，或直接粘贴文章")
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError("当前账号正在执行任务，请稍后重试")
    try:
        target = account(store, policy)
        if ledger.reserve(store, policy, local_day(policy), canonical, claim=token) is None:
            raise ValueError("当前笔记正在读取或已达到采集限额，请直接粘贴正文")
        try:
            page = browser(store, "account", {"readonly_inventory": "xiaohongshu_collection",
                           "operation": "read", "account_id": target["identity"], "url": navigation})
            account(store, policy, target)
        finally:
            with store.connection() as db:
                ledger.release_read(db, policy["topic"], canonical, token)
    except ExecutionPaused as exc:
        raise ValueError("网页操作已暂停，请在运营平台检查登录和验证状态") from exc
    finally:
        store.release(token)
    if page.get("account_id") != target["identity"] or page.get("state") == "unavailable":
        raise ValueError("内嵌网页未能确认账号或笔记不可用，请直接粘贴文章")
    if note_link(page.get("url"))[0] != canonical or not isinstance(page.get("text"), str):
        raise ValueError("未读取到指定笔记的正文，请直接粘贴文章")
    return checked(str(page.get("title") or ""), page["text"])
