from shutil import copyfile

import pytest
from PIL import ImageFont

from hermes_platform import fonts


@pytest.mark.platforms('linux')
def test_linux_indexes_user_fonts_under_xdg_data_home(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    installed = tmp_path / 'fonts' / 'local' / 'example.ttf'
    installed.parent.mkdir(parents=True)
    installed.write_bytes(ImageFont.load_default(size=24).font_bytes)
    # Inspect this environment's directories without caching the temporary path.
    assert installed in fonts._installed_posix_fonts.__wrapped__()


@pytest.mark.platforms('macos', 'windows')
def test_installed_font_priority_and_unknown_family(tmp_path, monkeypatch):
    nested = tmp_path / 'fonts' / 'local'
    nested.mkdir(parents=True)
    unknown = nested / 'custom-family.ttc'
    preferred = nested / 'NotoSansCJK-Regular.ttc'
    corrupt = nested / 'broken.otf'
    copyfile(fonts.chinese_font(), unknown)
    copyfile(unknown, preferred)
    corrupt.write_bytes(b'broken')
    (nested / 'a-latin.ttf').write_bytes(ImageFont.load_default(size=24).font_bytes)
    monkeypatch.setattr(fonts, '_installed_posix_fonts', lambda: fonts._font_files([tmp_path]))

    assert fonts._posix_font([corrupt], fonts._SANS_FALLBACKS, allow_other=True) == preferred
    preferred.unlink()
    assert fonts._posix_font([], fonts._SANS_FALLBACKS, allow_other=True) == unknown
    assert fonts._posix_font([], fonts._SERIF_FALLBACKS) is None
    unknown.unlink()
    assert fonts._posix_font([], fonts._SANS_FALLBACKS, allow_other=True) is None
