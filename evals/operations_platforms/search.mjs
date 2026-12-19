/** Run with Node 22 from the repo root. Route every guest request to a local fixture. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'

const bundle = await build({
  stdin: {
    contents: `export * from './search-lesson-reader'; export * from './search-discovery'`,
    resolveDir: fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', target: 'chrome120'
})
const reader = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))

const fixtures = [
  { origin: 'https://library.example', path: '/search', parameter: 'q', layout: 'article' },
  { origin: 'https://board.example', path: '/find', parameter: 'keyword', layout: 'list' }
]

function html(fixture, keyword) {
  const key = { '手冲': 'coffee', '清茶': 'tea', '示范': 'example' }[keyword]
  const form = `<form action="${fixture.path}"><input type="search" name="${fixture.parameter}"><button>搜索</button></form>`
  const link = `<a href="/post/${key}">公开帖子</a><a hidden href="/post/hidden">隐藏</a>`
  const results = fixture.layout === 'article' ? `<article>${link}</article>` : `<ol><li>${link}</li></ol>`
  const empty = '<p role="status" data-search-empty>没有结果</p>'
  return `<!doctype html><meta charset="utf-8">${form}<main>${key ? results : empty}</main>`
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  for (const fixture of fixtures) {
    const page = await browser.newPage({ serviceWorkers: 'block' })
    const { origin, path, layout, parameter } = fixture
    const requests = []
    let active = fixture
    await page.route('**/*', route => {
      const request = route.request()
      const url = new URL(request.url())
      if (request.method() !== 'GET' || url.origin !== origin || !['/', path].includes(url.pathname)) {
        return route.abort()
      }
      requests.push(url.pathname)
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html(active, url.searchParams.get(parameter)) })
    })
    await page.goto(origin)
    const guest = { getURL: () => page.url(), executeJavaScript: code => page.evaluate(code), loadURL: url => page.goto(url) }
    const session = { guest, origin, site: origin, assertCurrent: () => assert.equal(page.isClosed(), false) }
    const entry = { path, parameter }
    const choices = [entry]
    if (layout === 'list') {
      await page.evaluate(() => {
        document.body.insertAdjacentHTML('afterbegin', '<form role="search" action="/s"><input name="q" value="private"></form>')
      })
      choices.unshift({ path: '/s', parameter: 'q' })
    }
    const scan = await reader.discoverEntries(session)
    assert.deepEqual(scan.entries, choices)
    await page.evaluate(() => { document.querySelector('form').insertAdjacentHTML('beforeend', '<input type="hidden">') })
    await assert.rejects(reader.probeEntry(session, scan, entry, '示范'))
    assert.deepEqual(requests, ['/'])
    await page.evaluate(() => { document.querySelector('input[type="hidden"]').remove() })
    const confirmed = await reader.discoverEntries(session)
    const proposed = await reader.probeEntry(session, confirmed, entry, '示范')
    assert.deepEqual(proposed, { rule: { path, parameter, layout }, count: 1 })
    await page.goto(origin)
    await page.getByRole('searchbox').fill('示范')
    await Promise.all([page.waitForURL(url => url.pathname === path), page.getByRole('button').click()])
    const { rule, count } = await reader.demonstrateSearch(session)
    assert.deepEqual(rule, { path, layout, parameter })
    assert.equal(count, 1)
    for (const [word, ids] of [['手冲', ['post_coffee']], ['清茶', ['post_tea']], ['没有', []]]) {
      const result = await reader.replaySearch(session, rule, word)
      assert.deepEqual(result.ids, ids)
    }
    active = { ...fixture, layout: layout === 'article' ? 'list' : 'article' }
    await assert.rejects(reader.replaySearch(session, rule, '手冲'), { reason: 'layout' })
    const replacement = await reader.demonstrateSearch(session)
    assert.deepEqual(replacement.rule, { ...rule, layout: active.layout })
    for (const [word, ids] of [['清茶', ['post_tea']], ['手冲', ['post_coffee']]]) {
      assert.deepEqual((await reader.replaySearch(session, replacement.rule, word)).ids, ids)
    }
    await page.evaluate(() => { document.body.insertAdjacentHTML('beforeend', '<input type="password">') })
    await assert.rejects(reader.replaySearch(session, rule, '手冲'), /敏感操作/)
    assert.deepEqual(requests, ['/', path, '/', ...Array(7).fill(path)])
    console.log(layout, 'discovery, changed form, one probe, demonstration, two replays, empty, drift, correction, two new replays and sensitive page passed')
    await page.close()
  }
} finally {
  await browser.close()
}
