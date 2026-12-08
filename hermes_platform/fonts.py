"""Read-only lookup of an installed CJK font for local document rendering."""
from pathlib import Path
from functools import lru_cache
import os


_WINDOWS_SANS = (
    'msyh.ttc', 'msyhbd.ttc', 'msyh.ttf', 'simhei.ttf', 'Deng.ttf', 'Dengb.ttf',
    'NotoSansSC-VF.ttf', 'NotoSansCJKsc-Regular.otf', 'NotoSansCJK-Regular.ttc',
    'SourceHanSansSC-Regular.otf', 'SourceHanSansCN-Regular.otf',
    'msyhl.ttc', 'Dengl.ttf', 'simsun.ttc', 'msjh.ttc', 'msjhbd.ttc', 'msjhl.ttc',
)
_WINDOWS_KAI = ('simkai.ttf', 'STKAITI.TTF', 'KaiU.ttf')
_WINDOWS_SERIF = (
    'simsun.ttc', 'STSONG.TTF', 'NotoSerifSC-VF.ttf', 'NotoSerifCJKsc-Regular.otf',
    'NotoSerifCJK-Regular.ttc', 'SourceHanSerifSC-Regular.otf', 'SourceHanSerifCN-Regular.otf',
    'simfang.ttf', 'STFANGSO.TTF', 'mingliu.ttc',
)

_FONT_SUFFIXES = {'.ttf', '.ttc', '.otf', '.otc'}
_SANS_FALLBACKS = ('NotoSansCJK-Regular.ttc', 'NotoSansCJKsc-Regular.otf', 'NotoSansSC-VF.ttf',
                   'SourceHanSansSC-Regular.otf', 'SourceHanSansCN-Regular.otf',
                   'wqy-microhei.ttc', 'wqy-zenhei.ttc')
_KAI_FALLBACKS = ('STKaiti.ttc', 'Kaiti.ttc', 'ukai.ttc', 'gkai00mp.ttf')
_SERIF_FALLBACKS = ('Songti.ttc', 'NotoSerifCJK-Regular.ttc', 'NotoSerifCJKsc-Regular.otf',
                    'SourceHanSerifSC-Regular.otf', 'NotoSerifSC-VF.ttf', 'uming.ttc', 'gbsn00lp.ttf')


def _font_files(roots):
    return tuple(path for root in dict.fromkeys(roots) for path in sorted(root.rglob('*'))
                 if path.suffix.lower() in _FONT_SUFFIXES and path.is_file())


@lru_cache(maxsize=1)
def _installed_posix_fonts():
    from hermes_platform.host.facts import os_family
    home = Path.home()
    if os_family() == 'darwin':
        assets = Path('/System/Library/AssetsV2')
        roots = [Path('/System/Library/Fonts'), Path('/Library/Fonts'), home / 'Library/Fonts',
                 *sorted(assets.glob('com_apple_MobileAsset_Font*'))]
    else:
        data_home = Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share')
        data_dirs = os.environ.get('XDG_DATA_DIRS', '').split(':')
        roots = [data_home / 'fonts', home / '.fonts', *(Path(d) / 'fonts' for d in data_dirs if Path(d).is_absolute()),
                 Path('/usr/local/share/fonts'), Path('/usr/share/fonts')]
    return _font_files(roots)


def _posix_font(candidates, preferred_names, *, allow_other=False):
    for path in map(Path, candidates):
        if path.is_file() and _renders_chinese(path):
            return path
    ranks = {name.casefold(): rank for rank, name in enumerate(preferred_names)}
    for path in sorted(_installed_posix_fonts(), key=lambda p: ranks.get(p.name.casefold(), len(ranks))):
        if not allow_other and path.name.casefold() not in ranks:
            break
        if _renders_chinese(path):
            return path
    return None


@lru_cache(maxsize=1)
def chinese_font():
    from hermes_platform.host.facts import os_family
    if os_family() == 'win32':
        return find_windows_chinese_font()
    system_assets = Path('/System/Library/AssetsV2')
    installed = sorted(system_assets.glob('com_apple_MobileAsset_Font*/**/PingFang*.ttc'))
    candidates = (
        '/System/Library/Fonts/PingFang.ttc',
        *installed,
        '/System/Library/Fonts/STHeiti Medium.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    )
    return _posix_font(candidates, _SANS_FALLBACKS, allow_other=True)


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
    names = names or _WINDOWS_SANS
    return tuple(Path(directory) / name for directory in (system_directory, user_directory) if directory
                 for name in names)


def find_windows_chinese_font(system_directory=None, user_directory=None):
    candidates = windows_font_candidates(system_directory, user_directory)
    for path in candidates:
        if path.is_file() and _renders_chinese(path):
            return path

    for directory in dict.fromkeys(path.parent for path in candidates):
        for path in sorted(directory.glob('*')):
            if path.suffix.lower() in _FONT_SUFFIXES and path.is_file():
                if _renders_chinese(path):
                    return path
    return None


def _renders_chinese(path):
    from PIL import ImageFont

    try:
        # truetype(path) retries by basename in the system fonts directory on failure.
        # Probe this exact file so a broken user font cannot borrow a valid system face.
        face = ImageFont.FreeTypeFont(str(path), 24, index=chinese_font_index(path))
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
    if os_family() == 'win32':
        return _windows_style_font(_WINDOWS_KAI)
    candidates = (
        Path('/System/Library/Fonts/Supplemental/Kaiti.ttc'),
        Path('/System/Library/Fonts/STKaiti.ttc'),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/Hannotate.ttc')),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/Kaiti.ttc')),
        Path('/usr/share/fonts/truetype/arphic/ukai.ttc'),
    )
    return _posix_font(candidates, _KAI_FALLBACKS) or chinese_font()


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
    if os_family() == 'win32':
        return _windows_style_font(_WINDOWS_SERIF)
    candidates = (
        Path('/System/Library/Fonts/Supplemental/Songti.ttc'),
        *sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/**/SimSong.ttc')),
        Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'),
    )
    return _posix_font(candidates, _SERIF_FALLBACKS) or chinese_font()


def _windows_style_font(names):
    return next((path for path in windows_font_candidates(names=names)
                 if path.is_file() and _renders_chinese(path)), None) or chinese_font()
