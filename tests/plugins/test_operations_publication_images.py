"""Compare authorized publication images in order, including local edits hidden by a global score."""
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from plugins.operations import publication_images
from tests.plugins.test_operations_action_lifecycle import setup_store


def cover(year='2026'):
    image = Image.new('RGB', (480, 640), 'white')
    draw = ImageDraw.Draw(image)
    draw.rectangle((35, 48, 447, 308), fill='#294765')
    draw.ellipse((115, 160, 361, 420), fill='#fad994')
    draw.text((50, 480), f'Edition {year}', fill='black', font_size=40)
    return image


def encode(image, fmt='PNG', **options):
    buffer = BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def verify(tmp_path, monkeypatch, originals, remote):
    store, _ = setup_store(tmp_path)
    assets = [store.add_asset(f'{i}.png', raw, True) for i, raw in enumerate(originals)]
    action = {'kind': 'publish', 'account_id': 'me', 'target': 'draft',
              'content': {'title': '图', 'body': '文', 'asset_ids': assets}}
    store.reserve_action(action, 1)
    command = store.claim('desktop')
    files = {f'https://sns.xhscdn.com/{i}': raw for i, raw in enumerate(remote)}
    monkeypatch.setattr(publication_images, 'download', lambda url, **kwargs: files[url])
    return publication_images.verify_images(store, command['id'], 'desktop', list(files))


@pytest.mark.parametrize('fmt,options,method', [
    ('PNG', {'compress_level': 0}, 'pixels'),
    ('JPEG', {'quality': 83}, 'visual'),
    ('WEBP', {'quality': 85}, 'visual'),
])
def test_platform_reencoding_keeps_explicit_match_method_and_original_position(tmp_path, monkeypatch, fmt, options, method):
    image = cover()
    first = encode(image.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
    result = verify(tmp_path, monkeypatch, [first, encode(image)], [first, encode(image, fmt, **options)])
    assert result['state'] == 'matched'
    comparison, = result['comparisons']
    assert comparison['method'] == method and not comparison['reference_only']
    assert comparison['position'] == 2 and comparison['evidence_id']
    assert result['method'] == method and 'SHA-256 一致' not in result['evidence']


def test_global_similarity_cannot_hide_a_changed_digit(tmp_path, monkeypatch):
    image = cover()
    altered = cover('2025')
    result = verify(tmp_path, monkeypatch, [encode(image)], [encode(altered)])
    comparison, = result['comparisons']
    assert comparison['similarity'] > .995
    assert result['state'] == 'incomplete' and comparison['reference_only']
    assert '局部' in comparison['reason']


@pytest.mark.parametrize('case', ['resize', 'alpha', 'animated', 'order', 'duplicate'])
def test_visual_fallback_rejects_ambiguous_or_changed_images(tmp_path, monkeypatch, case):
    image = cover()
    original = encode(image)
    transparent = image.convert('RGBA')
    transparent.putalpha(0)
    alternate = encode(image.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    inputs = {
        'resize': ([original], [encode(image.resize((479, 640)))]),
        'alpha': ([original], [encode(transparent)]),
        'animated': ([original], [encode(image, save_all=True, append_images=[image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)])]),
        'order': ([original, alternate], [alternate, original]),
        'duplicate': ([original, encode(image, compress_level=0)], [original, original]),
    }
    result = verify(tmp_path, monkeypatch, *inputs[case])
    assert result['state'] == 'incomplete'
