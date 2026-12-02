import pytest
from cover_designer.design_agent import choose_design


@pytest.mark.parametrize(('purpose', 'text_cute', 'image_cute', 'has_image', 'expected'), [
    ('serious', True, True, True, 'comparison'),
    ('daily', False, False, False, 'xiaohongshu'),
    ('recommendation', False, False, False, 'cartoon'),
    ('beauty', False, False, False, 'cartoon'),
    ('lifestyle_bot', False, False, False, 'cartoon'),
    ('daily', True, True, True, 'cartoon'),
    ('daily', True, True, False, 'xiaohongshu'),
])
def test_manuscript_purpose_and_actual_visual_evidence_take_priority_over_old_layout(
        purpose, text_cute, image_cute, has_image, expected):
    choice = dict(purpose=purpose, text_cute=text_cute, image_cute=image_cute,
                  template='comparison', title='本期笔记', palette='mint', reason='本期稿件依据')
    choice.update(formal_basis='analysis', focus_quote='性能分析')
    assert choose_design(choice, '性能分析', has_image)['template'] == expected


def test_photo_keeps_its_crop_and_selected_template(tmp_path):
    from PIL import Image, ImageChops
    from hermes_platform.fonts import chinese_font
    from cover_designer.cover_design import normalized
    from cover_designer.render import compose
    photo = Image.new('RGB', (1080, 1440), '#88aa77')
    photo.save(tmp_path / 'input', format='PNG')
    cards = []
    for template in ('cartoon', 'xiaohongshu'):
        design = normalized({'title': '周末日记', 'template': template}, '')
        compose(tmp_path, {**design, 'design': design, 'font_path': chinese_font(), 'font_face': 0,
                           'x': .5, 'y': .5, 'panel': 'bottom'})
        with Image.open(tmp_path / 'cover.jpg') as cover:
            assert cover.size == (1080, 1440)
            assert max(abs(a-b) for a, b in zip(cover.getpixel((900, 900)), photo.getpixel((900, 900)))) <= 3
            cards.append(cover.crop((56, 592, 650, 1384)))
    assert ImageChops.difference(*cards).getbbox()


def test_design_uses_real_image_with_vision_and_text_alone_without_an_image(tmp_path, monkeypatch):
    import json
    from cover_designer import design_agent, review
    result = json.dumps(dict(template='editorial', palette='pink', title='周末记录', reason='日常可爱分享',
                             purpose='daily', text_cute=True, image_cute=True))
    briefs = []
    def with_image(path, instruction, prompt):
        briefs.append((path.read_bytes(), json.loads(prompt)['brief']))
        return result, {'total_tokens': 10}
    monkeypatch.setattr(review, 'vision_choice', with_image)
    monkeypatch.setattr(design_agent, 'text_choice', lambda prompt: (result, {}))
    brief = {'title': '周末记录', 'body': '可爱的手账'}
    from PIL import Image
    image = tmp_path / 'input.png'
    Image.new('RGB', (50, 50), 'pink').save(image)
    assert design_agent.select(brief)['design']['template'] == 'xiaohongshu'
    assert design_agent.select(brief, image)['design']['template'] == 'cartoon'
    assert briefs == [(image.read_bytes(), brief)]


@pytest.mark.parametrize('subtitle', ['', '我自己填写的副标题'])
def test_agent_cannot_add_or_rewrite_cover_copy_even_on_revision(monkeypatch, subtitle):
    import json
    from cover_designer import design_agent
    brief = {'title': '帮我看看我家孩子长歪了吗', 'subtitle': subtitle,
             'body': '荷兰猪日常实拍', 'review': {'issues': ['建议补充一句导语']}}
    choice = {'purpose': 'daily', 'template': 'xiaohongshu', 'palette': 'sand', 'reason': '生活记录',
              'title': '模型改写了标题', 'subtitle': '帮我看看哪里不对劲', 'eyebrow': '荷兰猪日常',
              'keywords': ['成长日记']}
    monkeypatch.setattr(design_agent, 'text_choice', lambda _: (json.dumps(choice), {}))
    spec = design_agent.select(brief)['design']
    assert (spec['title'], spec['subtitle'], spec['eyebrow'], spec['keywords']) == (brief['title'], subtitle, '', [])


