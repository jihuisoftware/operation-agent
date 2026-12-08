"""System and per-user Windows fonts are searched without relying on the drive letter."""
from shutil import copyfile

import pytest

from hermes_platform import fonts
from hermes_platform.fonts import windows_font_candidates, chinese_font, chinese_font_index


def test_windows_font_candidates_respect_selected_directories(tmp_path):
    system = tmp_path / '系统字体'
    user = tmp_path / 'User Fonts'
    candidates = windows_font_candidates(system, user)
    assert system / 'msyh.ttc' in candidates
    assert user / 'NotoSansCJKsc-Regular.otf' in candidates
    assert all(path.parent in (system, user) for path in candidates)


@pytest.mark.platforms('macos', 'windows')
def test_unnamed_cjk_font_is_used_only_after_preferred_fonts(tmp_path):
    system = tmp_path / '系统字体'
    system.mkdir()
    user = tmp_path / 'User Fonts'
    user.mkdir()
    other = system / 'another-family.ttc'
    copyfile(chinese_font(), other)
    (system / 'msyh.ttc').write_bytes(b'invalid font')
    assert fonts.find_windows_chinese_font(system, user) == other

    preferred = user / 'NotoSansSC-VF.ttf'
    copyfile(other, preferred)
    assert fonts.find_windows_chinese_font(system, user) == preferred


def test_fallback_skips_latin_and_invalid_fonts(tmp_path):
    from PIL import ImageFont

    latin = ImageFont.load_default(size=24)
    (tmp_path / 'latin.ttf').write_bytes(latin.font_bytes)
    (tmp_path / 'broken.otf').write_bytes(b'not a font')
    assert fonts.find_windows_chinese_font(tmp_path, tmp_path / 'missing') is None


@pytest.mark.platforms('windows')
def test_native_windows_chinese_cover_font_can_be_loaded():
    from PIL import ImageFont
    selected = chinese_font()
    assert selected is not None, 'Windows test host needs the Simplified Chinese font pack'
    face = ImageFont.truetype(str(selected), 40, index=chinese_font_index(selected))
    assert face.getlength('营运智能体') > 0
