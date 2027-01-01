"""Small in-app previews; original authorized assets remain unchanged."""
import base64
import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps


def validate_upload(filename, content, authorized):
    if not authorized or not content or len(content) > 20 * 1024 * 1024:
        raise ValueError("素材必须确认使用授权，且文件不超过 20 MB")
    digest = hashlib.sha256(content).hexdigest()
    suffix = Path(filename).suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("首版支持 PNG、JPEG、WebP 图片")
    try:
        with Image.open(BytesIO(content)) as picture:
            if picture.format not in {"PNG", "JPEG", "WEBP"} or picture.width * picture.height > 40_000_000:
                raise ValueError("图片格式不支持或像素数量超过 4000 万")
            expected = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}[suffix]
            if picture.format != expected:
                raise ValueError("图片扩展名与实际格式不一致")
            picture.verify()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法验证图片文件") from exc
    return digest, suffix


def thumbnail_data(name, data):
    with Image.open(BytesIO(data)) as original:
        image = ImageOps.exif_transpose(original)
        image.thumbnail((960, 960), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        # Keep lettering sharp on rendered covers and preserve transparent artwork.
        if original.format == 'PNG' or image.has_transparency_data:
            image.save(buffer, format='PNG')
            mime = 'image/png'
        else:
            image.convert('RGB').save(buffer, format='JPEG', quality=92, subsampling=0)
            mime = 'image/jpeg'
    return {'name': name, 'data': base64.b64encode(buffer.getvalue()).decode(), 'mime': mime}
