"""Public article preview, with a separate opt-in for an embedded note read."""
import ipaddress
import re
from time import monotonic
from urllib.parse import urljoin, urlsplit

import httpx

from ..execution.xhs_read import note_link
from ..manual_platforms import private_link
from ..policy import public_url
from ..recycle_materials import blocked
from . import article_text, book

INVALID = "请提供不含登录凭据的公开帖子或文章链接（HTTP 或 HTTPS）"
TOO_LARGE = "网页过大，请直接粘贴文章"
LIMIT = 3 * 1024 * 1024


def address(value):
    from tools.url_safety import is_safe_url, sensitive_query_param_name
    if not isinstance(value, str) or len(value) > 4096 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ValueError(INVALID)
    try:
        parts = urlsplit(public_url(value))
        url = httpx.URL(value)
        if parts.username is not None or parts.port not in (None, 443 if url.scheme == "https" else 80):
            raise ValueError(INVALID)
        if url.host != parts.hostname or not url.host or "%" in parts.netloc:
            raise ValueError(INVALID)
    except (ValueError, httpx.InvalidURL) as exc:
        raise ValueError(INVALID) from exc
    host = url.host.rstrip(".").lower()
    if "." not in host or host.endswith((".local", ".localhost", ".internal", ".lan")):
        raise ValueError(INVALID)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and not ip.is_global:
        raise ValueError(INVALID)
    if host == "www.xiaohongshu.com" and parts.path.startswith(("/explore/", "/discovery/item/", "/search_result/")):
        canonical, target = note_link(value)
    else:
        if private_link(value) or sensitive_query_param_name(value):
            raise ValueError(INVALID)
        canonical = target = str(url.copy_with(fragment=None))
    if not is_safe_url(str(url.copy_with(path="/", query=None, fragment=None))):
        raise ValueError("无法访问该网址，请检查网络并使用公开的文章链接")
    return canonical, target


def validate(store, body, urls):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        book.load(store, db, body["platform"], version, policy, body)
        if any(blocked(db, url) for url in urls):
            raise ValueError("这条链接已被屏蔽，请先在资料库中检查")


def decode(raw, charset):
    if not charset:
        meta = re.search(rb"""<meta\b[^>]*charset\s*=\s*['"]?([a-zA-Z0-9_.-]+)""", raw[:8192], re.IGNORECASE)
        charset = meta[1].decode() if meta else "utf-8"
    codec = {"gbk": "gb18030", "gb2312": "gb18030", "gb18030": "gb18030",
             "big5": "big5", "shift_jis": "shift_jis", "windows-1252": "cp1252"}.get(charset.lower(), "utf-8-sig")
    try:
        return raw.decode(codec)
    except UnicodeError as exc:
        raise ValueError("无法识别网页编码，请直接粘贴文章") from exc


def read(response, deadline):
    if response.status_code != 200:
        raise ValueError(f"网站未返回正文（{response.status_code}），请检查链接或直接粘贴文章")
    mime = response.headers.get("content-type", "").split(";")[0].lower().strip()
    attachment = "attachment" in response.headers.get("content-disposition", "").lower()
    if attachment or mime not in ("", "text/html", "application/xhtml+xml", "text/plain"):
        raise ValueError("链接没有指向文章网页，请使用详情链接或选择文件")
    size = response.headers.get("content-length", "")
    if size.isdecimal() and (len(size) > 12 or int(size) > LIMIT):
        raise ValueError(TOO_LARGE)
    raw = bytearray()
    for chunk in response.iter_bytes():
        if len(raw) + len(chunk) > LIMIT:
            raise ValueError(TOO_LARGE)
        if monotonic() > deadline:
            raise ValueError("读取网页超时，请稍后重试")
        raw.extend(chunk)
    source = decode(raw, response.charset_encoding)
    if "\x00" in source:
        raise ValueError("未识别到文章文本，请检查链接")
    if mime == "text/plain" and not source.lstrip().startswith("<"):
        return article_text.checked("", source)
    return article_text.extract(source)


def result(store, body, chain, article):
    validate(store, body, chain)
    return {"site": urlsplit(chain[-1]).hostname, "title": article[0], "body": article[1]}


def fetch(store, body, client):
    deadline = monotonic() + 18
    value = body.get("url")
    chain = []
    note = None
    retry = body.get("embedded")
    if retry is not None:
        note_link(retry)
    for _ in range(5):
        canonical, target = address(value)
        chain.append(canonical)
        validate(store, body, chain)
        if canonical.startswith("https://www.xiaohongshu.com/explore/"):
            if retry is not None:
                from . import link_note
                return result(store, body, chain, link_note.read(store, target, retry))
            note = canonical
        if monotonic() >= deadline:
            raise ValueError("读取网页超时，请稍后重试")
        client.cookies.clear()
        with client.stream("GET", target, timeout=min(7, max(1, deadline - monotonic()))) as response:
            if response.has_redirect_location:
                if note:
                    validate(store, body, chain)
                    return {"embedded": note}
                value = urljoin(target, response.headers["location"])
                continue
            if retry is not None:
                raise ValueError("分享链接已变化，请重新识别")
            try:
                article = read(response, deadline)
            except ValueError:
                if not note:
                    raise
                validate(store, body, chain)
                return {"embedded": note}
        return result(store, body, chain, article)
    raise ValueError("网页跳转次数过多，请粘贴最终的文章链接")


def preview(store, body):
    from tools.url_safety import SSRFConnectionBlocked, create_ssrf_safe_client
    validate(store, body, [])
    headers = {"Accept": "text/html,application/xhtml+xml,text/plain", "Accept-Encoding": "identity",
               "Accept-Language": "zh-CN,zh;q=0.9"}
    try:
        with create_ssrf_safe_client(headers=headers, follow_redirects=False, trust_env=False) as client:
            return fetch(store, body, client)
    except (httpx.HTTPError, httpx.InvalidURL, SSRFConnectionBlocked, OSError) as exc:
        raise ValueError("无法读取网页，请检查链接和网络，或直接粘贴文章") from exc
