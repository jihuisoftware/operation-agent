"""Translate a bounded content read into the deployed account-worker protocol."""
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from .search import SearchRequest
from .xhs_account import account_problem

HOME = "https://www.xiaohongshu.com"
_CONTEXT = {"account_id", "readonly_inventory", "operation", "business_id", "topic_id", "phone_revision", "web_revision",
            "account_slot", "run_epoch", "policy_version", "run_id", "manual_run_id", "step_id", "resume_key"}
_FIELDS = {"search": {"keyword", "limit"}, "read": {"url", "fallback_url", "study_images"}}


def note_link(value):
    if not isinstance(value, str) or len(value) > 4096 or re.search(r"[\s\\\x00-\x1f]", value):
        raise ValueError('笔记链接格式无效')
    parts = urlsplit(value)
    match = re.fullmatch(r'/(explore|search_result|discovery/item)/([a-fA-F0-9]{24})/?', parts.path)
    if parts.scheme != 'https' or parts.netloc.lower() != 'www.xiaohongshu.com' or not match:
        raise ValueError('请在内嵌小红书中打开笔记，复制完整笔记链接')
    note_id = match[2].lower()
    canonical = HOME + '/explore/' + note_id
    # Search issues its token for /search_result/<id>; replaying it as a bare /explore/<id>
    # loses the listing context and answers 300031. Keep the entry the card was listed under.
    path = '/search_result/' if match[1] == 'search_result' else '/explore/'
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in {'xsec_token', 'xsec_source'}])
    return canonical, HOME + path + note_id + ('?' + query if query else '')


def search_page(request: SearchRequest) -> str:
    return f"{HOME}/search_result?keyword={quote(request.keyword)}"


def search_payload(request: SearchRequest) -> dict:
    return {"operation": "search", "keyword": request.keyword, "limit": request.limit}


def search_results(request: SearchRequest, response: dict) -> list[str]:
    urls = response.get("urls")
    if not isinstance(urls, list) or len(urls) > request.limit:
        raise ValueError("内嵌窗口没有返回可核对的搜索结果")
    # A detail URL and a signed listing URL can refer to the same note.
    # Only the approved web reader retains the navigation context.
    hits = {}
    for url in urls:
        canonical, navigation = note_link(url)
        hits.setdefault(canonical, navigation)
    observation = response.get("observation")
    if observation is not None and observation != {
        "platform": "xiaohongshu", "intent": "content.search",
        "ids": [key.rsplit("/", 1)[-1] for key in hits],
    }:
        raise ValueError("搜索结果与网页来源标识不一致")
    return list(hits.values())


def _validate(payload):
    operation = payload.get("operation")
    if not isinstance(operation, str) or operation not in _FIELDS:
        raise ValueError("不支持的笔记采集操作")
    if payload.keys() - _CONTEXT - _FIELDS[operation]:
        raise ValueError("采集任务含有未授权的参数")
    if payload.get("operation") == "search":
        SearchRequest(payload.get("keyword"), payload.get("limit", 1))
        return
    note_link(payload.get("url"))
    if "fallback_url" in payload:
        raw = payload["fallback_url"]
        if not isinstance(raw, str) or len(raw) > 2048:
            raise ValueError("搜索返回地址无效")
        parts = urlsplit(raw)
        params = parse_qsl(parts.query, keep_blank_values=True)
        if len(params) != 1 or params[0][0] != "keyword" or raw != search_page(SearchRequest(params[0][1], 1)):
            raise ValueError("搜索返回地址无效")


def validate_binding(store, db, payload, policy, version):
    _validate(payload)
    peer = payload.get("readonly_inventory") == "xiaohongshu_peers"
    if "study_images" in payload:
        from ..peer_visual import consent
        if not peer or not payload["study_images"] or payload["study_images"] != consent(store, policy, db):
            raise ValueError("研究配图授权已变化")
    if peer and not db.execute(
        "SELECT 1 FROM runs WHERE id=? AND stage='peer_study' AND state='running' AND version=?",
        (payload.get("run_id"), version),
    ).fetchone():
        raise ValueError("运营研究任务已结束或规则已变更")
    if not store.workspace or not store.scope:
        raise ValueError("采集任务缺少业务和主题")
    if (payload.get("policy_version") != version or not policy["enabled"] or policy["paused"]
            or not policy["modules"].get("peer_study" if peer else "research")):
        raise ValueError("采集规则已变更或暂停")
    scope = store.scope
    binding = {"business_id": scope["business_id"], "topic_id": scope["id"],
               "account_slot": scope["account"], "run_epoch": scope["run_epoch"]}
    if any(k in payload and payload[k] != v for k, v in binding.items()):
        raise ValueError("采集任务的业务、主题或账号绑定已变化")
    account = payload.get("account_id")
    if not isinstance(account, str) or not account.strip():
        raise ValueError("采集任务缺少实际登录账号")
    problem = account_problem(db, binding["business_id"], {"scope": scope["account"], "identity": account},
                              policy["account_id"])
    if problem:
        raise ValueError(problem)
    return binding
