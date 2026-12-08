"""Read-only lookup of an installed CJK font for local document rendering."""
from pathlib import Path
from functools import lru_cache


@lru_cache(maxsize=1)
def chinese_font():
    from hermes_platform.host.facts import os_family
    if os_family() == 'windows':
        return find_windows_chinese_font()
    system_assets = Path('/System/Library/AssetsV2')
    installed = sorted(system_assets.glob('com_apple_MobileAsset_Font*/**/PingFang*.ttc'))
    candidates = (
        '/System/Library/Fonts/PingFang.ttc',
        *installed,
        '/System/Library/Fonts/STHeiti Medium.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    )
    return next((Path(path) for path in candidates if Path(path).is_file()), None)


def windows_font_candidates(system_directory=None, user_directory=None, *, names=None):
    """Resolve native Windows fonts; explicit directories support isolated lookup tests."""
    if system_directory is None:
        import ctypes
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetWindowsDirectoryW(buffer, len(buffer))
        if not 0 < length < len(buffer):
            raise OSError('无法定位 Windows 系统字体目录')
        system_directory = Path(buffer.value) / 'Fonts'
    if user_directory is None:
        from os import environ
        local = environ.get('LOCALAPPDATA')
        user_directory = Path(local) / 'Microsoft/Windows/Fonts' if local else None
    names = names or ('msyh.ttc', 'msyhbd.ttc', 'simhei.ttf', 'simsun.ttc', 'NotoSansCJKsc-Regular.otf')
    return tuple(Path(directory) / name for directory in (system_directory, user_directory) if directory
                 for name in names)


def find_windows_chinese_font(system_directory=None, user_directory=None):
    candidates = windows_font_candidates(system_directory, user_directory)
    for path in candidates:
        if path.is_file():
            return path

    for directory in dict.fromkeys(path.parent for path in candidates):
        for path in sorted(directory.glob('*')):
            if path.suffix.lower() in {'.ttf', '.ttc', '.otf', '.otc'} and path.is_file():
                if _renders_chinese(path):
                    return path
    return None


def _renders_chinese(path):
    from PIL import ImageFont

    try:
        face = ImageFont.truetype(str(path), 24, index=chinese_font_index(path))
        # Missing characters can render as a visible box even in a Latin-only font.
        missing = bytes(face.getmask('\u0378'))
        glyphs = [bytes(face.getmask(char)) for char in '中文简图']
    except OSError:
        return False
    return all(any(glyph) and glyph != missing for glyph in glyphs) and len(set(glyphs)) == len(glyphs)


@lru_cache(maxsize=1)
def chinese_handwriting_font():
    """Use installed handwriting/Kai faces, falling back to the standard CJK font."""
    from hermes_platform.host.facts import os_family
    candidates = windows_font_candidates(names=('simkai.ttf', 'STKAITI.TTF')) if os_family() == 'windows' else (
        Path('/System/Library/Fonts/Supplemental/Kaiti.ttc'),
        Path('/System/Library/Fonts/STKaiti.ttc'),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/Hannotate.ttc')),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/Kaiti.ttc')),
        Path('/usr/share/fonts/truetype/arphic/ukai.ttc'),
    )
    return next((path for path in candidates if path.is_file()), None) or chinese_font()


@lru_cache(maxsize=8)
def chinese_font_index(path):
    """Prefer the Simplified Chinese face within an installed font collection."""
    from PIL import ImageFont
    choices = []
    for index in range(16):
        try:
            family, style = ImageFont.truetype(str(path), 16, index=index).getname()
        except OSError:
            break
        priority = (10 if ' SC' in family or family.endswith('SC') else 0) + (2 if style in {'Medium', 'Semibold', 'Bold'} else 0)
        choices.append((priority, -index, index))
    return max(choices)[2] if choices else 0


@lru_cache(maxsize=1)
def chinese_serif_font():
    """Installed Song/Ming face for print-style Chinese typography."""
    from hermes_platform.host.facts import os_family
    candidates = windows_font_candidates(names=('simsun.ttc', 'STSONG.TTF')) if os_family() == 'windows' else (
        Path('/System/Library/Fonts/Supplemental/Songti.ttc'),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/SimSong.ttc')),
        Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'),
    )
    return next((path for path in candidates if path.is_file()), None) or chinese_font()
