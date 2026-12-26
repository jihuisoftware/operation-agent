/** Real Chrome and the private lesson API. Only looped-back synthetic HTML is allowed. */
import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'
import { lessonService } from './search-service.mjs'
import { phoneArticle } from './android-lab/article.mjs'
import { verifyPhoneMaterial } from './phone-material.mjs'

const opening = process.argv[2] === '--article-open'
const positions = process.argv[2] === '--positions'
const [sdk, apk] = opening || positions ? [] : process.argv.slice(2)
const paired = process.argv.includes('--dual-phone')
const collection = process.argv.includes('--collection-articles')
const region = process.argv.includes('--region-articles')
const lastSlot = process.argv.includes('--last-slot')
if (region) assert.ok(paired, 'The mobile region rehearsal uses two emulators')
if (lastSlot) assert.ok(paired, 'Last slot requires two emulators')
if (paired) assert.ok(sdk && apk, 'Two emulators require adb and the installed APK')

const bundle = await build({
  stdin: {
    contents: "export * from './search-lesson-reader'; export * from './article-reader'; export * from './article-navigation'",
    resolveDir: fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', target: 'chrome120'
})
const reader = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const title = '演练文章'
const text = '演练资料仅在本地使用，先温杯再加入茶叶，记录不同水温与浸泡时间。'
const heading = '<h1>' + title + '</h1>'
const header = '<header>' + heading + '</header>'
const paragraph = '<p>' + text + '</p>'
const marked = '<div itemprop="articleBody">' + paragraph + '</div>'
const variants = {
  'article-header': '<article>' + header + paragraph + '</article>',
  'article-title-body': '<article>' + heading + marked + '</article>',
  'main-header': header + paragraph,
  'main-title-body': heading + marked,
  'main-header-body': header + marked
}

async function verifyOpening(page, session, service, rule, requests) {
  const { api, send } = service
  const { scope, site } = await send({handshake: true})
  const binding = {site, account: scope.account, epoch: scope.epoch}
  const grant = await send({phone: {...binding, action: 'prepare'}})
  const path = '/ja/community/posts/public'
  const hash = value => createHash('sha256').update(value).digest('hex')
  const phone = {...binding, action: 'receive', origin: hash(session.origin), route: grant.route,
    review: grant.review, binding: grant.binding, device: hash('test-phone'), event: randomUUID(),
    address: hash(session.origin + path)}
  assert.equal((await send({phone})).state, 'linked')
  await verifyPhoneMaterial(page, service, title, text)
  await page.goBack()
  const permit = await api('begin', {mode: 'search', keyword: '选集', guard_version: 1})
  let snapshot
  const {ids} = await reader.replaySearch(reader.authorizedPage(session, permit, api), rule, '选集', value => { snapshot = value })
  const current = await api('finish', {attempt: permit.attempt, ids, links: snapshot.links})
  const options = reader.choicesFromSearch(current, ids, snapshot)
  const recent = {search: permit.attempt, ids, options}
  assert.deepEqual(options.items.map(row => row.index), [0, 1, 2, 3])
  const choice = options.items[3]
  assert.deepEqual(choice, {path, index: 3, saved: true, shares: 1})
  const before = requests.length
  const link = page.getByRole('link', {name: 'public', exact: true})
  await link.evaluate(node => node.setAttribute('download', 'blocked'))
  let cancelled
  await assert.rejects(reader.openArticleResult(session, recent, current, choice, (action, fields) => {
    const call = api(action, fields)
    if (action === 'cancel') cancelled = call
    return call
  }), /结果列表已变化/)
  assert.ok(cancelled)
  await cancelled
  assert.equal(requests.length, before)
  await link.evaluate(node => node.removeAttribute('download'))
  const actions = []
  const landed = await reader.openArticleResult(session, recent, current, choice, (action, fields) => {
    actions.push(action)
    return api(action, fields)
  })
  assert.deepEqual(actions, ['article_open', 'article_go', 'article_landed'])
  assert.deepEqual(requests.slice(before), [path])
  assert.equal(landed.preview, undefined)
  const read = await reader.inspectArticle(session, recent, 'read', landed, api)
  assert.equal(read.preview.text, text)
  assert.deepEqual(requests.slice(before), [path])
  console.log('article opening: matched shared URL, rejected changed control, one navigation, separate preview')
}

async function verifyHistory(page, session, service, rule, requests) {
  const { api } = service
  const inspect = async mode => reader.inspectArticle(session, service.results(), mode, await api('status'), api)
  const before = requests.length
  const original = service.results().search
  for (const layout of ['main', 'article']) {
    await page.evaluate(({layout, title, text}) => {
      const body = '<h1>' + title + '</h1><p>' + text + '</p>'
      document.querySelector('main').innerHTML = layout === 'main' ? body : '<article>' + body + '</article>'
    }, {layout, title, text})
    const demo = await inspect('teach')
    assert.equal(demo.candidate.layout, layout)
    await api('article_adopt', { search: original, ...demo.candidate })
  }
  const history = (await api('article_history')).article_history
  assert.deepEqual(history.map(row => [row.version, row.rule.layout, row.passes]),
    [[2, 'main', 0], [1, 'article-body', 2]])
  assert.equal(history[1].blocked, true)
  assert.equal(history[1].rule.route, 'ja/community/posts')
  await assert.rejects(api('article_revert', {version: 2}), /两次试跑/)
  const restored = await api('article_revert', {version: 1})
  assert.equal(restored.article.version, 4)
  assert.equal(restored.article.passes, 0)
  await assert.rejects(api('article_begin', {mode: 'trial', search: original, path: '/ja/community/posts/public'}), /重新搜索/)
  assert.equal(requests.length, before)
  await page.goBack()
  await service.search(rule, '选集')
  for (const id of ['a', 'b', 'public']) {
    await page.getByRole('link', {name: id, exact: true}).click()
    const count = requests.length
    const result = await inspect(id === 'public' ? 'read' : 'trial')
    assert.equal(requests.length, count)
    if (id === 'public') {
      assert.equal(result.preview.text, text)
    } else {
      assert.equal(result.result.article.passes, id === 'a' ? 1 : 2)
      await page.goBack()
    }
  }
  console.log('article history: frozen layout, two replacements, explicit v1 restore, fresh search and two trials passed')
  await verifyOpening(page, session, service, rule, requests)
}

async function exercise(browser, layout, prefix, scope = 'region-list') {
  const origin = 'https://' + layout + '.example'
  const directory = prefix === '/ja/community/posts'
  const searchPath = prefix + '/find'
  const detail = directory ? prefix + '/' : prefix + '/post/'
  const route = detail.slice(1, -1)
  const other = directory ? '/ja/forum/posts/public' : '/ko/post/public'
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
    if (url.pathname === searchPath) {
      const values = url.searchParams.get('q') === '选集' ? ['demo', 'a', 'b', 'public'] : [url.searchParams.get('q')]
      html = values.map(id => '<li><a href="' + detail + id + '">' + id + '</a></li>').join('')
      html = '<li data-sponsored><a href="' + detail + 'promo">推广</a></li>' + html
      if (prefix) html += '<li><a href="' + other + '">另一分区</a></li>'
      if (layout === 'article-body') {
        const related = '<ul><li><a href="' + detail + 'extra">推荐文章</a></li></ul>'
        const list = '<ul>' + html + '</ul>'
        html = {
          'region-list': related + '<section aria-label="検索結果">' + list + '</section>',
          'heading-list': '<section><h2>推荐阅读</h2>' + related + '</section><section><h2>検索結果</h2>' + list + '</section>',
          'notes-list': '<section aria-label="検索結果"><section><h2>Posts</h2>' + related +
            '</section><section><h2>ノート</h2>' + list + '</section></section>'
        }[scope]
      }
      if (directory) html = '<form><input type="search" name="q"></form>' + html
    } else if (['demo', 'a', 'b', 'public'].some(id => detail + id === url.pathname) || url.pathname === other) {
      html = {
        ...variants, main: heading + paragraph, article: '<article>' + heading + paragraph + '</article>',
        'article-body': '<article>' + header + '<section itemprop="articleBody">' + paragraph + '</section></article>'
      }[layout]
    } else return route.abort()
    return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><main>' + html + '</main>' })
  })
  const service = await lessonService(reader, session)
  const { api } = service
  try {
    await page.goto(origin + searchPath + '?q=demo')
    const midnight = !sdk && await service.send({ trialReport: detail + 'public' })
    await api('status')
    const { rule } = await reader.demonstrateSearch(session).catch(error => {
      if (scope !== 'notes-list' || !(error instanceof reader.SearchSections)) throw error
      assert.deepEqual(error.choices, ['notes-list', 'posts-list'])
      return reader.demonstrateSearch(session, { offer: error, layout: scope })
    })
    await service.save(rule)
    for (const keyword of ['abc', 'def', '选集']) await service.search(rule, keyword)
    let recent = service.results()
    assert.ok(!recent.ids.some(id => id.endsWith('_promo')))
    await assert.rejects(api('article_begin', { search: recent.search, path: detail + 'promo', mode: 'teach' }),
      /仅可选择最近一次搜索返回的公开结果/)
    if (layout === 'article-body') {
      assert.equal(rule.layout, scope)
      assert.equal(recent.ids.some(id => id.endsWith('_extra')), false)
      await assert.rejects(api('article_begin', { search: recent.search, path: detail + 'extra', mode: 'teach' }),
        /仅可选择最近一次搜索返回的公开结果/)
    }
    const run = async mode => reader.inspectArticle(session, recent, mode, await api('status'), api)
    for (const id of ['demo', 'a', 'b', 'public']) {
      if (prefix && id === 'public') {
        assert.deepEqual(recent.ids.slice(-2), directory
          ? ['ja-community-posts_public', 'ja-forum-posts_public'] : ['ja-post_public', 'ko-post_public'])
        await page.getByRole('link', { name: '另一分区' }).click()
        const count = seen.length
        await assert.rejects(run('read'), /正文路径/)
        assert.equal(seen.length, count)
        await page.goBack()
      }
      if (sdk && id === 'public' && layout === 'article') {
        await phoneArticle(sdk, apk, service, origin, true, route)
        await service.search(rule, '选集')
        recent = service.results()
      }
      await page.getByRole('link', { name: id, exact: true }).click()
      let before = requests.length
      if (id === 'public') {
        await page.evaluate(() => document.querySelector('main').setAttribute('data-promoted', 'true'))
        await assert.rejects(run('read'), /未找到安全的公开正文/)
        assert.equal(seen.at(-1), null)
        await page.evaluate(() => document.querySelector('main').removeAttribute('data-promoted'))
        if (!sdk) {
          await page.evaluate(() => document.querySelector('main').setAttribute('aria-busy', 'true'))
          await assert.rejects(run('read'), /未找到安全的公开正文/)
          assert.equal(seen.at(-1), true)
          await page.evaluate(() => document.querySelector('main').removeAttribute('aria-busy'))
          const index = seen.length
          const revoke = async (action, fields) => {
            if (action === 'article_observe') await api('cancel', { attempt: fields.attempt })
            return api(action, fields)
          }
          await assert.rejects(reader.inspectArticle(session, recent, 'read', await api('status'), revoke), /许可已变化/)
          assert.deepEqual(seen.slice(index), [false])
          await page.evaluate(value => {
            const node = document.querySelector('p')
            window.earlyReads = 0
            const get = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'innerText').get
            Object.defineProperty(node, 'innerText', { configurable: true, get() {
              if (this.textContent !== value) window.earlyReads++
              return get.call(this)
            } })
            node.textContent = value + '旧文章'
            setTimeout(() => { node.firstChild.data = value + '中间内容' }, 160)
            setTimeout(() => { node.firstChild.data = value }, 430)
          }, text)
          for (const state of ['same', 'different']) {
            if (state === 'different') await page.evaluate(() => { document.querySelector('p').textContent += '修订' })
            const observed = await run('read')
            if (state === 'same') {
              assert.equal(await page.evaluate(() => window.earlyReads), 0)
              assert.equal(observed.preview.text, text)
              await page.evaluate(() => { delete document.querySelector('p').innerText })
            }
            assert.equal(observed.result.trial_available, true)
            const { path, preview } = observed.preview
            const fields = { search: recent.search, path, preview }
            const result = await api('article_compare', fields)
            assert.equal(result.web_check.state, state)
            assert.deepEqual(result.web_check.disputes ?? [], state === 'different' ? ['text'] : [])
            await assert.rejects(api('article_compare', fields), /许可已变化/)
            assert.equal(requests.length, before)
          }
          await page.evaluate(value => { document.querySelector('p').textContent = value }, text)
          for (const state of ['same', 'different', 'unknown', 'same']) {
            await page.evaluate(({ state, midnight }) => {
              const container = document.querySelector('article > header,main > header') ?? document.querySelector('article') ?? document.querySelector('main')
              container.querySelectorAll('a,time').forEach(node => node.remove())
              const author = document.createElement('a')
              author.rel = 'author'
              author.href = '/profile/' + (state === 'different' ? 'another' : 'demo')
              author.textContent = '公开作者'
              const time = document.createElement('time')
              time.setAttribute('itemprop', 'datePublished')
              time.dateTime = state === 'different' ? new Date(Date.parse(midnight) - 1000).toISOString() : midnight
              time.textContent = '发布时间'
              container.append(author, time)
              if (state === 'unknown') container.append(author.cloneNode(true), time.cloneNode(true))
            }, { state, midnight })
            const observed = await run('read')
            assert.equal(observed.result.byline_available, true)
            assert.equal(seen.at(-1).author, undefined)
            if (state === 'different') await page.evaluate(midnight => {
              const author = document.querySelector('a[rel="author"]')
              const time = document.querySelector('time[itemprop="datePublished"]')
              const changed = time.dateTime
              author.href = '/profile/demo'
              time.dateTime = midnight
              setTimeout(() => { author.href = '/profile/another' }, 160)
              setTimeout(() => { time.dateTime = changed }, 430)
            }, midnight)
            const checked = await reader.inspectArticle(session, recent, 'read', await api('status'), api, observed.preview)
            assert.deepEqual(checked.result.web_check.byline, { author: state, day: state })
            assert.deepEqual(checked.result.web_check.disputes ?? [], state === 'same' ? [] : ['author', 'day'])
            assert.equal(checked.result.web_check.state, 'same')
            assert.deepEqual(Object.keys(seen.at(-1)).sort(), ['author', 'digest', 'layout', 'published'])
            assert.doesNotMatch(JSON.stringify(seen.at(-1)), /demo|another|公开作者|演练资料|profile/)
            assert.equal(requests.length, before)
          }
        }
        let sample = await run('read')
        assert.deepEqual(sample.preview.text, text)
        assert.equal(sample.preview.title, title)
        assert.equal(sample.preview.path, detail + 'public')
        const saved = await api('article_save', { search: recent.search, ...sample.preview })
        assert.match(saved.source_id, /^[a-f0-9]{64}$/)
        if (opening) {
          const materials = await service.send({ prepareSources: saved.source_id })
          assert.equal(materials.length, 1)
          assert.equal(materials[0].id, saved.source_id)
          assert.equal(materials[0].title, title)
          assert.equal(materials[0].site, new URL(origin).hostname)
          assert.equal(materials[0].excerpt, Array.from(text).slice(0, 1600).join(''))
          assert.equal(materials[0].shortened, Array.from(text).length > 1600)
          console.log('Approved edition matches training preview. No model calls, extra collection charges or persistent pins.')
        }
        if (sdk) {
          if (layout !== 'article') await phoneArticle(sdk, apk, service, origin, false, route, paired, lastSlot)
          const linked = await service.send({ linked: saved.source_id })
          assert.equal(linked.shares, 1)
          assert.equal(linked.devices, 1)
          if (collection && !lastSlot) await verifyPhoneMaterial(page, service, title, text)
          // There is no periodic renderer heartbeat in this fixture. A slow
          // emulator can outlast the web session. Never reuse its old grant.
          const active = await api('status')
          if (active.session !== sample.result.session) {
            await assert.rejects(run('read'), /重新搜索/)
            assert.equal(requests.length, before)
            await page.goBack()
            await service.search(rule, '选集')
            recent = service.results()
            await page.getByRole('link', { name: id, exact: true }).click()
            before = requests.length
          }
        }
        for (const marker of ['验证码 012345', '認証コード ４２７８５１', '비밀번호', 'Direct message', 'Card number']) {
          await page.evaluate(value => { document.querySelector('p').textContent = '本地模拟资料仅用于检查读取边界，示例字段 ' + value }, marker)
          await assert.rejects(run('read'), /敏感/)
          assert.equal(seen.at(-1), null)
        }
        const changed = positions ? variants[layout.endsWith('body') ? 'main-header' : 'main-header-body'] : '<section>页面更新</section>'
        await page.evaluate(html => { document.querySelector('main').innerHTML = html }, changed)
        sample = await run('read')
        assert.deepEqual(seen.at(-1), { layout: 'changed' })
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
    assert.equal(seen.filter(sample => sample?.text).length, sdk ? 1 : 7)
    if (!sdk && directory) await verifyHistory(page, session, service, rule, requests)
    if (!sdk) console.log(detail, layout, 'measurement preserved, withheld on conflicts and ambiguity, restored without reviving advice')
    if (!sdk) console.log(detail, layout, 'revocation, delayed body, author and local day: exact, mismatch, ambiguous, no link navigation')
    if (!sdk) console.log(detail, layout, 'manual receipt corroborated, changed text distinguished, no source or charge before save')
    console.log(detail, layout, '1 structural demonstration, 2 independent trials, 1 preview and save, sensitive denial and drift freeze passed')
  } finally {
    await service.close()
    await page.close()
  }
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  if (positions) {
    for (const layout of Object.keys(variants)) {
      for (const prefix of ['', '/ja']) await exercise(browser, layout, prefix)
    }
  } else if (opening || collection) await exercise(browser, 'article-body', '/ja/community/posts', 'notes-list')
  else if (paired) await exercise(browser, region ? 'article-body' : 'main', '/ja')
  else for (const prefix of (sdk && !process.argv.includes('--localized') ? [''] : ['', '/ja'])) {
    const layouts = sdk ? ['article', 'main'] : ['article', 'main', 'article-body']
    for (const layout of layouts) await exercise(browser, layout, prefix)
  }
  if (!sdk && !opening && !positions) {
    await exercise(browser, 'article-body', '/ja', 'heading-list')
    console.log('heading-list article teaching and related link rejection passed')
    await exercise(browser, 'article-body', '/ja', 'notes-list')
    console.log('notes-list article teaching and cross-category link rejection passed')
    await exercise(browser, 'article-body', '/ja/community/posts', 'notes-list')
  }
} finally {
  await browser.close()
}
