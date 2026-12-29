"""A pasted article is a preview, not a saved source or a browser write."""
import httpx
import pytest
from fastapi.testclient import TestClient

from plugins.operations.training import book
from tests.plugins import test_operations_training as training

room = training.room


def preview(store, link):
    state = book.catalog(store, "xiaohongshu")
    return {"platform": state["platform"], "scope": state["scope"], "stamp": state["stamp"], "url": link}


def transport(monkeypatch, respond):
    from tools import url_safety
    monkeypatch.setattr(url_safety, "is_safe_url", lambda url: httpx.URL(url).host in {
        "post.example", "news.example", "xhslink.com", "www.xiaohongshu.com", "mp.weixin.qq.com"})
    monkeypatch.setattr(url_safety, "create_ssrf_safe_client",
                        lambda **options: httpx.Client(transport=httpx.MockTransport(respond), **options))


def test_link_preview_is_authenticated_and_needs_confirmation(room, monkeypatch):
    from hermes_cli import web_server
    store, calls = room
    requests = []

    def respond(request):
        requests.append(request)
        assert not request.headers.get("cookie")
        if request.url.host == "post.example":
            return httpx.Response(302, headers={"Location": "https://news.example/story",
                                                "Set-Cookie": "test=hidden"})
        return httpx.Response(200, text="""
        <title>网页标题 | 站点</title><nav>首页</nav><article><h1>清晨的花园</h1>
        <p>阳光落在窗台上，薄荷长出了新叶。</p><p>我给它换了一个<strong>蓝色</strong>花盆。</p>
        <section class="comments"><p>评论内容</p></section><aside>相关推荐</aside>
        <script>document.body.innerText='伪造内容'</script></article><footer>版权说明</footer>""",
                              headers={"content-type": "text/html;charset=utf-8"})

    transport(monkeypatch, respond)
    endpoint = "/api/plugins/operations/writing-training/link"
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    body = preview(store, "https://post.example/p/abc?utm_source=feed")
    with TestClient(web_server.app) as client:
        assert client.post(endpoint, params=scope, json=body).status_code == 401
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.post(endpoint, params=scope, json={**body, "scope": "other"}).status_code == 409
        assert not requests
        reply = client.post(endpoint, params=scope, json=body)
        assert reply.status_code == 200, reply.text
        data = reply.json()
        assert data["title"] == "清晨的花园"
        assert data["body"] == "阳光落在窗台上，薄荷长出了新叶。\n我给它换了一个蓝色花盆。"
        assert data["site"] == "news.example" and "伪造" not in str(data)
    assert len(requests) == 2 and not calls
    assert not store.objects("source") and not store.objects("content") and not store.objects("writing_draft")
    assert not book.catalog(store, "xiaohongshu")["library"]


def test_public_link_validation_before_each_request(room, monkeypatch):
    from plugins.operations.training import links
    store, _ = room
    seen = []

    def respond(request):
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})

    transport(monkeypatch, respond)
    for value in ("file:///tmp/file", "http://127.0.0.1/", "https://user:secret@news.example/",
                  "https://news.example/?access_token=secret", "javascript:alert(1)"):
        with pytest.raises(ValueError):
            links.preview(store, preview(store, value))
    assert not seen
    with pytest.raises(ValueError):
        links.preview(store, preview(store, "https://news.example/start"))
    assert seen == ["news.example"]


@pytest.mark.parametrize("source,title,text", [
    ('<h1 id="activity-name">荷兰猪日记</h1><div id="js_content" style="visibility:hidden">'
     '<section>傍晚的声音</section><p>今天下雨。<br>又下了整晚。</p></div>', "荷兰猪日记", "傍晚的声音\n今天下雨。\n又下了整晚。"),
    ('<div id="detail-title">早餐</div><div id="detail-desc"><span>一杯豆浆</span><br>两个鸡蛋</div>'
     '<div class="comment-item">多少钱？</div>', "早餐", "一杯豆浆\n两个鸡蛋"),
    ('<script type="application/ld+json">{"@graph":[{"@type":"NewsArticle","headline":"简讯",'
     '"articleBody":"平凡的日子也有值得记住的事情。"}]}</script>', "简讯", "平凡的日子也有值得记住的事情。"),
    ('<meta property="og:title" content="动态"><div class="weibo-text">下雨天也要记得带把伞。</div>',
     "动态", "下雨天也要记得带把伞。"),
])
def test_post_and_article_markup(source, title, text):
    from plugins.operations.training.article_text import extract
    assert extract(source) == (title, text)


@pytest.mark.parametrize("markup", [
    '<title>安全验证</title><main>请完成验证</main>',
    '<script type="application/ld+json">{"@type":"Article","isAccessibleForFree":false}</script>'
    '<article>文章开头，还有剩余章节</article>',
    '<meta name="description" content="只有摘要"><div id="root"></div>',
    '<article><p>第一条帖子</p></article><article><p>第二条帖子</p></article>',
    '<div class="article-content">请先登录，扫码登录</div>'
])
def test_blocked_or_ambiguous_pages_are_not_silently_imported(markup):
    from plugins.operations.training.article_text import extract
    with pytest.raises(ValueError):
        extract(markup)


