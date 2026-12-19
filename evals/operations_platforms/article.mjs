/** Real Chrome and the private lesson API. Only looped-back synthetic HTML is allowed. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'
import { lessonService } from './search-service.mjs'

const bundle = await build({
  stdin: {
    contents: "export * from './search-lesson-reader'; export * from './article-reader'",
    resolveDir: fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', target: 'chrome120'
})
const reader = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const title = '演练文章'
const text = '演练资料仅在本地使用，先温杯再加入茶叶，记录不同水温与浸泡时间。'

async function exercise(browser, layout) {
  const origin = 'https://' + layout + '.example'
  const page = await browser.newPage({ serviceWorkers: 'block' })
  const seen = []
  const requests = []
  const guest = Object.assign(new EventTarget(), {
    getURL: () => page.url(), executeJavaScript: async code => {
      const output = await page.evaluate(code)
      seen.push(output)
      return output
    }, loadURL: url => page.goto(url)
  })
  const session = { guest, origin, site: origin, assertCurrent: () => assert.ok(!page.isClosed()) }
  page.on('framenavigated', () => guest.dispatchEvent(new Event('did-start-navigation')))
  await page.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() !== 'GET' || url.origin !== origin) return route.abort()
    requests.push(url.pathname)
    let html
    if (url.pathname === '/find') {
      const values = url.searchParams.get('q') === '选集' ? ['demo', 'a', 'b', 'public'] : [url.searchParams.get('q')]
      html = values.map(id => '<li><a href="/post/' + id + '">' + id + '</a></li>').join('')
    } else if (['/post/demo', '/post/a', '/post/b', '/post/public'].includes(url.pathname)) {
      const body = '<h1>' + title + '</h1><p>' + text + '</p>'
      html = layout === 'main' ? body : '<article>' + body + '</article>'
    } else return route.abort()
    return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><main>' + html + '</main>' })
  })
  const service = await lessonService(reader, session)
  const { api } = service
  try {
    await page.goto(origin + '/find?q=demo')
    await api('status')
    const { rule } = await reader.demonstrateSearch(session)
    await service.save(rule)
    for (const keyword of ['abc', 'def', '选集']) await service.search(rule, keyword)
    const recent = service.results()
    const run = async mode => reader.inspectArticle(session, recent, mode, await api('status'), api)
    for (const id of ['demo', 'a', 'b', 'public']) {
      await page.getByRole('link', { name: id, exact: true }).click()
      const before = requests.length
      if (id === 'public') {
        let sample = await run('read')
        assert.deepEqual(sample.preview.text, text)
        assert.equal(sample.preview.title, title)
        const saved = await api('article_save', { search: recent.search, ...sample.preview })
        assert.match(saved.source_id, /^[a-f0-9]{64}$/)
        await page.evaluate(() => { document.querySelector('p').textContent = '这是演练页的登录验证码 012345，仅用于验证不回传敏感文本。' })
        await assert.rejects(run('read'), /敏感/)
        assert.equal(seen.at(-1), null)
        await page.evaluate(() => { document.querySelector('main').innerHTML = '<section>页面更新</section>' })
        sample = await run('read')
        assert.equal(sample.result.article.blocked, true)
        assert.equal(sample.preview, undefined)
        assert.equal(sample.result.passes, 2)
      } else {
        const sample = await run(id === 'demo' ? 'teach' : 'trial')
        assert.deepEqual(seen.at(-1), { layout })
        if (id === 'demo') await api('article_adopt', { search: recent.search, ...sample.candidate })
        else assert.equal(sample.result.article.passes, id === 'a' ? 1 : 2)
      }
      assert.equal(requests.length, before, 'reading must never navigate or send a request to the platform')
      if (id !== 'public') await page.goBack()
    }
    assert.equal(seen.filter(sample => sample?.text).length, 1)
    console.log(layout, '1 structural demonstration, 2 independent trials, 1 preview and save, sensitive denial and drift freeze passed')
  } finally {
    await service.close()
    await page.close()
  }
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  for (const layout of ['article', 'main']) await exercise(browser, layout)
} finally {
  await browser.close()
}
