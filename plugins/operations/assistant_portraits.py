"""Private assistant portraits. Never register these files as publishable assets."""

import base64
import binascii
from hashlib import sha256
from io import BytesIO
import json
import re
import uuid

from PIL import Image, ImageOps

from .policy import now_iso

KIND = "assistant_portrait"
SIZES = (64, 128, 256, 512)
MAX_BYTES = 10 * 1024 * 1024


def preset(value):
    return isinstance(value, str) and bool(
        re.fullmatch(r"p(?:0[1-9]|1[0-9]|2[0-4])", value)
    )


def decode(text):
    if not isinstance(text, str) or not text or len(text) > ((MAX_BYTES + 2) // 3) * 4:
        raise ValueError("请选择 10 MB 以内的头像")
    try:
        raw = base64.b64decode(text, validate=True)
        if len(raw) > MAX_BYTES:
            raise ValueError("图片超过 10 MB")
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            if (
                image.width * image.height > 24_000_000
                or min(image.size) < 64
                or getattr(image, "is_animated", False)
            ):
                raise ValueError(
                    "请使用短边至少 64 像素、总像素不超过 2400 万的静态图片"
                )
            picture = ImageOps.exif_transpose(image).convert("RGBA")
            picture.info.clear()
            return picture
    except (binascii.Error, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("头像格式无效，请使用 JPG、PNG 或 WebP") from exc


def encode(image, size):
    out = BytesIO()
    ImageOps.fit(image, (size, size), method=Image.Resampling.LANCZOS).save(
        out, "WEBP", quality=90
    )
    return base64.b64encode(out.getvalue()).decode("ascii")


def make_record(encoded):
    data = encode(decode(encoded), 512)
    return dict(id=sha256(data.encode()).hexdigest(), data=data, created=now_iso())


def verify(record):
    image = decode(record["data"])
    if image.size != (512, 512) or sha256(
        record["data"].encode()
    ).hexdigest() != record.get("id"):
        raise ValueError("助手头像校验失败")


def select(db, business, prior, body, record):
    from .operator_memory import save

    value = body.get("portrait", prior.get("portrait", ""))
    if record:
        save(db, business, KIND, record)
        value = record["id"]
    elif body.get("avatar") and body.get("avatar") != prior.get("avatar"):
        value = ""
    elif value != "" and not preset(value) and value != prior.get("portrait"):
        raise ValueError("请选择内置人物或上传头像")
    if not isinstance(value, str):
        raise ValueError("头像标识无效")
    db.execute(
        "DELETE FROM resources WHERE business_id=? AND kind=? AND id!=?",
        (business, KIND, value),
    )
    return value


def thumbnail(directory, business, portrait, size):
    if size not in SIZES:
        raise ValueError("头像尺寸无效")
    with directory.connection() as db:
        row = db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind=? AND id=?",
            (business, KIND, portrait),
        ).fetchone()
    if not row:
        raise KeyError("找不到该业务的头像")
    data = json.loads(row[0])["data"]
    return {"data": data if size == 512 else encode(decode(data), size)}


def generate(store, body):
    from . import visual_provider, visual_usage
    from .business_assistant import require_current
    from .model_budget_ledger import reserve, settle
    from .model_budget_recovery import attach
    from .usage_context import run_context
    from .storage_inventory import ensure_capacity

    business = store.scope["business_id"]
    prompt = body.get("description")
    if (
        body.get("confirm") is not True
        or not isinstance(prompt, str)
        or not 1 <= len(prompt.strip()) <= 300
    ):
        raise ValueError("请填写不超过 300 字的人物描述并确认生图费用")
    request = uuid.UUID(str(body.get("request_id"))).hex
    key = "assistant-image:" + business + ":" + request
    ensure_capacity(store)
    version, policy = store.policy()
    selection = visual_provider.selection()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        info = require_current(store.workspace, db, business)
        if (
            body.get("epoch") != info["epoch"]
            or body.get("revision") != info["assistant"]["revision"]
            or store.scope["archived"]
        ):
            raise ValueError("业务或资料已更改，请刷新")
        if (
            db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
            != version
        ):
            raise ValueError("主题设置已更改，请刷新")
        if not db.execute(
            "INSERT OR IGNORE INTO directory.resources VALUES (?,'portrait_request',?,'{}',?)",
            (business, key, now_iso()),
        ).rowcount:
            raise ValueError("本次请求已受理，请核对用量。不会重新生成")
        reserve(store, db, policy, key, False)
        store.write_event(
            db, "image_call", dict(visual_set_id=key, attempt_id=request, **selection)
        )
    instruction = (
        "原创虚构成年运营助手的半写实人物插画，单人正方形头肩像，居中正面，完整发型，"
        "清晰五官，柔和浅色纯背景，不要文字和标志。外貌描述仅供造型参考。"
        + prompt.strip()
    )
    context = run_context(store, key + ":" + request)
    result = None
    try:
        attach(store, key, context, 0)
        result = visual_usage.call(
            store,
            {"id": key, "selection": selection},
            {"id": request},
            lambda: visual_provider.generate(instruction, aspect_ratio="square"),
        )
    finally:
        settle(store, key, result, context, 0)
    raw = visual_provider.image_bytes(result)
    with store.connection() as db:
        current = require_current(store.workspace, db, business)
        if (
            current["epoch"] != info["epoch"]
            or current["assistant"]["revision"] != body["revision"]
        ):
            raise ValueError("生成期间业务或助手资料已变化，未应用头像")
    return {"data": make_record(base64.b64encode(raw).decode())["data"]}
