"""Read a single public article from markup without running scripts or loading subresources."""
from html.parser import HTMLParser
import json
import re

from ..collection_validation import document

VOID = set("area base br col embed hr img input link meta param source track wbr".split())
EXCLUDE = set("script noscript style svg template nav aside footer form button iframe dialog canvas video".split())
BREAK = set("p li ul ol h1 h2 h3 h4 h5 h6 blockquote pre article section br hr div tr main figure".split())
BODY = re.compile(
    r"(?:^|\s)(?:js_content|rich_media_content|detail-desc|note-desc|weibo-text|wb_text|richcontent-inner|"
    r"post-richtextcontainer|ztext|articlebody|article_content|article-content|article-body|post-content|post-body|"
    r"entry-content|entry-body|post_text|post-text|articletext|blog-content|markdown-body|rich-text|"
    r"articlecontent|articledetailcontent|read-content|text-content|postmessage_\d+)(?:$|\s)", re.IGNORECASE)
NOISE = re.compile(
    r"(?:^|[\s_-])(?:comments?|replies|reply|recommend\w*|related|footer|navbar|sidebar|share(?:bar)?|"
    r"social|toolbar|breadcrumb|ad(?:s|vert\w*)?|copyright|author(?:info)?|action-bar|pagination|"
    r"post-meta|menu|login|captcha|paywall)(?:$|[\s_-])", re.IGNORECASE)
HEADING = re.compile(r"(?:^|\s)(?:activity-name|detail-title|article-title|post-title|entry-title|rich_media_title|"
                     r"post-titleform|articletitle|headline)(?:$|\s)", re.IGNORECASE)
GATE = re.compile(r"访问受限|笔记暂时无法|页面不存在|^(?:安全验证|登录|访问验证|验证码|微信公众平台登录)$|"
                  r"打开.?app.?查看|需要开启.?javascript|enable javascript|just a moment|"
                  r"403 forbidden|登录后查看|登录后阅读全文|内容已删除|内容无法访问|环境异常|请在微信客户端打开", re.IGNORECASE)
INCOMPLETE = "网页未提供可核实的完整正文，可能需要登录或在浏览器中加载。可以改用粘贴文章。"


def clean(raw):
    lines = (re.sub(r"[ \t\xa0]+", " ", s).strip() for s in raw.replace("\u200b", "").splitlines())
    return "\n".join(line for line in lines if line)


def checked(title, body):
    body = clean(body)
    title = " ".join(title.split())
    if title and body.startswith(title + "\n"):
        body = body[len(title):].lstrip()
    _, reason = document({"text": body})
    if reason or body == title or GATE.search(title) or (len(body) < 600 and GATE.search(body)):
        raise ValueError(INCOMPLETE)
    if re.search(r"(?:展开全文|登录后查看全文|付费后阅读|点击查看全文|show more)\s*$", body, re.IGNORECASE):
        raise ValueError(INCOMPLETE)
    if re.search(r"[\x00\ud800-\udfff]", title + body):
        raise ValueError(INCOMPLETE)
    if len(body) > 50000:
        raise ValueError("正文过长，请复制需要的段落到「粘贴文章」")
    return (title or body.splitlines()[0][:40])[:200], body


def structured(raw):
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    work = [value]
    found = []
    while work:
        row = work.pop()
        if isinstance(row, list):
            work.extend(row)
            continue
        if not isinstance(row, dict):
            continue
        work.extend([row.get("@graph"), row.get("mainEntity")])
        types = row.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if not isinstance(types, list) or not any(
            t in ("Article", "NewsArticle", "BlogPosting", "SocialMediaPosting", "DiscussionForumPosting", "Answer")
            for t in types
        ):
            continue
        if str(row.get("isAccessibleForFree", True)).lower() == "false":
            raise ValueError("网页标为付费内容，请直接粘贴有权使用的正文")
        title = row.get("headline") or row.get("name") or ""
        body = row.get("articleBody") or row.get("text")
        if isinstance(body, str) and body.strip() and isinstance(title, str) and not re.search(r"<[a-zA-Z/]", body):
            found.append((title, clean(body)))
    return found


def priority(tag, attrs, names):
    if attrs.get("itemprop", "").casefold() == "articlebody" or BODY.search(names):
        return 3
    if tag == "article" or attrs.get("role") == "article":
        return 2
    if tag == "main" or attrs.get("role") == "main":
        return 1
    return 0


