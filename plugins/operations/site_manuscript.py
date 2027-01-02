"""Reconstruct the exact public edition and media consent at each publication boundary."""

import base64
import hashlib
import json
import re
from urllib.parse import urlsplit

from . import (
    analysis_publication,
    asset_consent,
    content_release,
    login_status,
    publication_sources,
)
from .business_run import active
from .lesson_privacy import sensitive
from .policy import stored_policy
from .session_authority import revision
from .web_automation import digest
from .web_control import scope_account

STALE = "稿件、配图、来源或计划已变化，请重新核对后批准"
ACCOUNT = "发布平台或原账号已变化，请重新核对登录"
VIDEO_LIMIT = 20 * 1024 * 1024


def policy_for(store, db):
    if (
        not store.workspace
        or not active(store, db)
        or scope_account(store, db) != store.scope["account"]
    ):
        raise ValueError("请切回原业务和账号")
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    return version, stored_policy(json.loads(raw))


def options(store, db):
    slot = store.scope["account"]
    pages = {
        key: (name, url)
        for key, name, url in login_status.PLATFORMS
        if key != "xiaohongshu"
    }
    pages.update(
        {
            k: (p["name"], p["url"])
            for k, p in login_status.manual_sites(store, db).items()
        }
    )
    for site, raw in db.execute(
        "SELECT platform,record FROM directory.account_logins WHERE account_id=?",
        (slot,),
    ):
        login = json.loads(raw)
        who = login.get("account_id", "")
        if (
            site not in pages
            or login.get("state") != "logged_in"
            or who.startswith("web-")
            or not re.fullmatch(r"[\w.@-]{1,128}", who)
        ):
            continue
        name, url = pages[site]
        origin = "https://" + urlsplit(url).netloc
        stamp = digest(
            [
                store.scope["business_id"],
                store.scope["id"],
                store.scope["run_epoch"],
                slot,
                revision(db, "binding", store.scope["business_id"]),
                site,
                origin,
                who,
                revision(db, "scheduled_login", slot + ":" + site),
            ]
        )
        yield dict(site=site, name=name, origin=origin, account_id=who, binding=stamp)


def edition(store, db, identity, version, policy):
    from . import creative_cards, draft_feedback, revision_lineage

    row = db.execute(
        "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
    ).fetchone()
    if not row:
        raise ValueError("请先打开当前主题的原稿")
    content = {**json.loads(row[0]), "id": identity}
    from .creative_preview import require_title
    require_title(content)
    if (
        content.get("debug_id")
        or content.get("kanban_target")
        or content.get("visibility", "public") != "public"
        or content.get("scope_topic", policy["topic"]) != policy["topic"]
    ):
        raise ValueError("只能分发当前主题的公开普通稿件")
    title, body = content.get("title"), content.get("body")
    if (
        not isinstance(title, str)
        or not isinstance(body, str)
        or not title.strip()
        or not body.strip()
        or len(title) > 200
        or len(body) > 24576
        or not title.isprintable()
        or sensitive(title + "\n" + body)
    ):
        raise ValueError("请检查稿件长度、标题和正文，移除敏感内容后再分发")
    revision_lineage.require_current(db, identity)
    creative_cards.check_release(store, db, policy, content)
    fingerprint = content_release.fingerprint(content)
    draft_feedback.require_review(db, identity, {"content_revision": fingerprint}, None)
    analysis_publication.check(
        db, {"kind": "publish", "content": content, "human_review": True}, policy
    )
    return review_inputs(store, db, content, version, policy, fingerprint)


