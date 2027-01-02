/** Run with Node 22 from the repo root. Route every guest request to a local fixture. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'
import { lessonService } from './search-service.mjs'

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
  { origin: 'https://board.example', path: '/find', parameter: 'keyword', layout: 'list' },
  { origin: 'https://catalog.example', home: '/ja/', path: '/ja/search', parameter: 'q', layout: 'article' },
  { origin: 'https://news.example', path: '/results', parameter: 'q', layout: 'region-list' },
  { origin: 'https://reading.example', path: '/s', parameter: 'kw', layout: 'region-article' },
  { origin: 'https://press.example', path: '/ja/find', home: '/ja/', parameter: 'q', layout: 'region-list', heading: true },
  { origin: 'https://reviews.example', path: '/search', parameter: 'q', layout: 'heading-list' },
  { origin: 'https://journal.example', path: '/find', parameter: 'query', layout: 'heading-article' },
  { origin: 'https://community.example', path: '/search/results', parameter: 'keyword', layout: 'posts-list', sections: true },
  { origin: 'https://topics.example', home: '/ja/community/posts/', path: '/ja/community/posts/find',
    relative: 'find', parameter: 'keyword', layout: 'posts-list', sections: true },
  { origin: 'https://guides.example', home: '/library/', path: '/library/guides/search/results',
    relative: 'guides/search/results', parameter: 'query', layout: 'heading-article' },
  { origin: 'https://index.example', home: '/', path: '/', relative: '/', parameter: 's', layout: 'region-list' },
  { origin: 'https://digest.example', home: '/ja/', path: '/ja/', relative: '/ja/', parameter: 's', layout: 'heading-article' }
]

function html(fixture, keyword) {
  const key = { '手冲': 'coffee', '咖啡': 'coffee', '清茶': 'tea', '示范': 'example', 'コーヒー': 'coffee', '緑茶': 'tea' }[keyword]
  const action = fixture.relative && keyword ? '' : ` action="${fixture.relative ?? fixture.path}"`
  const form = `<form${action}><input type="search" name="${fixture.parameter}"><button>搜索</button></form>`
  const link = `<a href="/post/${key}">公开帖子</a><a hidden href="/post/hidden">隐藏</a>
    <span style="opacity:0"><a href="/post/transparent">不可见内容</a></span>`
  const card = fixture.layout.endsWith('article')
  const promoted = `<a href="/post/promo${keyword === '咖啡' ? 2 : 1}">推广</a>`
  const results = card ? `<article data-promoted>${promoted}</article><article>${link}</article>` :
    `<ol><li>${promoted}<a rel="nofollow sponsored" href="/post/paid">推广来源</a></li><li>${link}</li></ol>`
  const empty = '<p role="status" data-search-empty>没有结果</p>'
  let content = key ? results : empty
  if (fixture.layout.includes('-')) {
    const related = '<a href="/post/recommended">推荐阅读</a>'
    let sidebar = card ? `<article>${related}</article>` : `<ul><li>${related}</li></ul>`
    let region = card ? `<div role="region" aria-label="Search results">${content}</div>` :
      `<section aria-label="搜索结果">${content}</section>`
    if (fixture.heading) {
      const id = 'results-' + (key || 'none')
      region = `<section aria-labelledby="${id}"><h2 id="${id}">検索結果</h2>${content}</section>`
    }
    if (fixture.layout.startsWith('heading-')) {
      const title = card ? 'Search results (' + (key ? 2 : 0) + ')' : '搜索结果（' + (key ? 2 : 0) + '）'
      region = `<section><h2>${title}</h2>${content}</section>`
      sidebar = `<section><h2>推荐阅读</h2>${sidebar}</section>`
    }
    if (fixture.sections) {
      const posts = `<section><h3>帖子</h3>${content}</section>`
      const articles = '<section><h3>文章</h3><article><a href="/article/other">文章</a></article></section>'
      region = '<section><h2>搜索结果</h2>' + (key === 'tea' ? posts + articles : articles + posts) + '</section>'
    }
    content = key === 'tea' ? region + sidebar : sidebar + region
  }
  return `<!doctype html><meta charset="utf-8">${form}<main>${content}</main>`
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
let service
try {
  for (const fixture of fixtures) {
    const page = await browser.newPage({ serviceWorkers: 'block' })
    const { origin, home = '/', path, layout, parameter } = fixture
    const requests = []
    const attempted = []
    let active = fixture
    await page.route('**/*', route => {
      const request = route.request()
      const url = new URL(request.url())
      attempted.push(url.pathname)
      if (request.method() !== 'GET' || url.origin !== origin || ![home, path].includes(url.pathname)) {
        return route.abort()
      }
      requests.push(url.pathname)
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html(active, url.searchParams.get(parameter)) })
    })
    await page.goto(origin + home)
    let reads = 0
    let interrupt = false
    let changeEntry = false
    let loading = ''
    let waiting = 0
    let lists = 0
    const guest = Object.assign(new EventTarget(), {
      getURL: () => page.url(),
      loadURL: async url => {
        await page.goto(url)
        if (loading) await page.evaluate(mode => {
          const root = document.querySelector('main')
          if (mode === 'titles') {
            // The page reuses both sections. Only text nodes change as the query settles.
            const [actual, related] = [...root.querySelectorAll('h2')].map(node => node.firstChild)
            const title = actual.data
            actual.data = '推荐阅读'
            related.data = title
            setTimeout(() => { actual.data = '正在更新' }, 150)
            setTimeout(() => {
              actual.data = title
              related.data = '推荐阅读'
            }, 430)
            return
          }
          if (mode === 'shell') {
            const content = root.innerHTML
            root.innerHTML = '<div></div>'
            setTimeout(() => { root.innerHTML = content }, 720)
            return
          }
          if (mode === 'unmarked') {
            window.staleReads = 0
            const link = root.querySelector('a[href="/post/coffee"]')
            const get = link.getAttribute.bind(link)
            link.setAttribute('href', '/post/previous')
            link.getAttribute = name => {
              const value = get(name)
              if (name === 'href' && value !== '/post/coffee') window.staleReads++
              return value
            }
            setTimeout(() => link.setAttribute('href', '/post/intermediate'), 160)
            setTimeout(() => link.setAttribute('href', '/post/coffee'), 430)
            return
          }
          root.setAttribute('aria-busy', 'true')
          window.finalList = root.innerHTML
          root.innerHTML = '<article><a href="/post/previous">旧查询</a></article>'
          window.staleReads = 0
          const link = root.querySelector('a')
          const get = link.getAttribute.bind(link)
          link.getAttribute = name => {
            if (name === 'href') window.staleReads++
            return get(name)
          }
        }, loading)
      },
      executeJavaScript: async code => {
        reads++
        const result = await page.evaluate(code)
        if (result?.ids) lists++
        if (result === true) {
          waiting++
          if (loading === 'settle') {
            loading = ''
            await page.evaluate(() => {
              setTimeout(() => {
                const root = document.querySelector('main')
                root.innerHTML = window.finalList
                root.removeAttribute('aria-busy')
              }, 60)
            })
          }
        }
        if (interrupt) {
          interrupt = false
          await page.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<div role="log">私信</div>'))
        }
        if (changeEntry) {
          changeEntry = false
          await page.evaluate(() => document.querySelector('form').setAttribute('action', '/account/login'))
        }
        return result
      }
    })
    page.on('framenavigated', () => guest.dispatchEvent(new Event('did-start-navigation')))
    const session = { guest, origin, site: origin, assertCurrent: () => assert.equal(page.isClosed(), false) }
    service = await lessonService(reader, session)
    const entry = { path, parameter }
    const choices = [entry]
    if (layout === 'list') {
      await page.evaluate(() => {
        document.body.insertAdjacentHTML('afterbegin', '<form role="search" action="/s"><input name="q" value="private"></form>')
      })
      choices.unshift({ path: '/s', parameter: 'q' })
    }
    await page.evaluate(() => {
      const field = document.querySelector('input[type="search"]')
      field.setAttribute('aria-labelledby', 'security-check')
      field.insertAdjacentHTML('afterend', '<span id="security-check">認証コード</span>')
      field.value = 'SyntheticFieldValue'
      window.fieldReads = 0
      Object.defineProperty(field, 'value', { configurable: true, get() { window.fieldReads++; return 'SyntheticFieldValue' } })
    })
    await assert.rejects(reader.discoverEntries(session), /公开搜索入口/)
    assert.equal(await page.evaluate(() => window.fieldReads), 0)
    assert.deepEqual(requests, [home])
    await page.evaluate(() => {
      const field = document.querySelector('input[type="search"]')
      delete field.value
      field.value = ''
      field.removeAttribute('aria-labelledby')
      document.querySelector('#security-check').remove()
    })
    const scan = await reader.discoverEntries(session)
    assert.deepEqual(scan.entries, choices)
    await page.evaluate(() => { document.querySelector('form').insertAdjacentHTML('beforeend', '<input type="hidden">') })
    await assert.rejects(service.probe(scan, entry, '示范'), choices.length === 1 ? /未找到可确认的公开搜索入口/ : /入口已变化/)
    assert.deepEqual(requests, [home])
    await page.evaluate(() => { document.querySelector('input[type="hidden"]').remove() })
    const confirmed = await reader.discoverEntries(session)
    interrupt = true
    await assert.rejects(service.probe(confirmed, entry, '示范'), /未找到可确认的公开搜索入口/)
    assert.deepEqual(requests, [home])
    await page.evaluate(() => document.querySelector('[role=log]').remove())
    loading = 'settle'
    async function choose(task) {
      if (!fixture.sections) return task
      const before = lists
      const offer = await task.catch(error => error)
      assert.ok(offer instanceof reader.SearchSections)
      assert.deepEqual(offer.choices, ['articles-article', 'posts-list'])
      assert.equal(lists, before)
      assert.equal((await service.api('status')).passes, 0)
      return reader.demonstrateSearch(session, { offer, layout })
    }
    const proposed = await choose(service.probe(confirmed, entry, '示范'))
    assert.equal(await page.evaluate(() => window.staleReads), 0)
    assert.ok(waiting > 0)
    assert.deepEqual(proposed, { rule: { path, parameter, layout }, count: 1 })
    await page.goto(origin + home)
    await page.getByRole('searchbox').fill('示范')
    await Promise.all([page.waitForURL(url => url.pathname === path && url.searchParams.get(parameter) === '示范'),
      page.getByRole('button').click()])
    if (home === path) {
      const before = lists
      await page.evaluate(() => {
        const main = document.querySelector('main')
        window.results = main.innerHTML
        main.innerHTML = '<article><a href="/post/recommended">推荐阅读</a></article>'
      })
      await assert.rejects(reader.demonstrateSearch(session), {reason:'ambiguous'})
      assert.equal(lists, before)
      await page.evaluate(() => { document.querySelector('main').innerHTML = window.results })
    }
    const { rule, count } = await choose(reader.demonstrateSearch(session))
    assert.deepEqual(rule, { path, layout, parameter })
    assert.equal(count, 1)
    const visits = attempted.length
    const example = page.locator('a[href="/post/example"]')
    assert.equal(await example.count(), 1)
    await example.evaluate(link => link.setAttribute('href', '/post/replacement'))
    await assert.rejects(reader.recheckSearchSample(session, rule), /结果列表已变化/)
    assert.equal((await service.api('status')).rule, null)
    await page.locator('a[href="/post/replacement"]').evaluate(link => link.setAttribute('href', '/post/example'))
    assert.deepEqual(await reader.recheckSearchSample(session, rule), { rule, count })
    assert.equal(attempted.length, visits)
    console.log(origin, 'same-count replacement rejected, no navigation or rule write')
    if (fixture.relative && !fixture.sections) {
      const before = { requests: attempted.length, lists }
      await page.evaluate(() => document.querySelector('form').insertAdjacentHTML('beforeend', '<input type="hidden" name="token">'))
      await assert.rejects(reader.recheckSearchSample(session, rule), { reason: 'target' })
      assert.deepEqual({ requests: attempted.length, lists }, before)
      assert.equal((await service.api('status')).rule, null)
      await page.evaluate(() => document.querySelector('input[type="hidden"]').remove())
      assert.deepEqual(await reader.recheckSearchSample(session, rule), { rule, count })
    }
    await service.save(rule)
    assert.equal((await service.api('status')).passes, 0)
    if (fixture.relative) {
      const before = { requests: attempted.length, lists }
      changeEntry = true
      await assert.rejects(service.search(rule, '不可发送'), /原搜索框/)
      assert.deepEqual({ requests: attempted.length, lists }, before)
      assert.equal((await service.api('status')).passes, 0)
      await page.evaluate(() => document.querySelector('form').removeAttribute('action'))
      console.log(path, 'form changed during permission, no navigation or result read')
    }
    const [coffee, tea] = home === '/ja/' ? ['コーヒー', '緑茶'] : ['手冲', '清茶']
    loading = 'settle'
    assert.deepEqual((await service.search(rule, coffee)).ids, ['post_coffee'])
    assert.equal(await page.evaluate(() => window.staleReads), 0)
    // A different ad beside the same organic result cannot earn a second pass.
    loading = 'unmarked'
    await assert.rejects(service.search(rule, '咖啡'), /试跑结果与第一次相同/)
    assert.equal(await page.evaluate(() => window.staleReads), 0)
    loading = 'shell'
    await assert.rejects(service.search(rule, '没有'), /试跑没有找到结果/)
    loading = ''
    assert.equal((await service.api('status')).passes, 1)
    const timeout = fixture === fixtures[0]
    if (timeout) {
      loading = 'stuck'
      const before = lists
      await assert.rejects(service.search(rule, tea), /仍在加载/)
      assert.equal(await page.evaluate(() => window.staleReads), 0)
      assert.equal(lists, before)
      const state = await service.api('status')
      assert.equal(state.passes, 1)
      assert.equal(state.blocked, undefined)
      loading = ''
    }
    for (const [word, ids] of [[tea, ['post_tea']], ['没有', []]]) {
      loading = layout.startsWith('heading-') && word === tea ? 'titles' : ''
      const result = await service.search(rule, word)
      assert.deepEqual(result.ids, ids)
    }
    interrupt = true
    const beforeChallenge = requests.length
    await assert.rejects(service.search(rule, '手冲'), /敏感操作/)
    assert.equal(requests.length, beforeChallenge)
    await page.evaluate(() => document.querySelector('[role=log]').remove())
    for (const phase of ['navigate', 'ready', 'observe']) {
      const before = { reads, lists, requests: requests.length }
      if (phase === 'observe') loading = 'settle'
      await assert.rejects(service.search(rule, '手冲', phase), /已停用/)
      if (phase !== 'observe') assert.equal(reads - before.reads, phase === 'navigate' ? 1 : 2)
      if (phase === 'observe') assert.equal(await page.evaluate(() => window.staleReads), 0)
      assert.equal(lists, before.lists)
      assert.equal(requests.length - before.requests, phase === 'navigate' ? 0 : 1)
      console.log(layout, 'revoked before', phase, 'GETs:', requests.length - before.requests, 'result reads: 0')
    }
    const ungrouped = layout.includes('-') ? layout.split('-')[1] : layout === 'article' ? 'list' : 'article'
    active = { ...fixture, layout: home === path ? (layout === 'region-list' ? 'region-article' : 'region-list') : ungrouped }
    await assert.rejects(service.search(rule, '手冲'), { reason: 'layout' })
    const replacement = await reader.demonstrateSearch(session)
    assert.deepEqual(replacement.rule, { ...rule, layout: active.layout })
    const frozen = await service.api('status')
    assert.equal(frozen.blocked, 'layout')
    await page.goto(origin + home)
    const repair = await service.probe(await reader.discoverEntries(session), entry, '示范')
    assert.deepEqual(repair, replacement)
    assert.deepEqual(await service.api('status'), frozen)
    await service.replace((await reader.recheckSearchSample(session, repair.rule)).rule)
    const [prior] = (await service.api('history')).history
    const { trial, search } = prior.quality
    const blocked = fixture.relative ? 1 : 0
    assert.deepEqual([trial.started, trial.success, trial.failed, trial.blocked, trial.no_results, trial.same_results],
      [4 + Number(timeout) + blocked, 2, 2 + Number(timeout), blocked, 1, 1])
    assert.equal(trial.empty, 0)
    assert.equal(search.empty, 1)
    assert.equal(search.success, 1)
    assert.equal((await service.api('status')).passes, 0)
    for (const [word, ids] of [['清茶', ['post_tea']], ['手冲', ['post_coffee']]]) {
      assert.deepEqual((await service.search(replacement.rule, word)).ids, ids)
    }
    await page.evaluate(() => { document.body.insertAdjacentHTML('beforeend', '<input type="password">') })
    await assert.rejects(service.search(replacement.rule, '手冲'), /敏感操作/)
    await page.evaluate(() => {
      document.querySelector('input[type="password"]').remove()
      document.querySelector('form').setAttribute('method', 'post')
    })
    await assert.rejects(service.search(replacement.rule, '手冲'), { reason: 'method' })
    await assert.rejects(service.search(replacement.rule, '再次尝试'), /请先确认示范/)
    assert.deepEqual(requests, [home, path, home, ...Array(timeout ? 10 : 9).fill(path), home, path, path, path])
    await service.close()
    service = undefined
    console.log(path, layout, 'discovery, probe, demonstration, trials, empty, drift, repair probe, correction, sensitive page and POST freeze passed')
    await page.close()
  }
} finally {
  await browser.close()
  if (service) await service.close()
}
