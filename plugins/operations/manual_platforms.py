"""Account-owned web shortcuts, kept out of the automated platform registry."""
import json
import re
import unicodedata
import uuid
from urllib.parse import unquote, urlsplit

from .lesson_privacy import sensitive
from .login_status import PLATFORMS

PRIVATE_LINK = "该链接可能包含登录凭据或临时口令，请改用网站首页"
_CREDENTIAL = re.compile(
    r"(?:^|[?&#;/\s])(?:code|auth|authorization|ticket|key|jwt|password|passwd|pwd|otp|pin|passcode|secret|"
    r"(?:access|id|refresh|xsec|auth|session|oauth|csrf)?[-_.]?token|(?:api|access)[-_.]?key|client[-_.]?secret|"
    r"(?:auth|authorization|verification|one[-_.]?time)[-_.]?code|oauth[-_.]?verifier|"
    r"session(?:[-_.]?id)?|(?:x-amz-)?signature|sig|验证码|驗證碼|密码|密碼)\s*[:=]|"
    r"/(?:reset[-_]?password|password[-_]?reset|magic[-_]?link|verify[-_]?email|token)/[^/?#]+|"
    r"://[^/?#&]*@"
)
_QUERY = re.compile(r"(?:[?&#;])(?:q|query|keyword|search|kw|s)=([^&#;]+)")


def private_link(value):
    # OAuth responses can be nested in a return URL or a fragment.
    for _ in range(3):
        text = unicodedata.normalize("NFKC", value).casefold()
        if _CREDENTIAL.search(text) or any(sensitive(word.replace("+", " "), keyword=True)
                                           for word in _QUERY.findall(text)):
            return True
        decoded = unquote(value)
        if decoded == value:
            return False
        value = decoded
    return True


def _display(page):
    hide_name = private_link(page["name"])
    if not hide_name and not private_link(page["url"]):
        return page
    parsed = urlsplit(page["url"])
    port = parsed.port
    default = 443 if parsed.scheme == "https" else 80
    origin = f"{parsed.scheme}://{parsed.hostname}" + (f":{port}" if port and port != default else "")
    return {"id": page["id"], "name": parsed.hostname if hide_name else page["name"],
            "url": origin + "/", "needs_home_confirmation": True}


def _stored(db, account, prefix=""):
    row = db.execute(f"SELECT data FROM {prefix}preferences WHERE id=?", ("manual-platforms:" + account,)).fetchone()
    return json.loads(row[0]) if row else []


def pages(db, account, prefix=""):
    return [_display(page) for page in _stored(db, account, prefix)]


def learning_origin(db, site, account):
    page = next((item for item in _stored(db, account, "directory.") if item["id"] == site), None)
    if not page:
        raise ValueError("手动平台已移除或账号不匹配")
    if _display(page).get("needs_home_confirmation"):
        raise ValueError(PRIVATE_LINK)
    parsed = urlsplit(page["url"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("学习仅支持 HTTPS 网站")
    return "https://" + parsed.hostname + (f":{parsed.port}" if parsed.port not in (None, 443) else "")


def selected_topic(store, db):
    scope = store.scope
    topic = db.execute(
        """SELECT t.id FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id
           WHERE b.id=? AND b.account=? AND t.archived=0
           ORDER BY t.id=(SELECT json_extract(data,'$.topic_id') FROM directory.preferences WHERE id='selection')
           DESC, t.rowid LIMIT 1""", (scope["business_id"], scope["account"])
    ).fetchone()
    return topic and topic[0] == scope["id"]


def _host(url):
    return urlsplit(url).hostname.lower().rstrip(".").removeprefix("www.")


def _page(body, existing):
    name, url = body.get("name"), body.get("url")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or not name.isprintable():
        raise ValueError("请填写 1 到 64 个字符的平台名称")
    if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
        raise ValueError("请填写有效的平台网址")
    if private_link(url) or private_link(name):
        raise ValueError(PRIVATE_LINK)
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("请填写有效的平台网址") from None
    if (parsed.scheme not in ("http", "https") or parsed.username is not None
            or not parsed.hostname or not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", parsed.hostname)
            or port == 0):
        raise ValueError("请填写不含账号和密码的 HTTP 或 HTTPS 网址")
    name = name.strip()
    known = [(label, address) for _, label, address in PLATFORMS]
    known.extend((page["name"], page["url"]) for page in existing)
    for label, address in known:
        if _host(address) == _host(url) or label.casefold().replace(" ", "") == name.casefold().replace(" ", ""):
            raise ValueError(f"已添加「{label}」，请直接打开")
    return {"id": "manual-" + uuid.uuid4().hex, "name": name, "url": url}


def _use_home(items, body):
    for index, page in enumerate(items):
        if page["id"] != body.get("id"):
            continue
        safe = _display(page)
        if not safe.pop("needs_home_confirmation", False) or safe["url"] != body.get("url"):
            break
        items[index] = safe
        return
    raise ValueError("平台地址已变化，请刷新后重新确认")


def change(directory, body):
    business, account = body.get("business_id"), body.get("account_id")
    if not isinstance(business, str) or not isinstance(account, str):
        raise ValueError("请选择业务账号")
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM businesses WHERE id=? AND account=? AND archived=0",
                          (business, account)).fetchone():
            raise ValueError("业务账号已变化，请刷新后重试")
        # Editing a sibling shortcut must not silently rewrite a masked old link.
        items = _stored(db, account)
        if body["action"] == "add_platform":
            items.append(_page(body, [_display(item) for item in items]))
        elif body["action"] == "use_platform_home":
            from .search_lesson_access import end_site_requests
            _use_home(items, body)
            end_site_requests(db, account, body["id"])
        elif body["action"] == "remove_platform":
            if not isinstance(body.get("id"), str):
                raise ValueError("请选择要移除的平台")
            remaining = [item for item in items if item["id"] != body["id"]]
            if len(remaining) != len(items):
                saved = db.execute("SELECT data FROM preferences WHERE id='pull_platforms'").fetchone()
                if saved:
                    keep = [site for site in json.loads(saved[0]) if site != body["id"]]
                    db.execute("UPDATE preferences SET data=? WHERE id='pull_platforms'", (json.dumps(keep),))
                db.execute("DELETE FROM account_logins WHERE account_id=? AND platform=?", (account, body["id"]))
            items = remaining
            db.execute("DELETE FROM phone_lessons WHERE account=? AND site=?", (account, body["id"]))
            db.execute("DELETE FROM search_lessons WHERE account=? AND site=?", (account, body.get("id")))
            db.execute("DELETE FROM web_draft_lessons WHERE account=? AND site=?", (account, body["id"]))
            db.execute("DELETE FROM web_notification_lessons WHERE account=? AND site=?", (account, body["id"]))
        else:
            raise ValueError("未知的平台操作")
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)",
                   ("manual-platforms:" + account, json.dumps(items, ensure_ascii=False)))
    return {"manual_platforms": [_display(item) for item in items]}
