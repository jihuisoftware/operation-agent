"""Account-owned web shortcuts, kept out of the automated platform registry."""
import json
import re
import uuid
from urllib.parse import urlsplit

from .login_status import PLATFORMS


def pages(db, account):
    row = db.execute("SELECT data FROM preferences WHERE id=?", ("manual-platforms:" + account,)).fetchone()
    return json.loads(row[0]) if row else []


def learning_origin(db, site, account):
    row = db.execute("SELECT data FROM directory.preferences WHERE id=?", ("manual-platforms:" + account,)).fetchone()
    page = next((item for item in json.loads(row[0]) if item["id"] == site), None) if row else None
    if not page:
        raise ValueError("手动平台已移除或账号不匹配")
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
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or parsed.username is not None
            or not parsed.hostname or not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", parsed.hostname)
            or parsed.port == 0):
        raise ValueError("请填写不含账号和密码的 HTTP 或 HTTPS 网址")
    name = name.strip()
    known = [(label, address) for _, label, address in PLATFORMS]
    known.extend((page["name"], page["url"]) for page in existing)
    for label, address in known:
        if _host(address) == _host(url) or label.casefold().replace(" ", "") == name.casefold().replace(" ", ""):
            raise ValueError(f"已添加「{label}」，请直接打开")
    return {"id": "manual-" + uuid.uuid4().hex, "name": name, "url": url}


def change(directory, body):
    business, account = body.get("business_id"), body.get("account_id")
    if not isinstance(business, str) or not isinstance(account, str):
        raise ValueError("请选择业务账号")
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM businesses WHERE id=? AND account=? AND archived=0",
                          (business, account)).fetchone():
            raise ValueError("业务账号已变化，请刷新后重试")
        items = pages(db, account)
        if body["action"] == "add_platform":
            items.append(_page(body, items))
        else:
            if not isinstance(body.get("id"), str):
                raise ValueError("请选择要移除的平台")
            items = [item for item in items if item["id"] != body["id"]]
            db.execute("DELETE FROM phone_lessons WHERE account=? AND site=?", (account, body["id"]))
            db.execute("DELETE FROM search_lessons WHERE account=? AND site=?", (account, body.get("id")))
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)",
                   ("manual-platforms:" + account, json.dumps(items, ensure_ascii=False)))
    return {"manual_platforms": items}
