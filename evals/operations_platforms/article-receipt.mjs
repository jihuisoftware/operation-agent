/** Connect the desktop reader to the private lesson API with no site traffic. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

import { lessonService } from './search-service.mjs'

const bundle = await build({
  stdin: {
    contents: "export * from './search-lesson-reader'; export * from './article-reader'; export * from './article-teaching'",
    resolveDir: fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', target: 'chrome120'
})
const reader = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const origin = 'https://receipt.example'
const paths = ['demo', 'first', 'second', 'public']
const text = '这篇合成文章只在临时业务中使用。记录冲泡时的水温、时间和茶汤颜色。'

async function confirmLayout(page, session, recent, api) {
  const current = await api('status')
  const check = () => assert.equal(reader.articlePath(session, recent), '/post/demo')
  const calls = []
  const inspect = async (name, fields) => {
    calls.push(name)
    assert.ok(!('title' in fields) && !('text' in fields))
    if (name === 'article_finish') assert.equal(fields.digest, '')
    return api(name, fields)
  }
  const propose = async () => (await reader.inspectLayout(session, recent, current, inspect)).candidate
  const confirm = candidate => reader.adoptLayout(session, recent, current, inspect, candidate, check)
  const original = await propose()
  await page.evaluate(() => {
    const article = document.querySelector('main > article')
    article.replaceWith(...article.childNodes)
  })
  await assert.rejects(confirm(original), /版式/)
  assert.equal((await api('status')).revision, current.revision)
  assert.ok(!calls.includes('article_adopt'))
  await page.evaluate(() => {
    const main = document.querySelector('main')
    const article = document.createElement('article')
    article.append(...main.childNodes)
    main.append(article)
  })
  const next = await propose()
  await page.evaluate(() => {
    const input = document.createElement('input')
    input.type = 'password'
    document.querySelector('main').append(input)
  })
  await assert.rejects(confirm(next), /敏感|安全/)
  assert.equal((await api('status')).revision, current.revision)
  assert.ok(!calls.includes('article_adopt'))
  await page.evaluate(() => document.querySelector('input').remove())
  const saved = await confirm(await propose())
  assert.equal(saved.article.passes, 0)
  assert.equal(calls.filter(name => name === 'article_adopt').length, 1)
  assert.equal(calls.filter(name => name === 'article_recheck').length, 3)
  console.log('同址改版与敏感表单均停止，重新示范后仅确认一次，试跑次数仍为零。')
}

async function exercise(page) {
  let reads = 0
  let visits = 0
  const guest = Object.assign(new EventTarget(), {
    getURL: () => page.url(),
    executeJavaScript: code => { reads++; return page.evaluate(code) },
    loadURL: url => page.goto(url)
  })
  const session = { guest, origin, site: origin, assertCurrent: () => assert.ok(!page.isClosed()) }
  page.on('framenavigated', () => guest.dispatchEvent(new Event('did-start-navigation')))
  await page.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() !== 'GET' || url.origin !== origin) return route.abort()
    visits++
    let html
    if (url.pathname === '/find') {
      const word = url.searchParams.get('q')
      const ids = word === 'all' ? paths : [word]
      if (!ids.every(id => paths.includes(id))) return route.abort()
      html = ids.map(id => '<li><a href="/post/' + id + '">' + id + '</a></li>').join('')
    } else if (paths.some(id => '/post/' + id === url.pathname)) {
      html = '<article><h1>公开笔记</h1><p>' + text + '</p></article>'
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
    for (const word of ['first', 'second', 'all']) await service.search(rule, word)
    const recent = service.results()
    for (const id of paths) {
      await page.getByRole('link', { name: id, exact: true }).click()
      const mode = id === 'demo' ? 'teach' : id === 'public' ? 'read' : 'trial'
      if (mode === 'teach') {
        const before = visits
        await confirmLayout(page, session, recent, api)
        assert.equal(visits, before)
        await page.goBack()
        continue
      }
      const sample = await reader.inspectArticle(session, recent, mode, await api('status'), api)
      if (mode !== 'read') {
        await page.goBack()
        continue
      }

      assert.equal(sample.preview.text, text)
      const before = { reads, visits }
      const calls = []
      let saved
      const dropResponse = async (action, body) => {
        calls.push(action)
        if (action === 'article_save') {
          saved = await api(action, body)
          throw Error('模拟已提交后连接中断')
        }
        assert.equal(action, 'article_receipt')
        assert.deepEqual(Object.keys(body).sort(), ['digest', 'preview', 'revision', 'search'])
        return api(action, body)
      }
      const check = () => assert.equal(reader.articlePath(session, recent), sample.preview.path)
      const outcome = await reader.saveArticle(sample.result, recent, sample.preview, dropResponse, check)
      assert.equal(outcome.recovered, true)
      assert.equal(outcome.result.source_id, saved.source_id)
      assert.deepEqual(calls, ['article_save', 'article_receipt'])
      assert.deepEqual({ reads, visits }, before)
      console.log('正文回执核对通过，提交一次、只读核对一次，无额外页面读取或导航。')
    }
  } finally {
    await service.close()
  }
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  await exercise(await browser.newPage({ serviceWorkers: 'block' }))
} finally {
  await browser.close()
}
