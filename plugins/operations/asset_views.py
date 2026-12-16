"""Small in-app previews; original authorized assets remain unchanged."""
import base64
from io import BytesIO

from PIL import Image, ImageOps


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
