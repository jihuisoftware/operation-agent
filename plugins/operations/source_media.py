"""Bounded local reference-image snapshots; collecting an image grants no publishing rights."""
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin

import httpx
from PIL import Image

from .policy import now_iso, public_url
from .source_image_markup import ImageLinks, markup


def image_urls(page, candidate, base, text):
    links = []
    for record in (page, candidate, page.get("metadata") or {}):
        if not isinstance(record, dict):
            continue
        images = record.get("images") or []
        if isinstance(images, list):
            links.extend(item.get("url", item.get("src")) if isinstance(item, dict) else item for item in images)
        links.extend(record.get(key) for key in ("image", "image_url", "thumbnail", "ogImage", "og:image"))
    links.extend(markup(text)[1])
    parser = ImageLinks()
    parser.feed(str(page.get("html") or "")[:100_000])
    links.extend(parser.urls)
    urls = {}
    for link in links:
        if not isinstance(link, str) or not link.strip():
            continue
        try:
            url = public_url(urljoin(base, link.strip()))
        except ValueError:
            continue
        urls[url] = None
    return list(urls)


def directory(store):
    from plugins.plugin_storage import plugin_data_dir
    root = store.workspace.root if store.workspace else Path(store.path).parent if store.path else plugin_data_dir("operations")
    return root / "reference-images"


def download(url, *, max_bytes=2 * 1024 * 1024):
    from tools.url_safety import create_ssrf_safe_client, is_safe_url
    with create_ssrf_safe_client(timeout=8, follow_redirects=False) as client:
        for _ in range(4):
            if not is_safe_url(url):
                raise ValueError("图片地址不可访问")
            with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = public_url(urljoin(url, response.headers["location"]))
                    continue
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("图片超过下载大小上限")
                    chunks.append(chunk)
                return b"".join(chunks)
    raise ValueError("图片跳转次数过多")


def image_mime(payload):
    with Image.open(BytesIO(payload)) as picture:
        if picture.format not in {"PNG", "JPEG", "WEBP"} or picture.width * picture.height > 20_000_000:
            raise ValueError("参考图片格式或尺寸不支持")
        mime = Image.MIME[picture.format]
        picture.verify()
    return mime


def save_payload(store, payload, mime):
    identity = hashlib.sha256(payload).hexdigest()
    path = directory(store)
    path.mkdir(parents=True, exist_ok=True)
    target = path / identity
    if not target.is_file():
        with NamedTemporaryFile(dir=path, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            temporary.write_bytes(payload)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    store.put("source_image", {"file": identity, "mime": mime, "captured_at": now_iso(),
                               "authorized": False, "usage": "reference_only"}, identity)
    return identity


def local_image(identity):
    return {"id": identity, "state": "saved", "authorized": False}


def error_reason(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, ValueError) and str(exc).startswith(("参考图片", "图片")):
        return str(exc)
    return type(exc).__name__


def capture(store, urls, source_url, *, heartbeat=None):
    images = {}
    for url in urls:
        store.renew()
        if heartbeat:
            heartbeat()
        identity, error = fetch_image(store, url)
        if error:
            store.event("source_image_error", {"source_url": source_url, "error": error})
            continue
        images[identity] = local_image(identity)
    return list(images.values())


def fetch_image(store, url):
    try:
        payload = download(url)
        mime = image_mime(payload)
    except (ValueError, OSError, httpx.HTTPError, Image.DecompressionBombError, SyntaxError) as exc:
        return None, error_reason(exc)
    return save_payload(store, payload, mime), None
