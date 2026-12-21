"""One foreground navigation to a literal result of a verified, same-site article search."""
import re
import time
import uuid

from .lesson_privacy import sensitive
from .recycle_materials import blocked
from .workspace_execution import release_account

FIELDS = {
    "article_open": {"revision", "search", "path"},
    "article_go": {"revision", "search", "path", "attempt"},
    "article_landed": {"revision", "search", "path", "attempt"},
}
CONTROL = re.compile(
    r"(?:^|[-_])(?:login|logout|signout|signin|messages?|dm|follow|like|share|edit|create|delete|"
    r"remove|subscribe|publish|reply|submit|pay|checkout|download|token|reset|verify)(?:$|[-_])",
    re.IGNORECASE,
)


def _path(route, key, flag):
    from .article_lessons import CONTROL_NAMES, PATH
    prefix = route.replace("/", "-") + "_"
    if not flag or not key.startswith(prefix):
        return None
    slug = key[len(prefix):]
    path = "/" + route + "/" + slug + ("/" if flag == "slash" else "")
    if (PATH.fullmatch(path) and slug.lower() not in CONTROL_NAMES and not CONTROL.search(slug)
            and not sensitive(slug, keyword=True)):
        return path
    return None


def choices(store, db, lesson, body, origin, *, booking=None):
    from .article_lessons import _hash
    from .phone_articles import result_markers
    from . import search_reading
    recent = lesson.get("recent", {})
    article = lesson.get("article", {})
    links = body["links"]
    if (not isinstance(links, list) or len(links) != len(body["ids"])
            or any(flag not in ("", "slash", "plain") for flag in links)):
        raise ValueError("结果链接格式无效")
    if (not recent or recent["token"] != _hash(lesson, body["attempt"])
            or article.get("passes") != 2 or article.get("blocked")):
        return []
    urls, hashes, paths = {}, [], {}
    for index, key in enumerate(body["ids"]):
        path = _path(article["rule"]["route"], key, links[index])
        if path and not blocked(db, origin + path):
            paths[index] = path
            urls[index] = origin + path
            hashes.append(_hash(lesson, path))
    recent["opening"] = {"version": article["version"], "paths": hashes}
    markers = result_markers(store, db, body["site"], urls, booking=booking) if urls else {}
    result = [{"index": index, **markers.get(index, {})} for index in urls]
    search_reading.remember(lesson, booking, recent, paths, result)
    return result


def handle(store, db, lesson, body, window, recent, origin):
    from .article_lessons import STALE, _hash, _target
    route, _ = _target(lesson, recent, body["path"])
    article = lesson.get("article", {})
    opening = recent.get("opening", {})
    path_hash = _hash(lesson, body["path"])
    if (article.get("blocked") or article.get("passes") != 2 or article["rule"]["route"] != route
            or opening.get("version") != article["version"] or path_hash not in opening.get("paths", [])
            or blocked(db, origin + body["path"])):
        raise ValueError(STALE)
    return navigate(store, db, lesson, body, window, opening, path_hash, recent["expires"], listed=False)


def navigate(store, db, lesson, body, window, opening, path_hash, deadline, *, listed):
    from .article_lessons import STALE, _pending, claim_step
    now = time.time()
    action = body["action"]
    prefix = "list_" if listed else ""
    if action in ("article_open", "article_list_open"):
        if opening.get("issued"):
            raise ValueError("本次搜索已发放打开许可，请核对原页面或重新搜索")
        expires = min(now + 15, deadline)
        lease = claim_step(store, db, lesson, body, lesson.get("recent", {}), expires)
        ticket = "link-" + uuid.uuid4().hex
        # Neither the old article reader nor the search gates can consume these phases.
        check_until = min(now + 5, expires)
        lesson["pending"] = dict(id=lease, client_attempt=ticket, window=window, session=body["session"],
                                 detail="open", next=prefix + "check_link", expires=expires, check_until=check_until,
                                 path_hash=path_hash)
        return {"attempt": ticket, "opening": "check_link", "expires": check_until}
    dispatch = action in ("article_go", "article_list_go")
    step = prefix + ("check_link" if dispatch else "open_link")
    pending = _pending(store, db, lesson, body, window, step)
    if pending["path_hash"] != path_hash or pending["expires"] <= now:
        raise ValueError(STALE)
    if dispatch:
        if pending["check_until"] <= now:
            raise ValueError(STALE)
        # The reply can be lost while the browser is already navigating.
        # Ending the lease must not make the same search dispatchable again.
        opening["issued"] = True
        pending["next"] = prefix + "open_link"
        return {"attempt": body["attempt"], "opening": "open_link", "expires": min(now + 5, pending["expires"])}
    release_account(store, db, pending["id"], body["worker"])
    del lesson["pending"]
    return {"attempt": body["attempt"], "opening": "landed"}