def test_note_retry_matches_link_and_checks_worker_receipt(tmp_path, monkeypatch):
    from plugins.operations import workflow
    from plugins.operations.training import links
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_read_endpoints import configured
    store = configured(Workspaces(tmp_path))
    canonical = "https://www.xiaohongshu.com/explore/" + "a" * 24
    signed = canonical + "?xsec_token=demo"
    requested = []

    def respond(request):
        if request.url.host == "xhslink.com":
            return httpx.Response(302, headers={"location": signed + "&utm_source=share"})
        assert str(request.url) == signed
        return httpx.Response(200, html="<main>请先登录</main>")

    def browser(owner, kind, command):
        requested.append(command)
        assert owner is store and kind == "account"
        assert command == {"readonly_inventory": "xiaohongshu_collection", "operation": "read",
                           "account_id": "me", "url": signed}
        return {"account_id": "me", "url": canonical, "text": "种薄荷的第一天。", "title": "日记"}

    transport(monkeypatch, respond)
    monkeypatch.setattr(workflow, "browser", browser)
    body = preview(store, "https://xhslink.com/a/abcd")
    offer = links.preview(store, body)
    assert offer == {"embedded": canonical} and not requested
    with pytest.raises(ValueError, match="笔记地址已变化"):
        links.preview(store, {**body, "embedded": canonical[:-1] + "b"})
    assert not requested
    assert links.preview(store, {**body, **offer})["body"] == "种薄荷的第一天。"
    assert len(requested) == 1 and not store.objects("source")
    monkeypatch.setattr(workflow, "browser", lambda *args: {"account_id": "other", "text": "别人的笔记"})
    with pytest.raises(ValueError, match="确认账号"):
        links.preview(store, {**body, **offer})
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM collection_read_claims").fetchone()
        assert not db.execute("SELECT 1 FROM leases").fetchone()


def test_preview_stops_on_oversize_or_changed_training(room, monkeypatch):
    from plugins.operations.training import links
    from plugins.operations.writing_drafts import DraftConflict
    store, _ = room
    body = preview(store, "https://news.example/article")
    transport(monkeypatch, lambda request: httpx.Response(200, headers={"content-length": "99999999"}))
    with pytest.raises(ValueError, match="过大"):
        links.preview(store, body)

    def changed(request):
        training.act(store, "library_add", entries=[dict(title="新范文", scene="自动判断", body="新的正文")])
        return httpx.Response(200, html="<article>旧预览</article>")

    transport(monkeypatch, changed)
    with pytest.raises(DraftConflict):
        links.preview(store, body)


def test_embedded_preview_through_real_queue_without_source_or_training(tmp_path, monkeypatch):
    from plugins.operations.training import links
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_read_endpoints import configured, poll
    store = configured(Workspaces(tmp_path))
    note = "https://www.xiaohongshu.com/explore/" + "c" * 24
    transport(monkeypatch, lambda request: httpx.Response(403))
    body = preview(store, note)
    retry = links.preview(store, body)
    enqueue = store.enqueue

    def receive(kind, payload, action_id):
        assert kind == "account" and payload["operation"] == "read" and action_id is None
        key = enqueue(kind, payload, action_id)
        command = poll(store)["command"]
        assert command["id"] == key
        page = {"ready": True, "account_id": "me", "url": note, "title": "花园", "text": "早上给玫瑰浇了水。"}
        with pytest.raises(ValueError):
            store.acknowledge(key, "web", {**page, "url": note[:-1]+"a"}, read_attempt=command["read_attempt"])
        store.acknowledge(key, "web", page, read_attempt=command["read_attempt"])
        return key

    monkeypatch.setattr(store, "enqueue", receive)
    result = links.preview(store, {**body, **retry})
    assert result == {"title": "花园", "body": "早上给玫瑰浇了水。", "site": "www.xiaohongshu.com"}
    assert not store.objects("source") and not store.objects("training_example")
    assert not store.objects("writing_training")


def test_dom_body_beats_schema_teaser_and_preserves_multiline_text(room, monkeypatch):
    from plugins.operations.training import links
    store, _ = room
    markup = ('<meta charset="gb2312"><script type="application/ld+json">'
              '{"@type":"Article","articleBody":"短摘要"}</script>'
              '<article><h1>窗前的<span>绿叶</span></h1><p>先挪了桌子。\n再搬来新花盆。</p></article>')
    transport(monkeypatch, lambda request: httpx.Response(200, content=markup.encode("gbk")))
    assert links.preview(store, preview(store, "https://news.example/article")) == {
        "title": "窗前的绿叶", "body": "先挪了桌子。\n再搬来新花盆。", "site": "news.example"}
