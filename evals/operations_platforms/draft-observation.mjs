/** Resume from the draft fixture after explicit release, with a new public reading lease. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

export const manuscript = '春天的茶，先温杯再冲泡。用同一把壶记录水温和冲泡时长。'

export async function publicReader(page, origin) {
  const bundle = await build({
    stdin: {
      contents: "export * from './search-lesson-reader'; export * from './article-reader'",
      resolveDir: fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
    },
    bundle: true,
    write: false,
    minify: true,
    format: 'esm',
    target: 'chrome120'
  })
  const reader = await import(
    'data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64')
  )
  const guest = Object.assign(new EventTarget(), {
    getURL: () => page.url(),
    executeJavaScript: code => page.evaluate(code),
    loadURL: url => page.goto(url)
  })
  const session = { origin, guest, site: '', assertCurrent: () => assert.ok(!page.isClosed()) }
  page.on('framenavigated', () => guest.dispatchEvent(new Event('did-start-navigation')))
  async function verify(service, site) {
    session.site = site
    const { api } = service
    const requests = []
    await page.route('**/*', route => {
      const url = new URL(route.request().url())
      requests.push(url.pathname)
      if (route.request().method() !== 'GET' || url.origin !== origin) return route.abort()
      let content
      if (url.pathname === '/find') {
        const query = url.searchParams.get('q')
        const ids = query === 'tea' ? ['demo', 'a', 'b', 'public'] : [query]
        content = '<ul>' + ids.map(id => '<li><a href="/post/' + id + '">' + id + '</a></li>').join('') + '</ul>'
      } else if (/^\/post\/(demo|a|b|public|fresh-27|copy-28)$/.test(url.pathname)) {
        content =
          '<article><h1>茶🍵</h1><p>' +
          manuscript +
          '</p><a rel="author" href="/profile/demo-author">作者</a>' +
          '<time itemprop="datePublished" datetime="' +
          new Date().toISOString() +
          '">刚刚</time></article>'
      } else return route.abort()
      const nav = url.pathname === '/find' ? '' : '<nav><a href="/profile/demo-author">我的主页</a></nav>'
      return route.fulfill({
        contentType: 'text/html; charset=utf-8',
        body: '<!doctype html>' + nav + '<main>' + content + '</main>'
      })
    })
    await page.goto(origin + '/find?q=demo')
    await api('status')
    const { rule } = await reader.demonstrateSearch(session)
    await service.save(rule)
    for (const word of ['abc', 'def', 'tea']) await service.search(rule, word)
    const results = service.results()
    const inspect = async (mode, preview) =>
      reader.inspectArticle(session, results, mode, await api('status'), api, preview)
    for (const id of ['demo', 'a', 'b']) {
      await page.goto(origin + '/post/' + id)
      const item = await inspect(id === 'demo' ? 'teach' : 'trial')
      if (id === 'demo') await api('article_adopt', { search: results.search, ...item.candidate })
    }
    await page.goto(origin + '/post/public')
    const before = requests.length
    const first = await inspect('read')
    assert.equal(first.result.draft_available, true)
    const checked = await inspect('read', { ...first.preview, draft: true })
    assert.equal(checked.result.draft_check.state, 'matched')
    assert.equal(checked.result.source_id, undefined)
    const second = await inspect('read')
    await page.evaluate(() => {
      document.querySelector('a[rel=author]').href = '/profile/different'
    })
    assert.equal((await inspect('read', { ...second.preview, draft: true })).result.draft_check.state, 'different')
    const third = await inspect('read')
    await page.evaluate(() => {
      document.querySelector('nav a').href = '/profile/another'
    })
    await assert.rejects(inspect('read', { ...third.preview, draft: true }), /网页账号|预览已变化/)
    assert.equal(requests.length, before)
  }
  return { session, reader, verify }
}