def review_inputs(store, db, content, version, policy, fingerprint, *, cache=None):
    """Rebuild the approved edition for distribution and later topic feedback."""
    from .content import validate_content

    # Repeated releases may share every image. Cache only inside a single read transaction.
    cache = {} if cache is None else cache
    signatures = publication_sources.snapshot(db, policy, content, cache=cache.setdefault("sources", {}))
    ids = content.get("asset_ids", [])
    if (not isinstance(ids, list) or len(ids) > 18 or not all(isinstance(key, str) for key in ids)
            or len(ids) != len(set(ids))):
        raise ValueError(asset_consent.CHANGED)
    media = cache.setdefault("media", {})
    order = tuple(ids)
    if order not in media:
        media[order] = _review_media(store, db, content, ids)
    consent, files = media[order]
    validate_content(content, [{"id": key} for key in signatures], files)
    proof = digest(
        [store.scope["id"], content["id"], version, fingerprint, signatures, consent, files]
    )
    return dict(
        title=content["title"],
        body=content["body"].replace("\r\n", "\n"),
        files=files,
        review=proof,
        revision=fingerprint,
        sources=list(signatures),
    )


def _review_media(store, db, content, ids):
    if not ids:
        return {}, []
    consent = asset_consent.revisions(db, content, store)
    if consent is None:
        raise ValueError(asset_consent.CHANGED)
    rows = db.execute("""SELECT id, json_extract(data,'$.name'), json_extract(data,'$.file')
                         FROM objects WHERE kind='asset' AND id=json_extract(data,'$.sha256')
                         AND id IN (SELECT value FROM json_each(?))""", (json.dumps(ids),))
    files = {key: {"id": key, "name": name, "file": path} for key, name, path in rows
             if isinstance(name, str) and isinstance(path, str)}
    if len(files) != len(ids):
        raise ValueError(asset_consent.CHANGED)
    return consent, [files[key] for key in ids]


def formats(edition, video):
    if video:
        return ["mp4"]
    return [file["name"].rsplit(".", 1)[-1].lower() for file in edition["files"]]


def _boxes(view):
    pos = 0
    for _ in range(2048):
        if pos == len(view):
            return
        size = int.from_bytes(view[pos : pos + 4], "big")
        header = 16 if size == 1 else 8
        if size == 1:
            size = int.from_bytes(view[pos + 8 : pos + 16], "big")
        if size < header or pos + size > len(view):
            raise ValueError("MP4 文件结构不完整")
        yield bytes(view[pos + 4 : pos + 8]), view[pos + header : pos + size]
        pos += size
    raise ValueError("MP4 文件分段过多")


def _video_track(track):
    for name, media in _boxes(track):
        if name == b"mdia":
            return any(
                tag == b"hdlr" and data[8:12] == b"vide" for tag, data in _boxes(media)
            )
    return False


def video_file(value):
    if (
        not isinstance(value, dict)
        or value.get("authorized") is not True
        or not isinstance(value.get("data"), str)
        or len(value["data"]) > 4 * ((VIDEO_LIMIT + 2) // 3)
        or not isinstance(value.get("name"), str)
        or not value["name"].lower().endswith(".mp4")
    ):
        raise ValueError("请确认视频使用权，选择不超过 20 MB 的 MP4")
    raw = base64.b64decode(value["data"], validate=True)
    key = hashlib.sha256(raw).hexdigest()
    if key != value.get("sha256") or len(raw) > VIDEO_LIMIT:
        raise ValueError("视频与预览不一致或超过 20 MB")
    parts = list(_boxes(memoryview(raw)))
    if (
        not parts
        or parts[0][0] != b"ftyp"
        or not any(k == b"mdat" and v for k, v in parts)
        or not any(
            _video_track(data)
            for k, moov in parts
            if k == b"moov"
            for tag, data in _boxes(moov)
            if tag == b"trak"
        )
    ):
        raise ValueError("需要包含视频轨道的完整 MP4")
    return key, raw


def media_files(store, db, release, edition):
    from .publication_snapshot import asset_bytes

    if release.get("video"):
        row = db.execute(
            "SELECT data FROM site_clips WHERE id=?", (release["video"],)
        ).fetchone()
        if not row or hashlib.sha256(row[0]).hexdigest() != release["video"]:
            raise ValueError("视频已撤回或变化")
        return [{"name": "video.mp4", "data": base64.b64encode(row[0]).decode()}]
    return [
        {"name": f["name"], "data": base64.b64encode(asset_bytes(f, store)).decode()}
        for f in edition["files"]
    ]
