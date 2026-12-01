"""Extract image destinations and retain captions when storing article text."""
from html import unescape
from html.parser import HTMLParser
import re

# Extractors commonly emit a clickable Markdown image, sometimes with brackets in its caption.
_LABEL = r'(?:\\.|[^\[\]\\]|\[[^\[\]]*\])*'
_DEST = r'(?:<[^>\n]+>|(?:[^\s()<>]|\([^()\s]*\))+)'
_TARGET = rf'\(\s*({_DEST})(?:\s+["\'][^\n]*?["\'])?\s*\)'
_IMAGE = re.compile(rf'(!\[({_LABEL})\]){_TARGET}')
_LINKED = re.compile(rf'\[({_IMAGE.pattern})\]{_TARGET}')
_ORDINARY = re.compile(rf'\[({_LABEL})\]{_TARGET}')
_REFERENCE = re.compile(rf'!\[({_LABEL})\]\[([^\]\n]*)\]')
_DEFINITION = re.compile(r'(?m)^ {0,3}\[([^\]\n]+)\]:[ \t]*<?([^\s>]+)>?[^\n]*$')
_TAG = re.compile(r"""<(?:img|meta)\b(?:[^>"']|"[^"]*"|'[^']*')*>""", re.IGNORECASE)


class ImageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.caption = ''

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'img':
            self.urls.extend(v for v in (values.get('data-src'), values.get('src')) if v)
            self.caption = values.get('alt') or ''
        if tag == 'meta' and values.get('property', values.get('name')) in {'og:image', 'twitter:image'}:
            self.urls.append(values.get('content'))


def markup(text):
    """Return the text with image pointers removed and their original destinations."""
    urls = []

    def inline(match):
        urls.append(unescape(match.group(3).strip('<>')))
        return match.group(2) or '〔图片〕'

    def linked(match):
        return _IMAGE.sub(inline, match.group(1))

    def tag(match):
        parser = ImageLinks()
        parser.feed(match.group())
        if not parser.urls:
            return match.group()
        urls.extend(parser.urls)
        return parser.caption or '〔图片〕'

    text = _LINKED.sub(linked, text)
    text = _IMAGE.sub(inline, text)
    if '![' in text:
        definitions = {m[1].casefold(): m[2] for m in _DEFINITION.finditer(text)}
        used = set()

        def reference(match):
            name = (match[2] or match[1]).casefold()
            if name not in definitions:
                return match[0]
            urls.append(definitions[name])
            used.add(name)
            return match[1] or '〔图片〕'

        text = _REFERENCE.sub(reference, text)
        text = _DEFINITION.sub(lambda m: '' if m[1].casefold() in used else m[0], text)
    text = _TAG.sub(tag, text)
    if urls:
        destinations = set(urls)
        text = _ORDINARY.sub(lambda m: m[1] if unescape(m[2].strip('<>')) in destinations else m[0], text)
    return text, urls
