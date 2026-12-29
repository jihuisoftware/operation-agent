"""Bounded cover copy and design choices; optional model output never breaks a draft."""
import re
import unicodedata

from . import cover_cartoon_catalog

RENDER_VERSION = 6
TEMPLATES = {'editorial': '编辑精选', 'comparison': '对比卡片', 'checklist': '清单要点', 'spotlight': '醒目标题', 'xiaohongshu': '小红书版', 'cartoon': '卡通波点'}
SOCIAL_STYLES = {'basic': '基础', 'soft': '柔和', 'print': '印刷', 'doodle': '涂鸦', 'handwriting': '手写'}
PALETTES = {
    'pink': {'name': '草莓粉', 'paper': '#fff5f9', 'ink': '#241722', 'accent': '#ee418f', 'soft': '#f9dce8', 'dark': '#4c1835', 'bright': '#ffa3ce'},
    'lime': {'name': '荧光黄', 'paper': '#fcfcfa', 'ink': '#181915', 'accent': '#c9f527', 'soft': '#edf7b9', 'dark': '#272b17', 'bright': '#e6ff84'},
    'blue': {'name': '深海蓝', 'paper': '#edf2f7', 'ink': '#12283f', 'accent': '#196cbe', 'soft': '#d8e6f5', 'dark': '#12283f', 'bright': '#a5d6ff'},
    'mint': {'name': '薄荷绿', 'paper': '#edf4ee', 'ink': '#173b35', 'accent': '#267a63', 'soft': '#d5e7d7', 'dark': '#173b35', 'bright': '#b7e3be'},
    'sand': {'name': '暖砂橙', 'paper': '#f6f1e7', 'ink': '#342d28', 'accent': '#b8492d', 'soft': '#eadbc7', 'dark': '#342d28', 'bright': '#f5bd8b'},
    'plum': {'name': '雾紫色', 'paper': '#f2eef6', 'ink': '#352541', 'accent': '#8051a1', 'soft': '#e4d9ee', 'dark': '#352541', 'bright': '#d9b9f1'},
}
LIMITS = {'title': 36, 'subtitle': 60, 'eyebrow': 12, 'keyword': 12}


def options():
    return {'templates': [{'id': key, 'label': value} for key, value in TEMPLATES.items()],
            'cartoon_characters': cover_cartoon_catalog.character_options(),
            'social_styles': [{'id': key, 'label': value} for key, value in SOCIAL_STYLES.items()],
            'palettes': [{'id': key, 'label': value['name'], 'color': value['accent']} for key, value in PALETTES.items()],
            'limits': LIMITS, 'keyword_capacity': {'checklist': 6, 'default': 3}, 'renderer_version': RENDER_VERSION}


def text(value):
    if not isinstance(value, str):
        return ''
    clean = ''.join(c for c in value if c == '\n' or not unicodedata.category(c).startswith('C'))
    return re.sub(r'[^\S\n]+', ' ', clean).strip()


def normalized(value, article_title, *, strict=False):
    article_title = text(article_title)
    value = value if isinstance(value, dict) else {}
    result = {}
    for key in ('title', 'subtitle', 'eyebrow'):
        default = article_title if key == 'title' else ''
        content = text(value.get(key, default))
        if key == 'eyebrow' and content == '主题分享':
            content = ''
        if key == 'title' and not content:
            content = text(article_title)
        if strict and (len(content) > LIMITS[key] or (key == 'title' and not content)):
            raise ValueError(f'封面{key}需填写有效文字，最多 {LIMITS[key]} 字')
        result[key] = content[:LIMITS[key]]
    words = value.get('keywords', [])
    if not isinstance(words, list):
        words = re.split(r'[,，、]', words) if isinstance(words, str) else []
    words = [text(word).replace('\n', ' ') for word in words if text(word)]
    style = layout(value, article_title, strict=strict)
    count = 6 if style['template'] == 'checklist' else 3
    if len(words) > count or len(set(words)) != len(words) or any(len(word) > LIMITS['keyword'] for word in words):
        raise ValueError(f'当前版式最多展示 {count} 个不同的关键词，每项不超过 12 字')
    return {**result, **style, 'keywords': words}


def layout(value, article_title, *, strict):
    result = {}
    inferred = 'comparison' if '对比' in article_title else 'checklist' if any(word in article_title for word in ('步骤', '清单', '教程', '指南')) else 'editorial'
    for key, choices, default in (('template', TEMPLATES, inferred), ('palette', PALETTES, 'pink' if value.get('template') == 'cartoon' else 'blue'), ('size', ('normal', 'large'), 'normal')):
        chosen = value.get(key, default)
        if not isinstance(chosen, str) or chosen not in choices:
            if strict:
                raise ValueError('封面样式无效：' + key)
            chosen = default
        result[key] = chosen
    if result['template'] == 'cartoon':
        character = value.get('variant', 'kico')
        if not isinstance(character, str) or character not in cover_cartoon_catalog.CHARACTERS:
            if strict:
                raise ValueError('请选择有效的卡通角色')
            character = 'kico'
        result['variant'] = character
    if result['template'] == 'xiaohongshu':
        style = value.get('style', 'basic')
        if not isinstance(style, str) or style not in SOCIAL_STYLES:
            if strict:
                raise ValueError('小红书封面风格无效')
            style = 'basic'
        result['style'] = style
        from .cover_variants import normalize_variant
        result['variant'] = normalize_variant(value, style, strict)
    return result


def variations(spec):
    if spec['template'] == 'cartoon':
        return cover_cartoon_catalog.variations(spec)
    if spec['template'] == 'xiaohongshu':
        from .cover_variants import social_variations
        return social_variations(spec)
    alternatives = ['spotlight', 'checklist', 'editorial', 'comparison']
    templates = [spec['template'], *[key for key in alternatives if key != spec['template']]][:3]
    return [{**spec, 'template': template} for template in templates]
