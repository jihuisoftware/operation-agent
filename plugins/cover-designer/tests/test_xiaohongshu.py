"""Social covers preserve user text and remain deterministic local assets."""
from io import BytesIO

from PIL import Image
import pytest

from hermes_platform.fonts import chinese_font
from cover_designer.cover_design import normalized, variations, SOCIAL_STYLES
from cover_designer.cover_renderer import render


@pytest.mark.parametrize('style', list(SOCIAL_STYLES))
@pytest.mark.parametrize('title', ['荷兰猪真可爱，真的好可爱啊', '有没有女主视角小说推荐', '这是一个用于验证长标题在小红书风格封面中能够完整排版而不被裁切的测试'])
def test_social_styles_keep_complete_title_within_safe_area(style, title):
    spec = normalized({'template': 'xiaohongshu', 'style': style, 'title': title}, '', strict=True)
    raw, layout = render(spec, chinese_font())
    assert Image.open(BytesIO(raw)).size == (1080, 1440)
    assert ''.join(layout['title']['lines']) == title
    x, y, w, h = layout['title']['box']
    assert x >= 0 and y >= 0 and x + w <= 1080 and y + h <= 1440
    assert layout['title']['used_height'] <= h
    assert render(spec, chinese_font())[0] == raw
    variants = variations(spec)
    assert variants[0] == spec
    assert all(item['template'] == 'xiaohongshu' and item['title'] == title for item in variants)
    assert len({(item['style'], item['variant']) for item in variants}) == 3


def test_invalid_social_style_is_rejected():
    with pytest.raises(ValueError, match='风格'):
        normalized({'template': 'xiaohongshu', 'style': 'unknown'}, '标题', strict=True)


@pytest.mark.parametrize('parts', [('十款冷门独立游戏，', '五款没官方中文'), ('封面好看≠游戏好，', '划走也不冤')])
def test_social_title_preserves_short_clauses_across_redesigns(parts):
    for style, variant in [('soft', 'frame'), ('print', 'collage'), ('basic', 'quotation')]:
        spec = normalized({'template': 'xiaohongshu', 'style': style, 'variant': variant},
                          ''.join(parts), strict=True)
        _, layout = render(spec, chinese_font())
        assert layout['title']['lines'] == list(parts)


@pytest.mark.parametrize('style', ['basic', 'soft'])
def test_quotation_title_centers_the_group_and_preserves_list_items(style):
    from cover_designer.cover_typography import font_at

    title = '荷兰猪第一周：脚垫·笼位·温度通风'
    spec = normalized({'template': 'xiaohongshu', 'style': style}, title)
    _, layout = render(spec, chinese_font())
    block = layout['title']
    lines = block['lines']
    assert ''.join(lines) == title
    assert all(any(word in line for line in lines) for word in ('第一周', '脚垫', '笼位', '温度通风'))
    font = font_at(chinese_font(), block['font_size'])
    longest = max(font.getlength(line) for line in lines)
    assert abs(block['box'][0] + longest / 2 - layout['width'] / 2) <= 1
