"""Render a single cover from a validated background. All layout coordinates are pixels."""
from PIL import Image, ImageDraw, ImageFont, ImageOps


def text_block(draw, text, path, face, maximum, box_height):
    for size in range(maximum, 15, -2):
        font = ImageFont.truetype(str(path), size, index=face)
        lines = ['']
        for char in text:
            if char == '\n':
                lines.append('')
            elif lines[-1] and draw.textlength(lines[-1] + char, font=font) > 940:
                lines.append(char)
            else:
                lines[-1] += char
        value = '\n'.join(lines)
        bounds = draw.multiline_textbbox((0, 0), value, font=font, spacing=8)
        if bounds[2] - bounds[0] <= 944 and bounds[3] - bounds[1] <= box_height:
            return value, font
    raise ValueError('封面文字过长，请缩短后重新排版')


def compose(folder, spec):
    with Image.open(folder / 'input') as picture:
        image = ImageOps.fit(ImageOps.exif_transpose(picture).convert('RGB'), (1080, 1440),
                             centering=(spec['x'], spec['y']))
    design = spec['design']
    if design['template'] in ('cartoon', 'xiaohongshu') or design.get('keywords'):
        from .cover_renderer import render
        from .cover_variants import cover_font
        from io import BytesIO
        # Keep the chosen template intact as a framed card, leaving the photograph visible.
        from .cover_typography import validate_title_area
        raw, layout = render(design, cover_font(design) or spec['font_path'])
        validate_title_area(layout)
        with Image.open(BytesIO(raw)) as card:
            tile = ImageOps.expand(card.resize((594, 792), Image.Resampling.LANCZOS), border=8, fill='white')
        y = 48 if spec.get('panel') == 'top' else image.height - tile.height - 48
        image.paste(tile, (48, y))
        image.save(folder / 'cover.jpg', quality=92)
        return
    path = spec['font_path']
    panel = Image.new('RGBA', image.size)
    draw = ImageDraw.Draw(panel)
    offset = -920 if spec.get('panel') == 'top' else 0
    draw.rectangle((0, 920 + offset, 1080, 1440 + offset), fill=(12, 18, 26, 200))
    for text, top, size, height in ((spec['title'], 972, 86, 248), (spec['subtitle'], 1272, 46, 112)):
        if text:
            value, font = text_block(draw, text, path, spec['font_face'], size, height)
            position = (64, top + offset)
            left, upper, right, lower = draw.multiline_textbbox(position,value,font=font,spacing=8)
            if left < 32 or right > image.width-32 or upper < 24 or lower > image.height-24:
                raise ValueError("文字过于靠近封面边缘，请缩短文案或调整版式")
            draw.multiline_text(position, value, font=font, fill='white', spacing=8)
    image.paste(panel, mask=panel.getchannel('A'))
    image.save(folder / 'cover.jpg', quality=92)
