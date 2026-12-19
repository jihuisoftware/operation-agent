"""Conservative local checks for platform re-encoding, separate from file identity."""
from io import BytesIO
from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat
from .publication_snapshot import asset_bytes


def decode(raw):
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > 16_000_000 or image.format not in {'PNG', 'JPEG', 'WEBP'}:
            raise ValueError('图片格式或像素数量超过核对上限')
        if getattr(image, 'is_animated', False):
            raise ValueError('多帧图片不能按首帧确认')
        return ImageOps.exif_transpose(image).convert('RGBA')


# A thumbnail alone can hide a changed price or a line of small text.
MIN_SIMILARITY = 0.995
MAX_LUMA_ERROR = 72
MAX_LOCAL_LUMA = 18
MAX_LOCAL_COLOR = 36


def _local_errors(left, right):
    delta = ImageChops.difference(left.convert('L'), right.convert('L'))
    window = ImageFilter.BoxBlur(2)
    # Average absolute luminance error before smoothing to avoid cancelling adjacent strokes.
    luma = delta.filter(window).getextrema()[1]
    color = ImageChops.difference(left.filter(window), right.filter(window))
    return {'peak_luma': delta.getextrema()[1], 'local_luma': luma,
            'local_color': max(high for _, high in color.getextrema())}


def compare(original, remote):
    left, right = decode(original), decode(remote)
    exact = left.size == right.size and not ImageChops.difference(left, right).getbbox(alpha_only=False)
    opaque = all(image.getextrema()[3] == (255, 255) for image in (left, right))
    left, right = left.convert('RGB'), right.convert('RGB')
    a, b = left.resize((64, 64)), right.resize((64, 64))
    similarity = 1 - sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / (3 * 255)
    result = {'original_size': list(left.size), 'platform_size': list(right.size), 'pixels_equal': exact,
              'similarity': round(similarity, 4), 'reference_only': True}
    if left.size != right.size or min(left.size) < 256 or not opaque:
        return {**result, 'reason': '尺寸不同、分辨率过低或存在透明区域'}
    if exact:
        return {**result, 'method': 'pixels', 'reference_only': False}
    if similarity < MIN_SIMILARITY or max(ImageStat.Stat(a).stddev) < 8:
        return {**result, 'reason': '整体差异偏大或可识别细节不足'}
    errors = _local_errors(left, right)
    if (errors['peak_luma'] > MAX_LUMA_ERROR or errors['local_luma'] > MAX_LOCAL_LUMA
            or errors['local_color'] > MAX_LOCAL_COLOR):
        return {**result, **errors, 'reason': '局部亮度或颜色差异过大'}
    return {**result, **errors, 'method': 'visual', 'reference_only': False}


def reference(asset, raw, store=None):
    try:
        return compare(asset_bytes(asset, store), raw)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        return {'reference_only': True, 'error': type(exc).__name__}


def thumbnail(raw):
    import base64
    image = decode(raw)
    image.thumbnail((640, 640))
    buffer = BytesIO()
    image.convert('RGB').save(buffer, format='JPEG', quality=80)
    return 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode()