@pytest.mark.parametrize(('template', 'extra'), [('editorial', {}), ('spotlight', {}),
    ('xiaohongshu', {'style': 'print'}), ('xiaohongshu', {'style': 'print', 'variant': 'collage'})])
def test_template_paints_only_supplied_words(monkeypatch, template, extra):
    from PIL import ImageDraw
    from cover_designer.cover_design import normalized
    from cover_designer.cover_renderer import render
    from hermes_platform.fonts import chinese_font
    words = []
    draw_text = ImageDraw.ImageDraw.text
    def capture(draw, xy, text, *args, **kwargs):
        words.append(text)
        return draw_text(draw, xy, text, *args, **kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw, 'text', capture)
    render(normalized({'template': template, **extra}, '日记'), chinese_font())
    assert ''.join(words) == '日记'


@pytest.mark.parametrize(('title', 'body', 'basis', 'quote', 'expected'), [
    ('荷兰猪每天吃什么：先定草，再谈饲料', '我平时先添草，再补饲料。文末提醒观察异常。', 'practical_steps', '先定草，再谈饲料', 'xiaohongshu'),
    ('我家的喂养日常', '先给草架添草。\n\n异常时要及时就医。', 'risk_warning', '异常时要及时就医', 'xiaohongshu'),
    ('模型推理延迟对比', '用同一组输入比较两种模型的推理延迟。', 'analysis', '比较两种模型的推理延迟', 'checklist'),
])
def test_checklist_requires_a_formal_subject_in_the_headline_or_lead(monkeypatch, title, body, basis, quote, expected):
    import json
    from cover_designer import design_agent
    choice = dict(purpose='serious', template='checklist', palette='mint', reason='正文有多个要点',
                  formal_basis=basis, focus_quote=quote)
    monkeypatch.setattr(design_agent, 'text_choice', lambda _: (json.dumps(choice), {}))
    result = design_agent.select({'title': title, 'body': body})
    assert result['design']['template'] == expected
    if expected == 'xiaohongshu':
        assert '日常分享' in result['reason']


def test_repeated_model_design_uses_another_visual_variant_without_changing_copy(monkeypatch):
    import json
    from cover_designer import design_agent
    choice = {'purpose': 'daily', 'template': 'xiaohongshu', 'palette': 'mint', 'reason': '日常',
              'style': 'soft'}
    monkeypatch.setattr(design_agent, 'text_choice', lambda prompt: (json.dumps(choice), {}))
    brief = {'title': '今天的小事', 'avoid_designs': []}
    for _ in range(4):
        design = design_agent.select(brief)['design']
        assert design not in brief['avoid_designs']
        assert design['title'] == brief['title'] and design['template'] == 'xiaohongshu'
        brief['avoid_designs'].append(design)


@pytest.mark.parametrize('decision', ['use_first', 'design_new'])
def test_visual_designer_can_choose_existing_photo_or_separate_cover(tmp_path, monkeypatch, decision):
    import json
    from PIL import Image
    from cover_designer import design_agent, review

    photo = tmp_path / 'article.png'
    Image.new('RGB', (40, 60), 'green').save(photo)
    brief = {'title': '荷兰猪的草架', 'body': '观察吃草时的姿势', 'choose_first_image': True}

    def vision(image, instruction, prompt):
        assert image == photo and json.loads(prompt)['brief'] == brief
        result = {'cover_choice': decision, 'reason': '根据首图的构图判断'}
        if decision == 'design_new':
            result.update(purpose='daily', template='xiaohongshu', palette='mint')
        return json.dumps(result), {'total_tokens': 12}

    monkeypatch.setattr(review, 'vision_choice', vision)
    result = design_agent.select(brief, photo)
    assert result['cover_choice'] == decision and result['usage']['total_tokens'] == 12
    assert ('design' in result) == (decision == 'design_new')