class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []
        self.regions = []
        self.titles = {}
        self.heading = []
        self.schema = []
        self.paragraphs = []

    def handle_starttag(self, tag, attributes):
        attrs = {k: v or "" for k, v in attributes}
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key in ("og:title", "twitter:title"):
                self.titles.setdefault(2, attrs.get("content", ""))
        if tag == "br":
            self.parts.append("\n")
        if tag in VOID:
            return
        if len(self.stack) >= 240:
            raise ValueError("网页嵌套过深，请直接粘贴文章")
        if tag in BREAK:
            self.parts.append("\n")
        names = " ".join((attrs.get("id", ""), attrs.get("class", ""), attrs.get("itemprop", "")))
        parent = self.stack[-1][1] if self.stack else "text"
        mode = self.mode(tag, attrs, names, parent)
        self.stack.append((tag, mode, len(self.parts), priority(tag, attrs, names)))

    @staticmethod
    def mode(tag, attrs, names, parent):
        if parent == "skip":
            return "skip"
        if tag == "script" and attrs.get("type", "").lower().split(";")[0] == "application/ld+json":
            return "schema"
        if tag in EXCLUDE or attrs.get("role") in ("navigation", "dialog", "banner", "complementary"):
            return "skip"
        if "hidden" in attrs or attrs.get("aria-hidden") == "true" or NOISE.search(names):
            return "skip"
        if re.search(r"display\s*:\s*none", attrs.get("style", ""), re.IGNORECASE):
            return "skip"
        if tag == "title":
            return "page"
        if tag == "h1" or HEADING.search(names):
            return "heading"
        if tag == "header":
            return "header"
        return parent

    def handle_data(self, data):
        mode = self.stack[-1][1] if self.stack else "text"
        if mode == "schema":
            self.schema.extend(structured(data))
        elif mode == "text":
            self.parts.append(data if data.strip() else " ")
        elif mode in ("heading", "page"):
            self.heading.append(data)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for pos in range(len(self.stack)-1, -1, -1):
            if self.stack[pos][0] == tag:
                while len(self.stack) > pos:
                    self.finish()
                break

    def finish(self):
        tag, mode, start, rank = self.stack.pop()
        if mode in ("heading", "page") and (not self.stack or self.stack[-1][1] != mode):
            heading = "".join(self.heading).strip()
            if heading:
                self.titles.setdefault(3 if mode == "heading" else 1, heading)
            self.heading.clear()
        if mode == "text" and rank and len(self.parts) > start:
            self.regions.append((rank, start, len(self.parts)))
        if mode == "text" and tag == "p" and len(self.parts) > start and not any(
            entry[0] == "p" for entry in self.stack
        ):
            self.paragraphs.append((start, len(self.parts)))
        if tag in BREAK:
            self.parts.append("\n")

    def text(self):
        while self.stack:
            self.finish()
        title = next((self.titles[k] for k in (3, 2, 1) if self.titles.get(k)), "")
        schemas = list(dict.fromkeys(self.schema))
        if len(schemas) > 1:
            raise ValueError("链接包含多篇内容，请复制单篇帖子或文章的详情链接")
        if self.regions:
            rank = max(row[0] for row in self.regions)
            areas = sorted(((a, b) for r, a, b in self.regions if r == rank), key=lambda row: (row[0], -row[1]))
            start, stop = areas[0]
            if any(other >= stop for other, _ in areas[1:]):
                raise ValueError("链接包含多篇内容，请复制单篇帖子或文章的详情链接")
            body = clean("".join(self.parts[start:stop]))
            if rank > 1 and body:
                name = title or (schemas[0][0] if schemas else "")
                return checked(name, body)
            if not schemas and (self.paragraphs or len(body) >= 100):
                return checked(title, body)
        if schemas:
            name, body = schemas[0]
            return checked(name or title, body)
        if title and self.paragraphs:
            body = "\n".join("".join(self.parts[a:b]) for a, b in self.paragraphs)
            if len(body.strip()) >= 30:
                return checked(title, body)
        raise ValueError(INCOMPLETE)


def extract(raw):
    parser = Article()
    try:
        parser.feed(raw)
        parser.close()
    except AssertionError as exc:
        raise ValueError(INCOMPLETE) from exc
    return parser.text()
